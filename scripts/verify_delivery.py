"""Read-only release proof. Airflow retains the task result and logs."""
import os
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from scripts.central_cdc import connect

def verify():
    air=os.environ['NOOL_AIRFLOW_RUN']
    with connect('odoo_sim') as o,connect('factory_dw') as d:
        for db in (o,d):
            db.execute('set transaction isolation level repeatable read read only')
        row=d.execute("""select r.generation_run,r.bronze_run,s.run,g.run,b.closed_through,r.events,r.days_added
          from nool.delivery_runs r join nool.runs b on b.batch=r.bronze_run
          join silver.audit s on s.bronze_run=b.batch join gold.audit g on g.silver_run=s.run
          where r.airflow_run=%s and s.airflow_run=r.airflow_run and g.airflow_run=r.airflow_run
          and b.status in ('PASS','WARN') and s.status in ('PASS','WARN') and g.status in ('PASS','WARN')
          and g.run=(select run from gold.kpis limit 1) order by g.finished desc limit 1""",(air,)).fetchone()
        if not row:
            raise RuntimeError('No matching publication')
        gen,batch,silver,gold,day,n,days=row
        expected=datetime.now(ZoneInfo('Africa/Cairo')).date()-timedelta(days=1)
        if day!=expected or day!=o.execute('select max(day) from sim_control.days').fetchone()[0]:
            raise RuntimeError('Stale close')
        ids={r[0] for r in o.execute("select eid from governance.nool_events where generation_run=%s",(gen,))}
        applied={r[0] for r in d.execute("select eid from nool.applied where batch=%s",(batch,))}
        if len(applied)!=n or not ids.issubset(applied) or bool(days)!=bool(ids):
            raise RuntimeError('CDC delivery gap')
        source=o.execute("""select count(*),sum(l.product_uom_qty),sum(l.product_uom_qty*l.price_unit)
             from odoo_sim.sale_order_line l join odoo_sim.sale_order h on h.id=l.order_id
             where h.date_order::date=%s and h.state='sale'""",(day,)).fetchone()
        target=d.execute("""select count(*),sum(qty),sum(net_egp) from gold.fact_sales
             where date_key=%s and gold_run=%s""",(day,gold)).fetchone()
        if source!=target or not target[0]:
            raise RuntimeError('Daily sales mismatch')
        print('Verified',air,'generator',gen,'bronze',batch,'silver',silver,'gold',gold,
              'date',day,'days added',days,'generated events',len(ids),'applied',n,'sales',target)
if __name__=='__main__':
    verify()

