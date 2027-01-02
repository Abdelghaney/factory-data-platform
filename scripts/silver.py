"""Publish a consistent, typed Silver snapshot from the latest verified Bronze run."""
import hashlib
import json
import os
import uuid
from pathlib import Path
from psycopg.types.json import Jsonb
from scripts.central_cdc import connect
from config.paths import ROOT_DIR

contract = ROOT_DIR / 'config/silver_contract.json'
spec = json.loads(contract.read_text())
version = hashlib.sha256(contract.read_bytes()+Path(__file__).read_bytes()).hexdigest()
ddl = """
create table if not exists silver.audit(
 run uuid primary key, bronze_run uuid references nool.runs(batch), finished timestamptz default clock_timestamp(),
 actor text default session_user, airflow_run text, revision text not null, status text not null,
 checks jsonb not null, error_type text);
create table if not exists silver.datasets(
 run uuid, src text, target text, row_count bigint, upserts bigint, removed bigint,
 primary key(run,src), foreign key(run) references silver.audit deferrable initially deferred);
create table if not exists silver.fields(
 revision text, src text, target text, field text, expression text, classification text,
 primary key(revision,target,field));
create table if not exists silver.changes(
 run uuid references silver.audit deferrable initially deferred, src text, source_key jsonb,
 action text, bronze_batch uuid, fingerprint text, primary key(run,src,source_key));
create table if not exists silver.exceptions(
 run uuid references silver.audit deferrable initially deferred, src text, source_key jsonb,
 rule text, steward text, primary key(run,src,source_key,rule));
revoke all on schema silver from public;
"""
# All expressions operate on one typed Bronze payload. Raw identifiers stay exact.
derived = {
 'res_partner': {'city_missing':('boolean',"r.city is null or btrim(r.city)=''")},
 'account_tax': {'rate_unknown':('boolean','r.rate_pct is null')},
 'production': {'attempted':('integer','r.good+r.rejects')},
 'sale_order': {'is_operational':('boolean',"r.state='sale' and r.date_order>=date '2026-01-01'")},
 'purchase_order': {'is_operational':('boolean',"r.state='purchase' and r.date_order>=date '2026-01-01'")},
 'account_move': {'is_operational':('boolean',"r.state='posted' and r.invoice_date>=date '2026-01-01'")},
}
for name,qty,price in [('sale_order_line','product_uom_qty','price_unit'),
                       ('purchase_order_line','product_qty','price_unit'),
                       ('account_move_line','quantity','price_unit'),
                       ('textile_purchase','qty','unit_price')]:
    derived[name]={'net_amount':('numeric',f'r.{qty}*r.{price}')}

def mapping(t,meta):
    out={}
    for col,typ in meta['columns'].items():
        if t=='outbox' and col=='payload':
            continue  # operational envelope retained only in Bronze
        expr=f'r.{col}'
        if col in ('name','city','partner_ref','client_order_ref'):
            expr=f"nullif(btrim(r.{col}),'')"
        out[col]=(typ,expr)
    out.update(derived.get(t,{}))
    return out

def prepare(d):
    for src,meta in spec.items():
        t=src.split('.')[1]
        fields=mapping(t,meta)
        defs=','.join(f'{k} {v[0]}' for k,v in fields.items())
        keys=','.join(meta['keys'])
        d.execute(f"""create table if not exists silver.{t}({defs}, primary key({keys}),
          source_key jsonb unique not null, bronze_batch uuid not null references nool.runs,
          silver_run uuid not null references silver.audit deferrable initially deferred,
          fingerprint text not null)""")
        for field,(_,expr) in fields.items():
            level='restricted' if t in ('res_partner','supplier') or field in (
                'cost','price_unit','unit_price','net_amount','standard_price','list_price') else 'internal'
            d.execute('insert into silver.fields values(%s,%s,%s,%s,%s,%s) on conflict do nothing',
                      (version,src,'silver.'+t,field,expr,level))
    for src,meta in spec.items():
        t=src.split('.')[1]
        for i,rule in enumerate(meta['fk']):
            name=f'{t}_link_{i}'
            if not d.execute("select 1 from pg_constraint where conrelid=%s::regclass and conname=%s",
                             ('silver.'+t,name)).fetchone():
                d.execute(f'alter table silver.{t} add constraint {name} {rule} deferrable initially deferred')

