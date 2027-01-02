"""Build odoo_ready, validate, export CSV files and reconcile: python -m migration.odoo.run"""
import csv
import hashlib
import json
from migration.odoo import approvals
import os
import re
import shutil
import sys
from decimal import Decimal
from tempfile import TemporaryDirectory
from uuid import uuid4

from config.paths import DATA_DIR, MIGRATION_DIR, ROOT_DIR
from migration.utils.db import get_connection

SQL = MIGRATION_DIR / "odoo"
OUT = DATA_DIR / "odoo_export"
REPORT = ROOT_DIR / "docs" / "ODOO_RECONCILIATION.md"
# Never infer a target database identifier from a display name or company number.
SALES_TAX = os.getenv("ODOO_SALES_VAT_XID", "").strip()
JOURNAL = os.getenv("ODOO_JOURNAL_XID", "").strip()
ACCOUNT = os.getenv("ODOO_INCOME_ACCOUNT_XID", "").strip()
DOCS_PER_FILE = 2000

AUDIT = """
CREATE TABLE IF NOT EXISTS audit.odoo_exports (
    export_id uuid, file_name text, entity text, rows bigint NOT NULL, sha256 char(64) NOT NULL,
    inventory_approved_by text, exported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (export_id, file_name));
CREATE TABLE IF NOT EXISTS audit.odoo_errors (
    export_id uuid, entity text, external_id text, error text,
    logged_at timestamptz NOT NULL DEFAULT clock_timestamp());
"""


def pairs(text):
    """'odoo_column:db_column' items."""
    return [tuple(item.split(":")) for item in text.split()]


PARTNER = pairs("id:external_id name:name ref:ref company_type:company_type country_id/id:country_xid")
PRODUCT = pairs(
    "id:external_id name:name default_code:default_code type:type is_storable:is_storable "
    "sale_ok:sale_ok purchase_ok:purchase_ok uom_id/id:uom_xid categ_id/id:category_xid "
    "taxes_id/id:sales_tax supplier_taxes_id/id:purchase_tax")
FLAT = [
    ("01_partner_tags", "partner_categories", "true", pairs("id:external_id name:name")),
    ("02_product_categories", "product_categories", "true", pairs("id:external_id name:name")),
    ("03_customers", "partners", "customer_rank=1", PARTNER + pairs(
        "city:city state_id/id:state_xid category_id/id:category_xid customer_rank:customer_rank")),
    ("04_suppliers", "partners", "supplier_rank=1", PARTNER + pairs("supplier_rank:supplier_rank")),
    ("05_materials", "products", "purchase_ok", PRODUCT),
    ("06_products", "products", "sale_ok", PRODUCT + pairs("list_price:list_price standard_price:standard_price")),
]
ORDER = pairs("id:external_id name:name partner_id/id:partner_xid date_order:order_date")
LINE = pairs("order_line/id:external_id order_line/product_id/id:product_xid "
             "order_line/price_unit:price_unit order_line/tax_ids/id:sales_tax")
SALE = LINE + pairs("order_line/product_uom_qty:quantity")
PURCHASE = LINE + pairs("order_line/product_qty:quantity")
DOCUMENTS = [
    ("07_purchase_orders", "purchase_orders", "purchase_order_lines", "order_xid",
     "partner_ref IS NULL", ORDER + pairs("partner_ref:partner_ref"), PURCHASE),
    ("08_sales_orders", "sales_orders", "sales_order_lines", "order_xid", "source_system='NOOL'", ORDER, SALE),
    ("09_field_sales", "sales_orders", "sales_order_lines", "order_xid", "source_system='EXCEL'",
     ORDER + pairs("client_order_ref:client_order_ref"), SALE),
    ("10_invoices", "invoices", "invoice_lines", "invoice_xid", "true",
     pairs("id:external_id move_type:move_type partner_id/id:partner_xid invoice_date:invoice_date "
           "ref:ref invoice_origin:invoice_origin journal_id/id:journal"),
     pairs("invoice_line_ids/id:external_id invoice_line_ids/product_id/id:product_xid "
           "invoice_line_ids/quantity:quantity invoice_line_ids/price_unit:price_unit "
           "invoice_line_ids/tax_ids/id:sales_tax invoice_line_ids/account_id/id:account")),
]


def query(db, sql):
    cur = db.execute(sql)
    names = [c.name for c in cur.description]
    return [dict(zip(names, row)) for row in cur]


