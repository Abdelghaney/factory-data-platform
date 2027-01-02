"""NOOL daily simulator. Single writer, immutable factory outbox and transactional ERP receipts."""
import argparse
import json
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo



START = date(2026, 1, 1)
DAY = timedelta(days=1)

STOCK = 'stock.stock_location_stock'
VERSION = 'nool-v1'
# Daily payload only contains strings and numbers. PostgreSQL converts them on COPY.
def put(conn, table, rows):
    if rows:
        with conn.cursor().copy('COPY '+table+' FROM STDIN') as cp:
            for row in rows:
                cp.write_row(row)


def catalog(o):
    prices=dict(o.execute("select p.id,list_price from product_product p join sim_control.opening b on p.id=b.product_id order by 1"))
    clients=[x[0] for x in o.execute("select distinct partner_id from sale_order where date_order<'2026-01-01' order by 1")]
    offers=defaultdict(list)
    for m,s,c in o.execute("""select product_id,partner_id,avg(price_unit) from purchase_order_line l join purchase_order h on h.id=l.order_id
          where date_order<'2026-01-01' group by 1,2 order by 1,2"""):
        offers[m].append((s,c))
    for m,s,c in o.execute('select * from offer order by 1,2'):
        offers[m].append((s,c))
    bom=defaultdict(list)
    for sku,origin,comp,qty,basis in o.execute('select * from bom order by 1,3'):
        bom[sku].append((origin,comp,qty,basis))
    return prices,clients,offers,bom


def generate(o,day,cat):
    prices,clients,offers,bom=cat
    d=str(day)
    key='gen.'+day.strftime('%Y%m%d')
    rng=random.Random(VERSION+d)
    erp=defaultdict(list)
    ops=defaultdict(list)
    stock=defaultdict(D, o.execute("select product_id,quantity from stock_quant where location_id=%s",(STOCK,)).fetchall())
    fabric=dict(o.execute('select * from textile_stock'))
    def move(mid,time,sku,src,dst,q,ref,sale=None,buy=None):
        stock[sku]+=q if dst==STOCK else -q
        if stock[sku]<0:
            raise ValueError('Short stock: '+sku)
        erp['stock_move'].append([mid,sku,d+' '+time,src,dst,str(q),'done',ref,sale,buy])
    # Friday has lighter customer traffic and no manufacturing.
    friday=day.weekday()==4
    n=0 if friday else rng.randint(6,9)
    # Replenish the most depleted SKUs first. Vary job sizes and rejects.
    priority=sorted(prices,key=lambda sku:stock[sku]+rng.randint(0,85))
    need=defaultdict(D)
    for i,sku in enumerate(priority[:n]):
        job=key+f'.mo{i}'
        good=rng.randint(34,56)
        rejects=sum(rng.random()<0.05 for _ in range(good))
        ops['production'].append([job,d,sku,good,rejects])
        for origin,m,rate,basis in bom[sku]:
            qty=rate*(good+(rejects if basis=='attempt' else 0))
            need[m]+=qty
            ops['consumption'].append([job,m,origin,qty])
    for i,(m,qty) in enumerate(sorted(need.items())):
        core=m.startswith('nool.')
        available=stock[m] if core else fabric[m]
        if available>=qty:
            continue
        supplier,cost=rng.choice(offers[m])
        amount=int(qty-available)+rng.randint(12,25) if core else int(qty-available)+rng.randint(80,220)
        price=str((cost*D(rng.randint(97,104))/100).quantize(D('.01')))
        po=key+f'.po{i}'
        if core:
            erp['purchase_order'].append([po,po,supplier,d+' 06:00','purchase',None])
            erp['purchase_order_line'].append([po+'.l',po,m,amount,price,'sim.purchase_unknown'])
            move(po+'.in','07:00',m,'sim.vendor',STOCK,amount,po,buy=po+'.l')
        else:
            ops['textile_purchase'].append([po,d,supplier,m,amount,price])
            ops['textile_move'].append([po+'.in',d,m,amount,po,None])
            fabric[m]+=amount
    for job,m,origin,q in ops['consumption']:
        if origin=='NOOL':
            move(job+'.use','08:00',m,STOCK,'sim.production',q,job)
        else:
            fabric[m]-=q
            ops['textile_move'].append([job+'.'+m,d,m,-q,None,job])
    for job,_,sku,good,_ in ops['production']:
        move(job+'.out','12:00',sku,'sim.production',STOCK,good,job)
    count=rng.randint(8,14) if friday else rng.randint(22,31)
    for i in range(count):
        order=key+f'.so{i}'
        customer=rng.choice(clients)
        items=rng.sample([sku for sku in prices if stock[sku]>=1],rng.randint(1,3))
        erp['sale_order'].append([order,order,customer,d+f' 13:{i:02d}','sale',None,'ODOO_SIM'])
        invoice=order+'.inv'
        erp['account_move'].append([invoice,'out_invoice',customer,d,invoice,order,order,'sim.sales_journal','posted'])
        for j,sku in enumerate(items):
            line=order+f'.l{j}'
            qty=min(int(stock[sku]),rng.randint(1,10))
            price=str(prices[sku])
            erp['sale_order_line'].append([line,order,sku,qty,price,'sim.vat_sale_14'])
            move(line+'.ship',f'15:{i:02d}',sku,STOCK,'sim.customer',qty,order,sale=line)
            erp['account_move_line'].append([line+'.bill',invoice,sku,qty,price,'sim.vat_sale_14','sim.sales_income'])
    for t in ('production','consumption','textile_purchase','textile_move'):
        put(o,t,ops[t])
    o.execute("""update textile_stock s set qty=qty+a.delta from (select material,sum(delta) delta from textile_move where day=%s group by material) a where s.material=a.material""",(day,))
    erp['closing']=[[m,str(q)] for m,q in sorted(stock.items())]
    o.execute('insert into outbox(day,scenario,payload) values(%s,%s,%s)',(day,VERSION,json.dumps(erp)))
    return erp

