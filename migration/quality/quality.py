"""python -m migration.quality.quality"""
from collections import defaultdict, Counter
from datetime import datetime
from decimal import Decimal as D, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from uuid import uuid4
from psycopg.types.json import Jsonb
from migration.utils.db import get_connection
from migration.ingestion.bronze import TABLES, BOOKS
from .rules import (VERSION,DOMAINS,OPTIONAL,REFERENCES,INTEGERS,MONEY,ZERO_OK,norm,aliases)
from .match import rank

class Row:
    def __init__(self,t,raw,mapping):
        self.id=raw.pop('_record_id')
        self.batch=raw.pop('_batch_id')
        self.v={}
        self.changes={}
        self.errors=[]
        self.warnings=[]
        self.skip=None
        for c,original in raw.items():
            if c.startswith('_'):
                continue
            x=(original or '').strip()
            if x.upper() in ('','-','NULL','N/A'):
                x=None
                if c not in OPTIONAL.get(t,()):
                    self.errors.append('MISSING:'+c)
            elif c in DOMAINS:
                target,state=mapping.get((c,norm(x)),(None,None))
                if state=='ACTIVE':
                    x=target
                elif state=='BLOCKED':
                    self.errors.append('BLOCKED:'+c)
                else:
                    self.warnings.append('UNMAPPED:'+c)
            elif c.endswith(('_date','_on')):
                try:
                    x=datetime.strptime(x,'%d/%m/%Y' if '/' in x else '%Y-%m-%d').date().isoformat()
                except ValueError:
                    self.errors.append('INVALID_DATE:'+c)
                    x=None
            elif c in INTEGERS or c in MONEY:
                try:
                    d=D(x)
                    if not d.is_finite() or abs(d)>=D('1e16') or d.as_tuple().exponent < -2:
                        raise ValueError
                    if c in INTEGERS and d!=int(d):
                        raise ValueError
                    if (d<0 and c!='quantity_change') or (d==0 and c not in ZERO_OK):
                        raise ValueError
                    x=d
                except (InvalidOperation,ValueError):
                    self.errors.append('INVALID_NUMBER:'+c)
                    x=None
            self.v[c]=x
            if x is not None and str(x)!=original:
                self.changes[c]=str(x)

    @property
    def decision(self):
        if self.skip=='DUPLICATE':return self.skip
        if self.errors:return 'REJECT'
        if self.warnings:return 'REVIEW'
        return self.skip or 'READY'

def evaluate(data):
    idx={}
    for t,rows in data.items():
        groups=defaultdict(list)
        for r in rows:
            key=tuple(r.v.values())[:2 if t=='stock_count' else 1]
            groups[key].append(r)
        idx[t]={}
        for k,group in groups.items():
            if len(group)>1 and any(r.v!=group[0].v for r in group):
                for r in group:r.errors.append('KEY_CONFLICT')
                continue
            idx[t][k[0] if len(k)==1 else k]=group[0]
            for r in group[1:]:
                r.skip='DUPLICATE'
                r.warnings.append('COPY_OF:'+str(group[0].id))
    for t,rows in data.items():
        for r in rows:
            for c,parent in REFERENCES.items():
                if c in r.v and parent!=t and r.v[c] not in idx[parent]:
                    r.errors.append('UNKNOWN:'+c)
    for r in data['customer_updates']:
        if r.decision=='READY':
            customer=idx['customers'][r.v['customer_id']]
            if not customer.v['city']:
                customer.v['city']=r.v['city']
                customer.changes.update(city=r.v['city'],update_record_id=r.id)
            elif customer.v['city']!=r.v['city']:
                r.warnings.append('EXISTING_CITY_CONFLICT')
    for r in data['customers']:
        if not r.v['city']:r.warnings.append('CITY_UNRESOLVED')
    for r in data['products']:
        if not r.errors and r.v['selling_price']<r.v['standard_cost']:
            r.warnings.append('BELOW_COST')
    lines=defaultdict(list)
    for r in data['sales_lines']:
        v=r.v
        lines[v['sales_order_id']].append(r)
        if not r.errors and v['quantity']*v['unit_price_egp']!=v['line_total_egp']:
            r.errors.append('LINE_TOTAL')
    for t,c,children in [('purchase_orders','purchase_order_id','purchase_lines'),('sales_orders','sales_order_id','sales_lines')]:
        valid={r.v[c] for r in data[children] if r.decision=='READY'}
        for r in data[t]:
            if r.v[c] not in valid:r.errors.append('NO_VALID_LINES')
    invoice_count=Counter(r.v['sales_order_id'] for r in data['invoices'])
    for r in data['invoices']:
        v=r.v
        k=v['sales_order_id']
        if r.errors:continue
        if invoice_count[k]!=1:r.errors.append('MULTIPLE_INVOICES')
        if any(x.errors for x in lines[k]) or sum(x.v['line_total_egp'] for x in lines[k])!=v['subtotal_egp']:
            r.errors.append('SUBTOTAL')
        tax=(v['subtotal_egp']*D('.14')).quantize(D('.01'),rounding=ROUND_HALF_UP)
        if tax!=v['vat_amount_egp'] or v['subtotal_egp']+tax!=v['total_egp']:
            r.errors.append('INVOICE_TOTAL_OR_TAX')
    for r in data['sales_orders']:
        if r.v['status']=='DONE' and invoice_count[r.v['sales_order_id']]!=1:
            r.warnings.append('INVOICE_COUNT')
    for r in data['field_sales']:
        v=r.v
        k=v['legacy_order_id']
        if not k or r.decision!='READY':continue
        order=idx['sales_orders'].get(k)
        if order and not order.errors and order.v['customer_id']==v['customer_id'] and order.v['order_date']==v['sale_date'] and len(lines[k])==1:
            line=lines[k][0]
            if not line.errors and (line.v['product_id'],line.v['quantity'],line.v['unit_price_egp'])==(v['product_id'],v['qty'],v['price_egp']):
                r.skip='OVERLAP'
                continue
        r.warnings.append('ORDER_CONFLICT')
    moves=defaultdict(list)
    for r in data['inventory_movements']:
        v=r.v
        if r.errors:continue
        kind=v['movement_type']
        if (kind=='SALE')!=(v['quantity_change']<0):r.errors.append('MOVEMENT_SIGN')
        if kind in ('MAKE','SALE') and v['reference_id'] not in idx['production_orders' if kind=='MAKE' else 'sales_orders']:
            r.errors.append('UNKNOWN_REFERENCE')
        moves[v['product_id']].append(r)
    for r in data['stock_count']:
        if r.errors:continue
        v=r.v
        group=[m for m in moves[v['product_id']] if m.v['movement_date']<=v['count_date']]
        if any(m.errors for m in group):r.warnings.append('INCOMPLETE_BALANCE')
        balance=sum(m.v['quantity_change'] for m in group if not m.errors)
        if balance!=v['physical_qty']:r.warnings.append('STOCK_DIFF:'+str(v['physical_qty']-balance))
    for t in ['sales_orders','purchase_orders','production_orders','sales_lines','purchase_lines','invoices','inventory_movements','field_sales','stock_count']:
        for r in data[t]:
            for c,parent in REFERENCES.items():
                if parent!=t and c in r.v and r.v[c] in idx[parent] and idx[parent][r.v[c]].errors:
                    r.errors.append('REJECTED_PARENT:'+c)


