"""Atomic Gold rebuild, with versioned field and KPI definitions."""
import hashlib
import os
import uuid
from pathlib import Path
from psycopg.types.json import Jsonb
from scripts.central_cdc import connect
from scripts.gold_model import models,links,metrics

revision=hashlib.sha256(Path(__file__).read_bytes()+Path(__file__).with_name('gold_model.py').read_bytes()).hexdigest()
ddl="""
create table if not exists gold.audit(
 run uuid primary key, silver_run uuid references silver.audit, revision text not null,
 finished timestamptz default clock_timestamp(), actor text default session_user, airflow_run text,
 status text not null, checks jsonb, counts jsonb, error_type text);
create table if not exists gold.field_catalog(revision text,target text,grain text,steward text,
 field text,expression text,sources jsonb,join_filter text,primary key(revision,target,field,join_filter));
create table if not exists gold.kpi_catalog(revision text,metric text,steward text,unit text,
 formula text,primary key(revision,metric));
create table if not exists gold.kpi_history(run uuid references gold.audit deferrable initially deferred,
 metric text,value numeric,primary key(run,metric));
"""
def load(d,run,counts):
    for t in reversed(models):
        if d.execute('select to_regclass(%s)',('gold.'+t,)).fetchone()[0]:
            d.execute('delete from gold.'+t)
    for t,(grain,owner,cols,query,mappings) in models.items():
        if not d.execute('select to_regclass(%s)',('gold.'+t,)).fetchone()[0]:
            d.execute(f'create table gold.{t} as select q.*,null::uuid gold_run from ({query}) q with no data')
            d.execute(f'alter table gold.{t} add primary key({cols[0]}),add foreign key(gold_run) references gold.audit deferrable initially deferred')
            for col in cols+['lineage','gold_run']:
                if col not in ('from_key','to_key','location_key'):
                    d.execute(f'alter table gold.{t} alter column {col} set not null')
                if t.startswith('fact_') and col in links:
                    d.execute(f'alter table gold.{t} add foreign key({col}) references gold.{links[col]}')
        counts[t]=d.execute(f"insert into gold.{t} ({','.join(cols)},lineage,gold_run) select q.*,%s from ({query}) q",(run,)).rowcount
        for field,expr,sources,tail in mappings:
            d.execute('insert into gold.field_catalog values(%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing',
                      (revision,t,grain,owner,field,expr,Jsonb(sources),tail))
    for name,(steward,unit,sql) in metrics.items():
        d.execute('insert into gold.kpi_catalog values(%s,%s,%s,%s,%s) on conflict do nothing',
                  (revision,name,steward,unit,'select '+sql))
        d.execute('insert into gold.kpi_history select %s,%s,'+sql,(run,name))
    d.execute("""create or replace view gold.kpis as
      select a.run,b.closed_through,h.metric,h.value,c.unit,c.steward,a.status
      from (select * from gold.audit where status in ('PASS','WARN') order by finished desc limit 1) a
      join gold.kpi_history h using(run) join gold.kpi_catalog c on c.revision=a.revision and c.metric=h.metric
      join silver.audit s on s.run=a.silver_run join nool.runs b on b.batch=s.bronze_run""")