def transform(d,src,meta,run,bronze,check):
    t=src.split('.')[1]
    fields=mapping(t,meta)
    cols=','.join(fields)
    expr=','.join(v[1] for v in fields.values())
    key=','.join(f"'{k}',r.{k}" for k in meta['keys'])
    n=d.execute("select records from nool.lineage where batch=%s and src=%s",(bronze,src)).fetchone()[0]
    d.execute(f"""create temp table stage_{t} (like silver.{t} including indexes) on commit drop""")
    d.execute(f"""insert into stage_{t}
        select {expr},b.pk,b.batch,%s,encode(sha256(convert_to(b.payload::text,'UTF8')),'hex')
        from nool.bronze b cross join lateral jsonb_populate_record(null::silver.{t},b.payload) r
        where b.src=%s and b.pk=jsonb_build_object({key})
        and (select count(*) from jsonb_object_keys(b.payload))=%s
        and b.payload ?& %s::text[]""",
        (run,src,len(meta['columns']),list(meta['columns'])))
    check('contract '+src,d.execute(f'select count(*) from stage_{t}').fetchone()[0]==n)
    removed=d.execute(f"""with gone as (
      delete from silver.{t} x where not exists(select from stage_{t} s where s.source_key=x.source_key)
      returning source_key,bronze_batch,fingerprint)
      insert into silver.changes select %s,%s,source_key,'DELETE',bronze_batch,fingerprint from gone""",
      (run,src)).rowcount
    assignments=','.join(f'{c}=excluded.{c}' for c in [*fields,'silver_run','bronze_batch','fingerprint'])
    upserts=d.execute(f"""with changed as (
      insert into silver.{t} as x select * from stage_{t}
      on conflict(source_key) do update set {assignments}
      where (x.{cols.replace(',',',x.')},x.bronze_batch,x.fingerprint)
        is distinct from (excluded.{cols.replace(',',',excluded.')},excluded.bronze_batch,excluded.fingerprint)
      returning source_key,bronze_batch,fingerprint)
      insert into silver.changes select %s,%s,source_key,'UPSERT',bronze_batch,fingerprint from changed""",
      (run,src)).rowcount
    diff=d.execute(f"""select count(*) from stage_{t} s full join silver.{t} x using(source_key)
      where (s.{cols.replace(',',',s.')},s.bronze_batch,s.fingerprint)
      is distinct from (x.{cols.replace(',',',x.')},x.bronze_batch,x.fingerprint)""").fetchone()[0]
    check('published values '+src,diff==0,diff)
    d.execute('insert into silver.datasets values(%s,%s,%s,%s,%s,%s)',(run,src,'silver.'+t,n,upserts,removed))
    print(t,n,'upserts',upserts,'removed',removed,flush=True)

