"""Reconcile the closed source ledgers, including within-day availability."""
from collections import Counter
from datetime import timedelta
from scripts.generate_operations import START, STOCK, VERSION


def reconcile(o,f,record):
    def compare(label,left,right):
        record(label,left==right)
    days=o.execute('select day,scenario from sim_control.days order by 1').fetchall()
    compare('calendar',days,[(START+timedelta(days=i),VERSION) for i in range(len(days))])
    compare('outbox',days,f.execute('select day,scenario from outbox order by 1').fetchall())
    print('Dates',days[0][0],days[-1][0],len(days))
    def zero(db,label,query):
        compare(label,db.execute(query).fetchone()[0],0)
    zero(o,'historical drafts',"""select count(*) from (
        select state from sale_order where date_order<'2026-01-01' union all
        select state from purchase_order where date_order<'2026-01-01' union all
        select state from account_move where invoice_date<'2026-01-01') x where state<>'draft'""")
    zero(o,'sale lines, shipments and bills',"""select count(*) from sale_order s
        left join sale_order_line l on l.order_id=s.id
        left join stock_move m on m.sale_line_id=l.id
        left join account_move a on a.sale_id=s.id
        left join account_move_line b on b.move_id=a.id and b.product_id=l.product_id
        where s.date_order>='2026-01-01' and (m.id is null or b.id is null or s.state<>'sale' or a.state<>'posted'
        or s.partner_id<>a.partner_id or m.date<s.date_order or a.invoice_date<>m.date::date or m.product_id<>l.product_id
        or m.quantity<>l.product_uom_qty or b.quantity<>m.quantity or b.price_unit<>l.price_unit or b.tax_id<>l.tax_id
        or l.price_unit<=0 or m.location_dest_id<>'sim.customer')""")
    zero(o,'purchase receipts',"""select count(*) from purchase_order p left join purchase_order_line l on p.id=l.order_id
        left join stock_move m on l.id=m.purchase_line_id where p.date_order>='2026-01-01' and
        (m.id is null or m.location_id<>'sim.vendor' or m.date<p.date_order or m.quantity<>l.product_qty or
         m.product_id<>l.product_id or l.price_unit<=0 or l.tax_id<>'sim.purchase_unknown')""")
    zero(f,'recipe quantities',"""select count(*) from production p join bom b on p.product=b.product
        left join consumption c on c.job=p.id and c.component=b.component where c.qty is distinct from
        b.per_unit*(p.good+case when b.basis='attempt' then p.rejects else 0 end)""")
    def match(label,a,b):
        compare(label,Counter(f.execute(a)),Counter(o.execute(b)))
    match('finished receipts',"select id,day,product,good from production",
          "select reference,date::date,product_id,quantity from stock_move where location_id='sim.production'")
    match('yarn usage',"select job,day,component,qty from consumption join production on job=id where origin='NOOL'",
          "select reference,date::date,product_id,quantity from stock_move where location_dest_id='sim.production'")
    compare('textile receipts',Counter(f.execute("select id,day,material,qty from textile_purchase")),
            Counter(f.execute("select purchase,day,material,delta from textile_move where delta>0")))
    compare('textile usage',Counter(f.execute("select job,day,component,qty from consumption join production on job=id where origin='TEXTILE'")),
            Counter(f.execute("select job,day,material,-delta from textile_move where delta<0")))
    fabric=Counter()
    for m,q in f.execute('select material,delta from textile_move order by day,delta desc,id'):
        fabric[m]+=q
        if fabric[m]<0:
            raise ValueError('Negative textile stock')
    compare('textile stock',fabric,Counter(dict(f.execute('select * from textile_stock'))))
    balance=Counter(dict(o.execute('select product_id,quantity from sim_control.opening')))
    compare('opening',sum(balance.values()),27370)
    changes={}
    for d,m,src,dst,q,state in o.execute('select date::date,product_id,location_id,location_dest_id,quantity,state from stock_move sm order by sm.date,sm.id'):
        if state!='done' or (src==STOCK)==(dst==STOCK):
            raise ValueError('Invalid stock movement')
        changes.setdefault(d,[]).append((m,q if dst==STOCK else -q))
    snapshots={}
    for d,m,q in o.execute('select * from sim_control.balance'):
        snapshots.setdefault(d,{})[m]=q
    for d,_ in days:
        for m,q in changes.pop(d,[]):
            balance[m]+=q
            if balance[m]<0:
                raise ValueError((d,m))
        if dict(balance)!=snapshots.pop(d):
            raise ValueError(('daily balance',d))
    compare('extra dates',(changes,snapshots),({},{}))
    compare('daily balances and closing',dict(balance),dict(o.execute("select product_id,quantity from stock_quant")))
    for db,label,query in [
        (o,'sales, lines, units, net',"select count(distinct order_id),count(*),sum(product_uom_qty),sum(product_uom_qty*price_unit) from sale_order_line where id like 'gen.%'"),
        (o,'invoices, lines, units, net',"select count(distinct move_id),count(*),sum(quantity),sum(quantity*price_unit) from account_move_line where id like 'gen.%'"),
        (o,'yarn orders, kg',"select count(*),sum(product_qty) from purchase_order_line where id like 'gen.%'"),
        (f,'jobs, good, rejects','select count(*),sum(good),sum(rejects) from production'),
        (f,'textile purchases, materials, suppliers','select count(*),count(distinct material),count(distinct supplier) from textile_purchase'),
        (f,'textile balances by unit','select unit,sum(qty) from textile_stock s join material m on s.material=m.id group by unit'),
        (o,'closing by sale_ok','select sale_ok,count(*),sum(quantity) from stock_quant q join product_product p on q.product_id=p.id group by sale_ok'),
        (o,'moves','select count(*) from stock_move')]:
        print(label,db.execute(query).fetchall())



def main():
    from scripts.central_cdc import connect
    from scripts.operations_quality import evaluate
    def record(rule,ok,count=None,warning=False):
        print('PASS' if ok else 'WARN' if warning else 'BLOCKED',rule,count)
        if not ok and not warning:
            raise RuntimeError(rule)
    with connect('odoo_sim') as o:
        o.execute('set transaction isolation level repeatable read read only')
        o.execute('set local search_path=odoo_sim,factory')
        last=o.execute('select max(day) from sim_control.days').fetchone()[0]
        evaluate(o,o,last,record,'archive')


if __name__=='__main__':
    main()