def validate(d,run,check):
    for t,(_,_,cols,_,_) in models.items():
        check(t+' coverage',d.execute(f"""select count(*)>0 and bool_and(gold_run=%s and lineage<>'{{}}'::jsonb)
              from gold.{t}""",(run,)).fetchone()[0])
    # Materialize the exact references once, then match both layers independently.
    d.execute("create temp table gold_refs on commit drop as "+
              " union all ".join(f"select e.key src,e.value ref from gold.{t} g cross join lateral jsonb_each(g.lineage) e" for t in models))
    from scripts.silver import spec
    for src in spec:
        t=src.split('.')[1]
        if not any(t in branch[2].values() for model in models.values() for branch in model[4]):
            continue
        ok=d.execute(f"""select not exists(
          select from gold_refs r left join silver.{t} s on s.source_key=r.ref->'key'
          left join nool.bronze b on b.src=%s and b.pk=s.source_key
          where r.src=%s and (s.source_key is null or b.pk is null
          or (s.silver_run::text,s.bronze_batch::text,s.fingerprint) is distinct from
            (r.ref->>'silver_run',r.ref->>'bronze_batch',r.ref->>'fingerprint')
          or b.batch is distinct from s.bronze_batch
          or encode(sha256(convert_to(b.payload::text,'UTF8')),'hex') is distinct from s.fingerprint))""",(src,t)).fetchone()[0]
        check('lineage '+src,ok)


    tests={
      'closed calendar':"select count(*)=max(date_key)-min(date_key)+1 from dim_date",
      'order scope':"select count(*)=(select count(*) from silver.sale_order_line l join silver.sale_order h on l.order_id=h.id where h.is_operational) from fact_sales",
      'invoiced net by order':"""with s as (select order_id,sum(net_egp) n from fact_sales group by 1),
        i as (select h.sale_id order_id,sum(l.quantity*l.price_unit) n from silver.account_move h join silver.account_move_line l on l.move_id=h.id where h.is_operational group by 1)
        select not exists(select from s full join i using(order_id) where s.n is distinct from i.n)""",
      'sales unit and price':"select bool_and(unit='piece' and qty>0 and net_egp>=0) from fact_sales join dim_item using(item_key)",
      'production yield':"select bool_and(attempted=good+rejects and good>=0 and rejects>=0 and attempted>0 and unit='piece') from fact_production join dim_item using(item_key)",
      'purchase total':"""select sum(net_egp)=(select sum(product_qty*price_unit) from silver.purchase_order_line l join silver.purchase_order h on h.id=l.order_id where h.is_operational)
          +(select sum(qty*unit_price) from silver.textile_purchase) and bool_and(qty>0 and net_egp>=0) from fact_purchases""",
      'movement scope':"select count(*)=(select count(*) from silver.stock_move)+(select count(*) from silver.textile_move) from fact_movements",
      'closing date and quantity':"select bool_and(closing_qty>=0 and date_key=(select max(date_key) from dim_date)) from fact_inventory",
      'textile balances':"""with m as (select item_key,sum(delta) qty from fact_movements where item_key like 'textile:%' group by 1),
          b as (select * from fact_inventory where item_key like 'textile:%')
          select not exists(select from m full join b using(item_key) where coalesce(m.qty,0) is distinct from b.closing_qty)""",
      'units':"select bool_and(unit in ('piece','kg','meter') and (item_group<>'yarn' or unit='kg')) from dim_item",
      'location coverage':"""select bool_and(case when item_key like 'erp:%' then from_key is not null and to_key is not null
          else from_key is null and to_key is null end) from fact_movements""",
    }
    for flow,t,qty,sign in [('delivered','fact_sales','qty',-1),('consumed','fact_consumption','qty',-1),
                             ('received','fact_purchases','qty',1),('produced','fact_production','good',1)]:
        tests[flow+' by item']=f"""with f as (select item_key,sum({qty}) n from {t} group by 1),
         m as (select item_key,sum(delta)*{sign} n from fact_movements where flow='{flow}' group by 1)
         select not exists(select from f full join m using(item_key) where f.n is distinct from m.n)"""
    for label,q in tests.items():
        check(label,d.execute(q).fetchone()[0])
    check('complete KPI set',d.execute('select count(value) from gold.kpi_history where run=%s',(run,)).fetchone()[0]==len(metrics))

def publish(d):
    run=uuid.uuid4()
    silver=None
    checks=[]
    counts={}
    def check(name,ok,warn=False):
        result='PASS' if ok else ('WARN' if warn else 'BLOCKED')
        checks.append(dict(rule=name,status=result))
        if result=='BLOCKED':
            raise ValueError(name)
    def log(state,err=None):
        d.execute("""insert into gold.audit(run,silver_run,revision,airflow_run,status,checks,counts,error_type)
          values(%s,%s,%s,%s,%s,%s,%s,%s)""",(run,silver,revision,os.getenv('NOOL_AIRFLOW_RUN'),state,Jsonb(checks),Jsonb(counts),err))
    d.execute(ddl)
    step='release'
    try:
        with d.transaction():
            d.execute('set transaction isolation level repeatable read')
            d.execute('set local search_path=pg_catalog,gold')
            row=d.execute("""select run,status,bronze_run,airflow_run from silver.audit order by finished desc limit 1""").fetchone()
            silver=row[0] if row else None
            check('silver release',row and row[1] in ('PASS','WARN'))
            check('same Airflow run',not os.getenv('NOOL_AIRFLOW_RUN') or row[3]==os.getenv('NOOL_AIRFLOW_RUN'))
            check('current bronze snapshot',row[2]==d.execute('select batch from nool.runs order by finished desc limit 1').fetchone()[0])
            check('upstream quality',row[1]=='PASS',True)
            step='build star'
            load(d,run,counts)
            step='quality'
            validate(d,run,check)
            state='WARN' if any(c['status']=='WARN' for c in checks) else 'PASS'
            log(state)
            d.execute('set constraints all immediate')
        print(run,state,len(checks),counts)
    except Exception as exc:
        if not checks or checks[-1]['status']!='BLOCKED':
            checks.append(dict(rule=step,status='BLOCKED'))
        log('BLOCKED',type(exc).__name__)
        raise RuntimeError('Gold blocked: '+str(checks[-1])+' '+type(exc).__name__) from None

if __name__=='__main__':
    with connect('factory_dw') as d:
        d.autocommit=True
        d.execute('select pg_advisory_lock(20270102)')
        publish(d)

