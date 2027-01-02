"""Load the NOOL simulation once. Repeat with --verify for read-only reconciliation."""
import sys
import json
from uuid import UUID
from config.settings import bootstrap_settings
from scripts.bootstrap import connect
from migration.utils.db import get_connection
from migration.odoo import sim_release as sim

DB = "odoo_sim"

def check(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: {actual} != {expected}")

def reconcile(db):
    q = db.execute
    q("SET LOCAL search_path=odoo_sim")
    counts = {}
    for t, (_, _, cols) in sim.tables.items():
        cur = q(f"SELECT * FROM {t}")
        check([c.name for c in cur.description], [c[0] for c in cols], t)
        def norm(v, kind):
            if v is None or v == "":
                return None
            if kind == "b":
                return str(v).lower()
            if kind.rstrip("?") == "n":
                from decimal import Decimal
                return Decimal(v)
            return str(v)
        def normalized(data):
            return {r[0]: tuple(norm(v,k) for v,(_,k,_) in zip(r,cols)) for r in data}
        saved = normalized(cur)
        original = normalized(sim.rows[t])
        check(len(saved),len(sim.rows[t]),t)
        if saved != original:
            raise ValueError("Content mismatch: "+t)
        counts[t]=len(saved)
    checks = [
        ("keys","select count(*) filter(where contype='p'),count(*) filter(where contype='f'),count(*) filter(where not convalidated) from pg_constraint where connamespace='odoo_sim'::regnamespace",(16,sum(k.rstrip('?') in sim.tables for _,_,cs in sim.tables.values() for _,k,_ in cs),0)),
        ("sales","select count(distinct order_id),sum(product_uom_qty*price_unit),sum(product_uom_qty*price_unit) filter(where source_system='EXCEL'),count(distinct order_id) filter(where source_system='EXCEL') from sale_order_line l join sale_order o on o.id=l.order_id",(9038,40233840,305890,195)),
        ("purchases","select count(distinct order_id), sum(product_qty*price_unit),count(rate_pct) from purchase_order_line l join account_tax a on a.id=l.tax_id",(730,8356344,0)),
        ("invoices","select count(distinct move_id), sum(quantity*price_unit), sum(quantity*price_unit*(1+rate_pct/100)) from account_move_line l join account_tax t on t.id=l.tax_id",(8843,39927950,45517863)),
        ("invalid invoice links","select count(*) from sale_order s left join account_move a on s.id=a.sale_id where (s.source_system='EXCEL')<>(a.id is null) or s.partner_id<>a.partner_id",(0,)),
        ("stock","select count(distinct product_id), sum(quantity),count(*) filter(where as_of<>'2025-12-31') from stock_quant",(80,27370,0)),
        ("non-drafts","select count(*) from (select state from sale_order union all select state from purchase_order union all select state from account_move) t where state <> 'draft'",(0,)),
        ("held product","select count(*) from product_product where default_code='PRD257'",(0,))]
    print(counts, sum(counts.values()))
    for label,sql,expected in checks:
        actual=q(sql).fetchone()
        check(actual,expected,label)
        print(label, *actual)

def main():
    if sys.argv[1:] not in ([],["--verify"]):
        raise SystemExit("Use --verify or no arguments")
    m=sim.load()
    folder=sim.ROOT_DIR/"data/odoo_sim_releases"/(sim.POLICY["version"]+"-"+m["export_id"])/"package"
    receipt=json.loads((folder/"approval.json").read_text())
    check(receipt["policy"],sim.POLICY,"policy")
    check(receipt["source_export"],m["export_id"],"export")
    check(receipt["silver_publication"],m["silver_publication"],"publication")
    with get_connection() as db:
        check(str(db.execute("select export_id from audit.odoo_exports order by exported_at desc limit 1").fetchone()[0]),m["export_id"],"latest export")
    data={}
    for t in sim.tables:
        f=t+".csv"
        data[t]=(folder/f).read_bytes()
        check(sim.sha(data[t]),receipt["files"][f]["sha256"],f)
    print("Verified source and release",m["export_id"],flush=True)
    if not sys.argv[1:]:
        with connect(bootstrap_settings(),"postgres") as admin:
            if not admin.execute("select 1 from pg_database where datname='odoo_sim'").fetchone():
                admin.execute("create database odoo_sim owner migration_user")
                admin.execute("revoke all on database odoo_sim from public")
                print("Created odoo_sim",flush=True)
        with get_connection(DB) as db:
            db.execute((folder/"schema.sql").read_text())
            for t,content in data.items():
                with db.cursor().copy(f"COPY odoo_sim.{t} FROM STDIN WITH (FORMAT csv, HEADER true)") as copy:
                    copy.write(content)
            db.execute("COMMENT ON SCHEMA odoo_sim IS 'NOOL-SIM-2025-v1 simulation only, export "+str(UUID(m['export_id']))+"'")
            reconcile(db)
        print("Committed",flush=True)
    with get_connection(DB) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        print(db.execute("select current_database(),current_user,inet_server_port()").fetchone())
        reconcile(db)
        print("Readback OK")

if __name__=="__main__":
    main()
