"""Create synthetic inputs on a fresh checkout without connecting to PostgreSQL."""
import random, sqlite3, csv, datetime as dt
from contextlib import closing
from openpyxl import Workbook

from config.paths import CATALOG_DIR, EXCEL_DIR, EXTRACTS_DIR

tables="customers products suppliers materials purchase_orders purchase_lines production_orders sales_orders sales_lines invoices inventory_movements".split()

def stock(q, p):
    return q('select coalesce(sum(quantity_change),0) from inventory_movements where product_id=?',(p,)).fetchone()[0]
def produce(q, date,p,n,bad):
    k=q('insert into production_orders(production_date,product_id,produced_qty,rejected_qty) values(?,?,?,?)',(date,p,n,bad)).lastrowid
    q("insert into inventory_movements values(NULL,?,?,'MAKE',?,?)",(date,p,n,k))
def sale(q, date,c,items):
    order=q("insert into sales_orders values(NULL,?,?,'DONE')",(date,c)).lastrowid
    net=0
    for p,n in items:
        if stock(q, p)<n: raise ValueError('الرصيد غير كافٍ')
        price=q('select selling_price from products where product_id=?',(p,)).fetchone()[0]
        q('insert into sales_lines values(NULL,?,?,?,?,?)',(order,p,n,price,n*price))
        q("insert into inventory_movements values(NULL,?,?,'SALE',?,?)",(date,p,-n,order))
        net+=price*n
    tax=round(net*.14,2)
    q('insert into invoices values(NULL,?,?,?,?,?)',(order,date,net,tax,round(net+tax,2)))
    return order
def seed(db):
    q = db.execute
    db.executescript("""
    BEGIN;
    create table customers(customer_id text primary key,customer_name text,city text,customer_type text);
    create table products(product_id text primary key,product_name text,color text,size text,standard_cost integer,selling_price integer);
    create table suppliers(supplier_id text primary key,supplier_name text);
    create table materials(material_id text primary key,material_name text,unit text);
    create table purchase_orders(purchase_order_id integer primary key,order_date text,supplier_id text references suppliers);
    create table purchase_lines(purchase_line_id integer primary key,purchase_order_id integer references purchase_orders,material_id text references materials,quantity integer,unit_cost_egp integer);
    create table production_orders(production_order_id integer primary key,production_date text,product_id text references products,produced_qty integer,rejected_qty integer);
    create table sales_orders(sales_order_id integer primary key,order_date text,customer_id text references customers,status text);
    create table sales_lines(sales_line_id integer primary key,sales_order_id integer references sales_orders,product_id text references products,quantity integer,unit_price_egp integer,line_total_egp integer);
    create table invoices(invoice_id integer primary key,sales_order_id integer unique references sales_orders,invoice_date text,subtotal_egp integer,vat_amount_egp numeric,total_egp numeric);
    create table inventory_movements(movement_id integer primary key,movement_date text,product_id text references products,movement_type text,quantity_change integer,reference_id integer);
    create index by_product on inventory_movements(product_id);
    """)
    r=random.Random(420)
    for i in range(1,301):
        city=r.choice(['القاهرة','طنطا','الإسكندرية','الجيزة','المنصورة'])
        q('insert into customers values(?,?,?,?)',(f'C{i:04}',r.choice(['متاجر النور','معارض الندى','أزياء الغد','دار القطن'])+f' {i}',None if i%25==0 else city,r.choice(['جملة','تجزئة'])))
    for i in range(1,13):
        q('insert into suppliers values(?,?)',(f'S{i:02}',f'توريدات النسيج {i}'))
        q('insert into materials values(?,?,?)',(f'M{i:02}',f'خيط قطن درجة {i}','kg'))
    products=[]
    for name,cost in [('تيشيرت',115),('بنطلون',210),('قميص',175),('سويت شيرت',270),('بيجامة',240)]:
        for color in ['أبيض','كحلي','أسود','رمادي']:
            for size in ['S','M','L','XL']:
                p=f'P{len(products)+1:03}'
                products.append(p)
                q('insert into products values(?,?,?,?,?,?)',(p,name,color,size,cost,cost*2))
                q("insert into inventory_movements values(NULL,'2025-01-01',?,'OPEN',220,NULL)",(p,))
    for day in range(365):
        d=str(dt.date(2025,1,1)+dt.timedelta(days=day))
        for j in range(2):
            k=q('insert into purchase_orders values(NULL,?,?)',(d,f'S{r.randint(1,12):02}')).lastrowid
            for m in r.sample(range(1,13),2):
                q('insert into purchase_lines values(NULL,?,?,?,?)',(k,f'M{m:02}',r.randint(30,85),80+m*3))
        for p in r.sample(products,6): produce(q, d,p,r.randint(36,60),r.randint(0,5))
        for j in range(r.randint(15,30)+(10 if d[5:7] in ('03','09') else 0)):
            items=[]
            for p in r.sample(products,r.randint(1,3)):
                n=r.randint(1,10)
                if stock(q, p)<n: produce(q, d,p,100,2)
                items.append((p,n))
            sale(q, d,f'C{r.randint(1,300):04}',items)
    db.commit()
def export(q):
    out=EXTRACTS_DIR
    out.mkdir(exist_ok=True)
    for t in tables:
        rows=q('select * from '+t)
        with (out/(t+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f)
            writer.writerow([x[0] for x in rows.description])
            writer.writerows(rows)

def book(title,header,rows):
    wb=Workbook()
    ws=wb.active
    ws.title=title
    ws.append(header.split())
    for row in rows:
        ws.append(row)
    wb.save(EXCEL_DIR/(title+'.xlsx'))


def main():
    if any(folder.exists() for folder in (EXCEL_DIR, EXTRACTS_DIR, CATALOG_DIR)):
        raise SystemExit("Existing inputs detected. Use a clean demo workspace.")
    EXCEL_DIR.mkdir(parents=True)
    with closing(sqlite3.connect(":memory:")) as db:
        q = db.execute
        q("pragma foreign_keys=on")
        seed(db)
        export(q)
        sales=list(q("""select 'WEB-'||sales_order_id,sales_order_id,order_date,customer_id,product_id,quantity,unit_price_egp
        from sales_orders join sales_lines using(sales_order_id)
        group by sales_order_id having count(*)=1 order by sales_order_id limit 30"""))
        products=list(q("select product_id,selling_price from products order by product_id"))
        for i in range(1,201):
            p,price=products[i%80]
            sales.append((f'OUT-{i}',None,f'{i%28+1:02}/12/2025',f'C{i:04}' if i<=195 else 'C9999',p,i%7+1,price))
        book('FieldSales','ticket legacy_order_id sale_date customer_id product_id qty price_egp',sales+sales[30:40])
        book('StockCount','count_date product_id physical_qty',
             [('2025-12-31',p,stock(q, p)+([-2,3][i%2] if i<8 else 0)) for i,(p,_) in enumerate(products)])
        book('CustomerUpdates','customer_id city approved_on',
             [(c,['القاهرة','طنطا'][i%2],'2025-12-31') for i,(c,) in enumerate(q('select customer_id from customers where city is null order by customer_id'))]+[('C9999','الجيزة','2025-12-31')])


if __name__ == "__main__":
    main()