def write(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(header)
        out.writerows(rows)
    return len(rows)


def export(db, folder):
    for subdir in ("approved", "pending_approval", "excluded", "reports"):
        (folder / subdir).mkdir()
    files = []

    def save(name, entity, columns, rows):
        file = f"{approvals.destination(name)}/{name}.csv"
        files.append((file, entity, write(folder / file, columns, rows)))

    for name, table, condition, columns in FLAT:
        rows = []
        for row in query(db, f"SELECT * FROM odoo_ready.{table} WHERE {condition} ORDER BY external_id"):
            row["sales_tax"] = SALES_TAX if row.get("sale_ok") else ""
            row["purchase_tax"] = ""
            rows.append([row[c] for _, c in columns])
        save(name, table, [h for h, _ in columns], rows)

    for name, table, detail, link, condition, head_cols, line_cols in DOCUMENTS:
        lines = {}
        sql = (f"SELECT l.* FROM odoo_ready.{detail} l JOIN "
               f"(SELECT external_id FROM odoo_ready.{table} WHERE {condition}) h "
               f"ON h.external_id=l.{link} ORDER BY l.external_id")
        for line in query(db, sql):
            line["sales_tax"] = SALES_TAX if name in ("08_sales_orders", "09_field_sales", "10_invoices") else ""
            line["account"] = ACCOUNT
            lines.setdefault(line[link], []).append(line)
        headers = query(db, f"SELECT * FROM odoo_ready.{table} WHERE {condition} ORDER BY external_id")
        columns = [h for h, _ in head_cols + line_cols]
        for part, start in enumerate(range(0, len(headers), DOCS_PER_FILE), 1):
            rows = []
            for head in headers[start:start + DOCS_PER_FILE]:
                head["journal"] = JOURNAL
                for i, line in enumerate(lines[head["external_id"]]):
                    rows.append([head[c] if i == 0 else "" for _, c in head_cols] + [line[c] for _, c in line_cols])
            save(f"{name}_part{part:02d}", table, columns, rows)

    stock = query(db, "SELECT * FROM odoo_ready.opening_stock ORDER BY external_id")
    fields = "product_xid location_xid inventory_quantity".split()
    save("11_opening_stock", "opening_stock",
         ["product_id/id", "location_id/id", *fields[2:]], [[r[c] for c in fields] for r in stock])
    return files


def read_back(folder, files):
    """Count records and amounts from the CSV files themselves, not from the database."""
    result = {}
    ids = set()
    defined = {"id", "order_line/id", "invoice_line_ids/id"}
    known = {"base.eg", "stock.stock_location_stock", "uom.product_uom_unit",
             "uom.product_uom_meter", "uom.product_uom_kgm", SALES_TAX, ACCOUNT, JOURNAL}
    known.update("base.state_eg_" + code for code in "c pts gz ast alx ba dk gh is bns".split())
    for file, entity, expected in files:
        seen = 0
        with (folder / file).open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                seen += 1
                for field, value in row.items():
                    if not value:
                        continue
                    if field in defined:
                        if value in ids or not re.fullmatch(r"(nool|nool_excel)[.][A-Za-z0-9_-]+", value):
                            raise ValueError(f"{file}: invalid or duplicate ID {value}")
                        ids.add(value)
                    elif field.endswith("/id") and value not in ids and value not in known:
                        raise ValueError(f"{file}: unresolved reference {value}")
                stats = result.setdefault(entity, [0, 0, Decimal(0)])
                stats[0] += bool(row.get("id") or row.get("product_id/id"))
                for prefix, qty in (("order_line", "product_uom_qty"), ("order_line", "product_qty"),
                                    ("invoice_line_ids", "quantity")):
                    if row.get(f"{prefix}/{qty}"):
                        stats[1] += 1
                        stats[2] += Decimal(row[f"{prefix}/{qty}"]) * Decimal(row[f"{prefix}/price_unit"])
                if row.get("inventory_quantity"):
                    stats[2] += Decimal(row["inventory_quantity"])
        if seen != expected:
            raise ValueError(f"{file}: expected {expected} rows, got {seen}")
    return result


# name, Silver query, odoo_ready table, amount expression, rejected-error entity, exported entity, exported index
CHECKS = [
    ("Partners", "SELECT (SELECT count(*) FROM silver.customers WHERE is_active)+(SELECT count(*) FROM silver.suppliers WHERE is_active), 0",
     "partners", "0", "partners", "partners", 0),
    ("Products and materials", "SELECT (SELECT count(*) FROM silver.products WHERE is_active)+(SELECT count(*) FROM silver.materials WHERE is_active), 0",
     "products", "0", "products", "products", 0),
    ("Sales orders", "SELECT (SELECT count(*) FROM silver.sales_orders WHERE is_active)+(SELECT count(*) FROM silver.field_sales WHERE is_active), 0",
     "sales_orders", "0", "sales_orders", "sales_orders", 0),
    ("Sales lines (amount EGP)", """SELECT count(*), sum(a) FROM (SELECT line_total_egp a FROM silver.sales_lines WHERE is_active
        UNION ALL SELECT qty*price_egp FROM silver.field_sales WHERE is_active) x""",
     "sales_order_lines", "sum(line_total)", "sales_order_lines", "sales_orders", 1),
    ("Purchase orders", "SELECT count(*), 0 FROM silver.purchase_orders WHERE is_active",
     "purchase_orders", "0", "purchase_orders", "purchase_orders", 0),
    ("Purchase lines (amount EGP)", "SELECT count(*), sum(quantity*unit_cost_egp) FROM silver.purchase_lines WHERE is_active",
     "purchase_order_lines", "sum(line_total)", "purchase_order_lines", "purchase_orders", 1),
    ("Invoices", "SELECT count(*), 0 FROM silver.invoices WHERE is_active",
     "invoices", "0", "invoices", "invoices", 0),
    ("Invoice lines (net EGP)", """SELECT count(*), sum(l.line_total_egp) FROM silver.invoices i
        JOIN silver.sales_lines l USING (source_system, sales_order_id) WHERE i.is_active AND l.is_active""",
     "invoice_lines", "sum(line_total)", "invoice_lines", "invoices", 1),
    ("Opening stock (quantity)", "SELECT count(*), sum(physical_qty) FROM silver.stock_count WHERE is_active "
        "AND count_date=(SELECT max(count_date) FROM silver.stock_count WHERE is_active)",
     "opening_stock", "sum(inventory_quantity)", "opening_stock", "opening_stock", 0),
]


def snapshot_amounts(db):
    """Keep held amounts so exclusions cannot hide a reconciliation failure."""
    db.execute("""
        CREATE TEMP TABLE before_holds ON COMMIT DROP AS
        SELECT 'sales_order_lines' AS entity, external_id, line_total AS amount FROM odoo_ready.sales_order_lines
        UNION ALL SELECT 'purchase_order_lines', external_id, line_total FROM odoo_ready.purchase_order_lines
        UNION ALL SELECT 'invoice_lines', external_id, line_total FROM odoo_ready.invoice_lines
        UNION ALL SELECT 'opening_stock', external_id, inventory_quantity FROM odoo_ready.opening_stock
    """)


def reconcile(db, exported):
    rows, ok = [], True
    for name, silver_sql, table, amount, errors, entity, index in CHECKS:
        s_count, s_amount = db.execute(silver_sql).fetchone()
        r_count, r_amount = db.execute(f"SELECT count(*), coalesce({amount},0) FROM odoo_ready.{table}").fetchone()
        rejected = db.execute("SELECT count(DISTINCT external_id) FROM errs WHERE entity=%s", (errors,)).fetchone()[0]
        held_amount = db.execute("""
            SELECT coalesce(sum(amount),0) FROM before_holds b WHERE entity=%s
            AND EXISTS (SELECT FROM errs e WHERE e.entity=b.entity AND e.external_id=b.external_id)
        """, (errors,)).fetchone()[0] if rejected else 0
        excluded, removed = db.execute("""
            SELECT count(*), coalesce(sum(b.amount),0) FROM exclusions e
            LEFT JOIN before_holds b USING(entity,external_id) WHERE e.entity=%s
        """, (errors,)).fetchone()
        match = (s_count == r_count + rejected + excluded
                 and (s_amount or 0) == r_amount + held_amount + removed)
        stats = exported.get(entity, [0, 0, Decimal(0)])
        count = stats[index]
        match = match and count == r_count
        if index == 1 or table == "opening_stock":
            match = match and stats[2] == r_amount
        status = "MATCH" if match else "MISMATCH"
        ok = ok and match
        rows.append(f"| {name} | {s_count} | {excluded} | {rejected} | {r_count} | {count} | {s_amount or 0} | {removed} | {r_amount} | {status} |")
    return rows, ok


def main():
    if len(sys.argv) > 1:
        raise SystemExit("Review-only run. Approval flags are disabled.")
    profile = approvals.load_profile()
    export_id = uuid4()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent, prefix=".odoo-") as staging, get_connection() as db:
        temp = OUT.parent / staging / "drafts"
        temp.mkdir()
        db.autocommit = True
        db.execute(AUDIT)
        if not db.execute("SELECT pg_try_advisory_lock(89054213)").fetchone()[0]:
            raise RuntimeError("Another pipeline stage is active")
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            publication = db.execute("""
                SELECT publication_id, count(distinct dataset) FROM audit.silver_publications
                GROUP BY publication_id ORDER BY max(published_at) DESC LIMIT 1
            """).fetchone()
            if not publication or publication[1] != 14:
                raise RuntimeError("Expected a complete Silver publication")
            db.execute((SQL / "transform.sql").read_text())
            snapshot_amounts(db)
            db.execute((SQL / "validate.sql").read_text())
            approvals.apply_scope(db, profile, (SQL / "scope.sql").read_text())
            files = export(db, temp)
            report, ok = reconcile(db, read_back(temp, files))
            if not ok:
                print("\n".join(report))
                raise RuntimeError("Reconciliation mismatch: nothing was published")
            db.execute("INSERT INTO audit.odoo_errors(export_id,entity,external_id,error) "
                       "SELECT %s,entity,external_id,error FROM errs", (export_id,))
            approvals.record(db, profile, export_id, publication[0])
            manifest = {"export_id":str(export_id), "silver_publication":str(publication[0]),
                        "profile":profile, "profile_sha256":approvals.PROFILE_HASH,
                        "status":"ENGINEERING_HANDOVER_ONLY", "files":[]}
            for path, cols, sql in [
                ("excluded/exclusions.csv", ["entity","external_id","reason"], """
                    SELECT * FROM exclusions UNION ALL SELECT entity,external_id,error FROM errs ORDER BY 1,2"""),
                ("reports/inventory_variances.csv", ["product","date","physical","book","variance"], """
                    SELECT product_xid,count_date,inventory_quantity,book_qty,variance
                    FROM odoo_ready.opening_stock WHERE variance<>0 ORDER BY 1"""),
            ]:
                files.append((path, "review", write(temp/path, cols, db.execute(sql).fetchall())))
            for file, entity, count in files:
                digest = hashlib.sha256((temp / file).read_bytes()).hexdigest()
                manifest["files"].append(dict(file=file,rows=count,sha256=digest))
                actor = profile["approved_by"] if entity == "opening_stock" else None
                db.execute("INSERT INTO audit.odoo_exports(export_id,file_name,entity,rows,sha256,inventory_approved_by) "
                           "VALUES (%s,%s,%s,%s,%s,%s)", (export_id, file, entity, count, digest, actor))
            (temp / "reports/manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
            decisions = db.execute("SELECT * FROM odoo_ready.pending_approval ORDER BY 1").fetchall()
            warnings = db.execute("SELECT ref FROM odoo_ready.partners WHERE customer_rank=1 AND city IS NULL ORDER BY ref").fetchall()
            duplicate_names = db.execute("""
                SELECT customer_rank, count(*) FROM (
                    SELECT customer_rank,name FROM odoo_ready.partners GROUP BY 1,2 HAVING count(*)>1
                ) d GROUP BY 1 ORDER BY 1 DESC""").fetchall()
            held = db.execute("SELECT DISTINCT entity,external_id,error FROM errs ORDER BY 1,2,3").fetchall()
            errors = db.execute("SELECT entity,error,count(*) FROM errs GROUP BY 1,2 ORDER BY 1,2").fetchall()

        previous = OUT.with_name(f"odoo_export.{export_id}.previous")
        if OUT.exists():
            OUT.rename(previous)
        try:
            temp.rename(OUT)
        except Exception:
            if previous.exists():
                previous.rename(OUT)
            raise
        if previous.exists():
            shutil.rmtree(previous)
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text("\n".join([
            "# Odoo Reconciliation Report (Silver vs odoo_ready vs CSV)", "",
            f"Export ID: `{export_id}`. Silver publication: `{publication[0]}`.", "",
            "**Engineering sign-off NOOL-2025-v1. No import performed. D8 pending.**", "",
            "CSV counts include approved data and pending drafts. D4 exclusions and D6 holds stay in Silver. See [approval requirements](ODOO_HANDOVER.md).", "",
            "| Entity | Silver | Excluded | Held | In scope | CSV | Silver amount | Excluded amount | Scoped amount | Status |",
            "|---|---|---|---|---|---|---|---|---|---|", *report, "",
            "## Held rows", "",
            *([f"- {e} / {r}: {n}" for e, r, n in errors] or ["No rows were rejected."]), "",
            *[f"- {e} / {key} / {reason}" for e,key,reason in held], "",
            "## Pending decisions and review totals", "",
            "| Scope | Records | Amount or quantity | Reason |", "|---|---:|---:|---|",
            *[f"| {scope} | {count} | {amount if amount is not None else '-'} | {reason} |" for scope,count,amount,reason in decisions], "",
            "## Warnings", "",
            f"- Missing city ({len(warnings)}): " + ", ".join(r[0] for r in warnings),
            *[f"- Shared {'customer' if rank else 'supplier'} names: {n}" for rank,n in duplicate_names],
        ]) + "\n", encoding="utf-8")
        shutil.copyfile(REPORT, OUT / "reports/reconciliation.md")
    print("\n".join(report))
    print(f"Engineering handover (D8 pending): generated {len(files)} files to {OUT}")


if __name__ == "__main__":
    main()
