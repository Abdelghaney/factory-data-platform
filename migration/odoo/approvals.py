"""Versioned approval for the simulated 2025 handover. No Odoo connection."""
import hashlib
import json
from pathlib import Path

from config.paths import ROOT_DIR

CONFIG = ROOT_DIR / "config/migration_approvals.json"
# Pin the agreed scope. A changed decision requires a reviewed profile and tests.
PROFILE_HASH = "8d56d30c0e5a231600f7f4afaacac9e361b17c075652b446fb310c026679c075"
APPROVED = {"01_partner_tags", "02_product_categories", "03_customers", "04_suppliers"}
PENDING = {"05_materials", "06_products", "07_purchase_orders", "08_sales_orders",
           "09_field_sales", "10_invoices", "11_opening_stock"}


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def load_profile(path=CONFIG):
    profile = json.loads(Path(path).read_text(encoding="utf-8"))
    if digest(profile) != PROFILE_HASH:
        raise ValueError("Unreviewed migration profile. Review decisions and scope before publication.")
    return profile


def destination(name):
    prefix, _, number = name.rpartition("_part")
    group = prefix if number.isdigit() else name
    if group in APPROVED:
        return "approved"
    if group in PENDING:
        return "pending_approval"
    raise ValueError(f"No handover policy for {name}")


def verify_stock(rows, profile):
    text = "\n".join("|".join(map(str, row)) for row in rows)
    if hashlib.sha256(text.encode()).hexdigest() != profile["decisions"]["D3"]["stock_sha256"]:
        raise ValueError("D3: count changed. Reconcile and renew inventory approval.")


def apply_scope(db, profile, sql):
    # A newly held document must never silently change an approved batch.
    holds = db.execute("SELECT DISTINCT entity,external_id FROM errs ORDER BY 1,2").fetchall()
    if holds != [("products", "nool.product_" + profile["decisions"]["D6"]["product"])]:
        raise ValueError("D6: unexpected holds or product correction. Renew scope approval.")
    db.execute(sql)
    stock = db.execute("""SELECT product_xid,count_date,inventory_quantity,book_qty,variance
                          FROM odoo_ready.opening_stock ORDER BY 1""").fetchall()
    verify_stock(stock, profile)
    counts = dict(db.execute("SELECT entity,count(*) FROM exclusions GROUP BY 1"))
    if counts != dict(partners=97, products=48, purchase_orders=16255, purchase_order_lines=32510):
        raise ValueError(f"D4: unexpected textile scope {counts}")
    totals = dict(db.execute("SELECT scope,records FROM odoo_ready.pending_approval"))
    expected = {"Materials":12, "Products":422, "Purchases":730, "Sales":8843,
                "Field sales":195, "Invoices":8843, "Opening stock":80}
    if totals != expected:
        raise ValueError(f"Unexpected handover totals {totals}")
    partners = db.execute("""SELECT count(*) FILTER (WHERE customer_rank=1),
        count(*) FILTER (WHERE supplier_rank=1), count(*) FILTER (WHERE customer_rank=1 AND city IS NULL),
        count(*) FILTER (WHERE company_type IS DISTINCT FROM 'company') FROM odoo_ready.partners""").fetchone()
    if partners != (4746, 12, 22, 0):
        raise ValueError("D7: contact scope changed")


def record(db, profile, export_id, publication):
    db.execute("""CREATE TABLE IF NOT EXISTS audit.migration_approvals (
        export_id uuid, publication_id uuid NOT NULL, decision_id text, status text NOT NULL,
        decision jsonb NOT NULL, approved_by text, recorded_at timestamptz DEFAULT clock_timestamp(),
        profile_version text NOT NULL, profile_sha256 text NOT NULL,
        PRIMARY KEY(export_id, decision_id))""")
    for key, decision in profile["decisions"].items():
        actor = profile["approved_by"] if decision["status"] == "APPROVED" else None
        db.execute("""INSERT INTO audit.migration_approvals
            (export_id,publication_id,decision_id,status,decision,approved_by,profile_version,profile_sha256)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (export_id, publication, key, decision["status"], json.dumps(decision), actor,
             profile["version"], PROFILE_HASH))

