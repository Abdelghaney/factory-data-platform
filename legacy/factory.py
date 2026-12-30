from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import os, csv, datetime as dt, json
import psycopg
db=psycopg.connect(autocommit=True)
def q(sql,params=()):
    return db.execute(sql.replace('?', '%s'),params)
tables='customers products suppliers materials purchase_orders purchase_lines production_orders sales_orders sales_lines invoices inventory_movements'.split()
def stock(p):
    return q('select coalesce(sum(quantity_change),0) from inventory_movements where product_id=?',(p,)).fetchone()[0]
def produce(date,p,n,bad):
    k=q('insert into production_orders(production_date,product_id,produced_qty,rejected_qty) values(?,?,?,?) returning production_order_id',(date,p,n,bad)).fetchone()[0]
    q("insert into inventory_movements values(DEFAULT,?,?,'MAKE',?,?)",(date,p,n,k))
def sale(date,c,items):
    for code in sorted({p for p,n in items}):
        q("select pg_advisory_xact_lock(hashtext(?))",(code,))
    order=q("insert into sales_orders values(DEFAULT,?,?,'DONE') returning sales_order_id",(date,c)).fetchone()[0]
    net=0
    for p,n in items:
        if stock(p)<n: raise ValueError('الرصيد غير كافٍ')
        price=q('select selling_price from products where product_id=?',(p,)).fetchone()[0]
        q('insert into sales_lines values(DEFAULT,?,?,?,?,?)',(order,p,n,price,n*price))
        q("insert into inventory_movements values(DEFAULT,?,?,'SALE',?,?)",(date,p,-n,order))
        net+=price*n
    tax=(Decimal(net)*Decimal('0.14')).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    q('insert into invoices values(DEFAULT,?,?,?,?,?)',(order,date,net,tax,round(net+tax,2)))
    return order
def export():
    out=Path(os.getenv('EXPORT_DIR','/exports'))
    out.mkdir(exist_ok=True)
    for t in tables:
        rows=q('select * from '+t)
        with (out/(t+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f)
            writer.writerow([x[0] for x in rows.description])
            writer.writerows(rows)
