"""Operational quality gate. No reads from the retired migration stack."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from uuid import uuid4

from psycopg.types.json import Jsonb

DDL = """
CREATE SCHEMA IF NOT EXISTS governance;
CREATE TABLE IF NOT EXISTS governance.quality_runs(
    run_id uuid PRIMARY KEY, recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor text NOT NULL DEFAULT session_user, stage text NOT NULL, ruleset text NOT NULL,
    sources text[] NOT NULL, closed_through date, status text NOT NULL
    CHECK(status IN ('PASS','WARN','BLOCKED')), checks jsonb NOT NULL);
REVOKE ALL ON SCHEMA governance FROM PUBLIC;
REVOKE ALL ON governance.quality_runs FROM PUBLIC;
CREATE OR REPLACE VIEW governance.release_status AS
SELECT run_id,recorded_at,closed_through,status,
    coalesce(stage='close' AND status IN ('PASS','WARN') AND
        closed_through=(now() AT TIME ZONE 'Africa/Cairo')::date-1
        AND closed_through=(SELECT max(day) FROM sim_control.days),false) AS ready
FROM governance.quality_runs ORDER BY recorded_at DESC LIMIT 1;
REVOKE ALL ON governance.release_status FROM PUBLIC;
"""

SOURCES = ['odoo_sim.odoo_sim','odoo_sim.sim_control','factory_operations_sim.factory']
RULESET = 'operations-2026-v1'


def gate(o, f, stage='close'):
    from scripts.verify_operations import reconcile
    if not o.autocommit or not f.autocommit:
        raise RuntimeError('Quality audit requires dedicated autocommit connections')
    o.execute(DDL)
    run_id = uuid4()
    checks = []
    last = None

    def record(name, passed, count=None, warning=False):
        state = 'PASS' if passed else ('WARN' if warning else 'BLOCKED')
        checks.append(dict(rule=name, status=state, exceptions=count))
        if not passed and not warning:
            raise ValueError(name)

    def save(status):
        o.execute("""INSERT INTO governance.quality_runs
            (run_id,stage,ruleset,sources,closed_through,status,checks)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (run_id,stage,RULESET,SOURCES,last,status,Jsonb(checks)))
        print('Governance',run_id,stage,last,status,len(checks),'checks',flush=True)

    try:
        with o.transaction(),f.transaction():
            for db in (o,f):
                db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            last = o.execute('select max(day) from sim_control.days').fetchone()[0]
            evaluate(o,f,last,record,stage)
    except Exception as error:
        if not checks or checks[-1]['status']!='BLOCKED':
            checks.append(dict(rule='ledger reconciliation or source error',status='BLOCKED',error=type(error).__name__))
        save('BLOCKED')
        raise
    save('WARN' if any(c['status']=='WARN' for c in checks) else 'PASS')


def evaluate(o,f,last,record,stage):
    from scripts.verify_operations import reconcile
    yesterday = datetime.now(ZoneInfo('Africa/Cairo')).date()-timedelta(days=1)
    record('completed Cairo day',last is not None and last<=yesterday)
    record('fresh through yesterday',last==yesterday,warning=stage in ('before','archive'))
    for db,name,sql in [
        (o,'duplicate customer or supplier reference',"""select count(*) from
           (select ref,customer_rank,supplier_rank from res_partner group by 1,2,3 having count(*)>1) t"""),
        (o,'invalid contact identifiers',"select count(*) from res_partner where btrim(name)='' or btrim(ref)=''"),
        (o,'active sellable stock',"""select count(*) from stock_quant q join product_product p on p.id=q.product_id
            where q.quantity<0 or q.as_of<>(select max(day) from sim_control.days)
            or (p.sale_ok and (p.list_price is null or p.list_price<=0))"""),
        (o,'one invoice per new sale',"""select count(*) from (select s.id from sale_order s
            left join account_move a on a.sale_id=s.id where s.date_order>='2026-01-01'
            group by s.id having count(a.id)<>1) t"""),
        (o,'invoice coverage and totals',"""with s as
            (select h.id,l.product_id,l.product_uom_qty qty,l.price_unit,l.tax_id from sale_order h
             join sale_order_line l on l.order_id=h.id where h.date_order>='2026-01-01'),
            b as (select a.sale_id,l.product_id,l.quantity,l.price_unit,l.tax_id from account_move a
             left join account_move_line l on a.id=l.move_id where a.invoice_date>='2026-01-01')
            select count(*) from ((table s except all table b) union all (table b except all table s)) x"""),
        (o,'one delivery per new sale line',"""select count(*) from (select l.id from sale_order s
           join sale_order_line l on s.id=l.order_id left join stock_move m on m.sale_line_id=l.id
           where s.date_order>='2026-01-01' group by l.id having count(m.id)<>1) x"""),
        (o,'one receipt per new purchase line',"""select count(*) from (select l.id from purchase_order p
           join purchase_order_line l on p.id=l.order_id left join stock_move m on m.purchase_line_id=l.id
           where p.date_order>='2026-01-01' group by l.id having count(m.id)<>1) x"""),
        (o,'dates belong to closed days',"""select count(*) from (
           select date_order::date d from sale_order union all select date_order::date from purchase_order
           union all select invoice_date from account_move) t left join sim_control.days on day=d
           where d>='2026-01-01' and day is null"""),
        (f,'factory source dates',"""select count(*) from (
           select day from production union all select day from textile_move union all select day from textile_purchase
           ) t left join outbox b using(day) where b.day is null"""),
        (f,'component provenance',"""select count(*) from consumption c join production p on p.id=c.job
           left join bom b on b.product=p.product and b.component=c.component
           where b.product is null or c.origin is distinct from b.origin or c.qty is null"""),
        (f,'material stock coverage',"""select count(*) from material m left join textile_stock t on m.id=t.material
          where t.qty is null or t.qty<0 or unit not in ('piece','meter','kg')"""),
        (f,'complete production records',"""select count(*) from production p where good is null or rejects is null
          or not exists(select 1 from bom where product=p.product)"""),
    ]:
        count=db.execute(sql).fetchone()[0]
        record(name,count==0,count)
    for name,sql in [
        ('customer city missing',"select count(*) from res_partner where customer_rank=1 and nullif(trim(city),'') is null"),
        ('purchase tax unknown',"select count(*) from account_tax where usage='purchase' and rate_pct is null")]:
        count=o.execute(sql).fetchone()[0]
        record(name,count==0,count,warning=True)
    reconcile(o,f,record)