def process(db,run,expected):
    q=db.execute
    with db.transaction():
        q('set transaction isolation level repeatable read')
        with db.cursor() as cur:
            cur.executemany('insert into mapping.aliases values (%s,%s,%s,%s) on conflict do nothing',aliases())
        mapping={(d,a):(v,s) for d,a,v,s in q('select domain,alias,canonical,state from mapping.aliases')}
        snapshot=[[*k,*v] for k,v in mapping.items()]
        data={}
        for t in [*TABLES,*BOOKS]:
            cur=q(f'select * from bronze.{t}_current order by _record_id')
            names=[c.name for c in cur.description]
            data[t]=[Row(t,dict(zip(names,row)),mapping) for row in cur]
        if sum(map(len,data.values()))!=expected:
            raise ValueError('Bronze snapshot count differs from audit')
        evaluate(data)
        unknown=defaultdict(list)
        for t in ('customers','customer_updates'):
            for row in data[t]:
                if 'UNMAPPED:city' in row.warnings:
                    unknown[norm(row.v['city'])].append(row.v['city'])
        for key,examples in unknown.items():
            ranked=rank(key,mapping)
            (best,s),(other,o)=ranked
            q('insert into mapping.city_suggestions values(%s,%s,%s,%s,%s,%s,%s,%s)',
              (run,key,examples[0],len(examples),best,s,other,o))
            print(examples[0],len(examples),best,round(s,3),other,round(o,3))
        with db.cursor() as cur,cur.copy('copy audit.dq_decisions from stdin') as cp:
            for t,rows in data.items():
                for r in rows:
                    cp.write_row((run,t,r.id,r.batch,r.decision,Jsonb(r.errors+r.warnings),Jsonb(r.changes)))
        q("update audit.dq_runs set status='SUCCESS',mapping_snapshot=%s,finished_at=clock_timestamp() where id=%s",(Jsonb(snapshot),run))

def main():
    run=uuid4()
    with get_connection() as db:
        db.autocommit=True
        q=db.execute
        if not q('select pg_try_advisory_lock(89054213)').fetchone()[0]:
            raise RuntimeError('Bronze or DQ is busy')
        q(Path(__file__).with_name('quality.sql').read_text())
        last=q("select run_id,source_rows,datasets from audit.summary where status='SUCCESS' order by finished_at desc limit 1").fetchone()
        if not last or last[2]!=len(TABLES)+len(BOOKS):
            raise RuntimeError('Load all sources first')
        q("update audit.dq_runs set status='FAILED',error_message='Interrupted',finished_at=now() where status='RUNNING'")
        q("insert into audit.dq_runs(id,bronze_run,status,rules_version) values(%s,%s,'RUNNING',%s)",(run,last[0],VERSION))
        try:
            process(db,run,last[1])
        except Exception as e:
            q("update audit.dq_runs set status='FAILED',error_message=%s,finished_at=now() where id=%s",(type(e).__name__,run))
            raise
        print('Run',run)
        print(q('select decision,count(*) from audit.dq_decisions where run_id=%s group by decision',(run,)).fetchall())

if __name__=='__main__':
    main()