def receive(o,day,data):
    for table in ('purchase_order','purchase_order_line','sale_order','sale_order_line','account_move','account_move_line','stock_move'):
        put(o,table,data.get(table,[]))
    put(o,'sim_control.balance',[(day,m,q) for m,q in data['closing']])
    o.execute("""insert into stock_quant select 'sim.quant_'||product_id,product_id,%s,quantity,day
        from sim_control.balance where day=%s on conflict(product_id,location_id)
        do update set quantity=excluded.quantity,as_of=excluded.as_of""",(STOCK,day))
    o.execute('insert into sim_control.days(day,scenario) values(%s,%s)',(day,VERSION))


def yesterday():
    return datetime.now(ZoneInfo('Africa/Cairo')).date()-DAY

def run(end):
    if not START<=end<=yesterday():
        raise ValueError('Only completed Cairo dates are eligible')
    import os,uuid,hashlib,psycopg
    from pathlib import Path
    from dotenv import dotenv_values
    from psycopg.types.json import Jsonb
    from config.paths import ROOT_DIR,ENV_FILE
    from scripts.operations_quality import evaluate
    env=dotenv_values(ENV_FILE)
    revision=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    run_id=uuid.uuid4()
    checks=[]
    first=None
    def record(rule,ok,count=None,warning=False):
        state='PASS' if ok else ('WARN' if warning else 'BLOCKED')
        checks.append(dict(rule=rule,status=state,exceptions=count))
        if state=='BLOCKED':
            raise ValueError(rule)
    with psycopg.connect(dbname='odoo_sim',host=env['MIGRATION_DB_HOST'],port=env['MIGRATION_DB_PORT'],
        user='nool_generator',password=dotenv_values(ROOT_DIR/'.credentials/generator')['GENERATOR_PASSWORD'],
        connect_timeout=10,autocommit=True) as db:
        def audit(status,through,added,error=None):
            db.execute("""insert into governance.generation_runs
              (run,airflow_run,start_day,closed_through,days_added,status,checks,revision,error_type)
              values(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(run_id,os.getenv('NOOL_AIRFLOW_RUN'),
              first if added else None,through,added,status,Jsonb(checks),revision,error))
        db.execute('select pg_advisory_lock(20260101)')
        try:
            with db.transaction():
                db.execute('set transaction isolation level serializable')
                db.execute('set local search_path=odoo_sim,factory')
                db.execute("select set_config('nool.generation_run',%s,true)",(str(run_id),))
                last=db.execute("select max(day) from sim_control.days").fetchone()[0]
                record('no future closure',last is not None and last<=yesterday())
                first=last+DAY
                added=0
                if first<=end:
                    cat=catalog(db)
                    while last<end:
                        day=last+DAY
                        receive(db,day,generate(db,day,cat))
                        added+=1
                        last=day
                evaluate(db,db,last,record,'close' if end==yesterday() else 'before')
                n=db.execute('select count(*) from governance.nool_events where generation_run=%s',(run_id,)).fetchone()[0]
                record('CDC capture',n>0 if added else n==0)
                state='WARN' if any(c['status']=='WARN' for c in checks) else 'PASS'
                audit(state,last,added)
            print('Generation',run_id,state,'closed',last,'new days',added,'events',n)
        except Exception as exc:
            audit('BLOCKED',None,0,type(exc).__name__)
            raise RuntimeError('Generation rolled back: '+type(exc).__name__) from None

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--through',type=date.fromisoformat,default=yesterday())
    run(parser.parse_args().through)