def quality(d,run,check):
    rules={
      'sales lines': 'select from sale_order_line where product_uom_qty<=0 or price_unit<0',
      'purchase lines': 'select from purchase_order_line where product_qty<=0 or price_unit<0',
      'invoice lines': 'select from account_move_line where quantity<=0 or price_unit<0',
      'textile receipts': 'select from textile_purchase where not coalesce(qty>0 and unit_price>=0 and material is not null and supplier is not null,false)',
      'stock nonnegative': 'select from stock_quant where quantity<0',
      'production yield': 'select from production where not coalesce(good>=0 and rejects>=0 and attempted>0,false)',
      'recipe materials': """select from bom b left join product_product p on p.id=b.component
        left join material m on m.id=b.component where not coalesce(b.per_unit>0 and b.basis in ('attempt','good')
        and ((origin='TEXTILE' and m.id is not null) or (origin='NOOL' and p.id is not null)),false)""",
      'recipe consumption': """with expected as (select p.id job,b.component,b.origin,
        b.per_unit*case when b.basis='good' then good else attempted end qty from production p join bom b on b.product=p.product)
        select from expected e full join consumption c using(job,component)
        where e.job is null or c.job is null or (e.origin,e.qty) is distinct from (c.origin,c.qty)""",
      'textile balance': """select from textile_stock s full join
        (select material,sum(delta) qty from textile_move group by material) m using(material)
        where s.qty is null or s.qty<0 or s.qty<>coalesce(m.qty,0)""",
      'order invoice net': """with sales as (select s.id,sum(l.net_amount) net from sale_order s
        join sale_order_line l on l.order_id=s.id where is_operational group by s.id),
        bills as (select a.sale_id id,sum(l.net_amount) net from account_move a
        join account_move_line l on l.move_id=a.id where is_operational group by a.sale_id)
        select from sales s full join bills b using(id) where s.net is distinct from b.net""",
      'tax validity': """select from account_tax where (usage='sale' and rate_unknown) or rate_pct not between 0 and 100""",
      'unique contact by role': """select from res_partner group by ref,customer_rank,supplier_rank having count(*)>1""",
    }
    for rule,sql in rules.items():
        n=d.execute('select count(*) from ('+sql+') q').fetchone()[0]
        check(rule,n==0,n)
    for rule,owner,src,condition in [
        ('missing customer city','Sales','odoo_sim.res_partner','city_missing and customer_rank>0'),
        ('missing supplier city','Procurement','odoo_sim.res_partner','city_missing and supplier_rank>0'),
        ('unknown purchase tax','Finance','odoo_sim.account_tax',"usage='purchase' and rate_unknown")]:
        t=src.split('.')[1]
        n=d.execute(f"""insert into silver.exceptions select %s,%s,source_key,%s,%s from silver.{t}
                     where {condition}""",(run,src,rule,owner)).rowcount
        check(rule,n==0,n,True)

def publish(d):
    run=uuid.uuid4()
    bronze=None
    checks=[]
    def check(rule,ok,count=None,warn=False):
        state='PASS' if ok else ('WARN' if warn else 'BLOCKED')
        checks.append(dict(rule=rule,status=state,count=count))
        if state=='BLOCKED':
            raise ValueError(rule)
    def audit(status,error=None):
        d.execute("""insert into silver.audit(run,bronze_run,revision,status,checks,error_type,airflow_run)
          values(%s,%s,%s,%s,%s,%s,%s)""",
          (run,bronze,version,status,Jsonb(checks),error,os.getenv('NOOL_AIRFLOW_RUN')))
    d.execute(ddl)
    step='bronze release'
    try:
        with d.transaction():
            d.execute('set transaction isolation level repeatable read')
            d.execute("set local search_path=pg_catalog,silver")
            d.execute("set local timezone='UTC'")
            row=d.execute('select batch,status from nool.runs order by finished desc limit 1').fetchone()
            bronze=row[0] if row else None
            check(step,bool(row and row[1] in ('PASS','WARN')))
            check('source coverage',{r[0] for r in d.execute('select src from nool.lineage where batch=%s',(bronze,))}==set(spec)
                  and not d.execute('select from nool.bronze where not (src=any(%s)) limit 1',(list(spec),)).fetchone())
            step='schema'
            prepare(d)
            for src,meta in spec.items():
                step=src
                transform(d,src,meta,run,bronze,check)
            step='quality'
            quality(d,run,check)
            step='relational constraints'
            state='WARN' if row[1]=='WARN' or any(x['status']=='WARN' for x in checks) else 'PASS'
            audit(state)
            d.execute('set constraints all immediate')
        print(run,bronze,state,len(checks),'checks')
    except Exception as exc:
        if not checks or checks[-1]['status']!='BLOCKED':
            checks.append(dict(rule=step,status='BLOCKED'))
        audit('BLOCKED',type(exc).__name__)
        raise RuntimeError('Silver blocked at '+checks[-1]['rule']+' / '+type(exc).__name__) from None

def main():
    with connect('factory_dw') as d:
        d.autocommit=True
        d.execute('select pg_advisory_lock(20270102)')
        publish(d)

if __name__=='__main__':
    main()

