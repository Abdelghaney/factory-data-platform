"""Build odoo_ready, validate, export CSV files and reconcile: python -m migration.odoo.run"""
import argparse
import csv
import hashlib
import shutil
from decimal import Decimal
from uuid import uuid4

from config.paths import DATA_DIR, MIGRATION_DIR, ROOT_DIR
from migration.utils.db import get_connection

SQL = MIGRATION_DIR / "odoo"
OUT = DATA_DIR / "odoo_export"
REPORT = ROOT_DIR / "docs" / "ODOO_RECONCILIATION.md"
SALES_TAX = "14%"          # Must match the tax name in the target Odoo database.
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


# file, table, columns
FLAT = [
    ("01_res_partner_category", "partner_categories", pairs("id:external_id name:name")),
    ("02_res_partner", "partners", pairs(
        "id:external_id name:name ref:ref city:city country_id/id:country_xid "
        "category_id/id:category_xid customer_rank:customer_rank supplier_rank:supplier_rank")),
    ("03_product_product", "products", pairs(
        "id:external_id name:name default_code:default_code type:type is_storable:is_storable "
        "sale_ok:sale_ok purchase_ok:purchase_ok list_price:list_price "
        "standard_price:standard_price uom_id/id:uom_xid")),
]
# file, header table, line table, link column, header columns, line columns
DOCUMENTS = [
    ("04_sale_order", "sales_orders", "sales_order_lines", "order_xid",
     pairs("id:external_id partner_id/id:partner_xid date_order:order_date client_order_ref:client_order_ref"),
     pairs("order_line/id:external_id order_line/product_id/id:product_xid "
           "order_line/product_uom_qty:quantity order_line/price_unit:price_unit order_line/tax_ids:sales_tax")),
    ("05_purchase_order", "purchase_orders", "purchase_order_lines", "order_xid",
     pairs("id:external_id partner_id/id:partner_xid date_order:order_date partner_ref:partner_ref"),
     pairs("order_line/id:external_id order_line/product_id/id:product_xid "
           "order_line/product_qty:quantity order_line/price_unit:price_unit "
           "order_line/date_planned:date_planned")),
    ("06_account_move", "invoices", "invoice_lines", "invoice_xid",
     pairs("id:external_id move_type:move_type partner_id/id:partner_xid invoice_date:invoice_date "
           "ref:ref invoice_origin:invoice_origin"),
     pairs("invoice_line_ids/id:external_id invoice_line_ids/product_id/id:product_xid "
           "invoice_line_ids/quantity:quantity invoice_line_ids/price_unit:price_unit "
           "invoice_line_ids/tax_ids:sales_tax")),
]
STOCK = ("07_stock_quant", "opening_stock", pairs(
    "id:external_id product_id/id:product_xid location_id/id:location_xid "
    "inventory_quantity:inventory_quantity"))


def query(db, sql):
    cur = db.execute(sql)
    names = [c.name for c in cur.description]
    return [dict(zip(names, row)) for row in cur]


def write(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(header)
        out.writerows(rows)
    return len(rows)


def export(db, folder, approved_by):
    files = []
    for name, table, columns in FLAT:
        rows = [[r[c] for _, c in columns] for r in query(db, f"SELECT * FROM odoo_ready.{table} ORDER BY external_id")]
        files.append((f"{name}.csv", table, write(folder / f"{name}.csv", [h for h, _ in columns], rows)))

    for name, header_table, line_table, link, head_cols, line_cols in DOCUMENTS:
        lines = {}
        for line in query(db, f"SELECT * FROM odoo_ready.{line_table} ORDER BY external_id"):
            line["sales_tax"] = SALES_TAX
            lines.setdefault(line[link], []).append(line)
        headers = query(db, f"SELECT * FROM odoo_ready.{header_table} ORDER BY external_id")
        columns = [h for h, _ in head_cols + line_cols]
        for part, start in enumerate(range(0, len(headers), DOCS_PER_FILE), 1):
            rows = []
            for head in headers[start:start + DOCS_PER_FILE]:
                for i, line in enumerate(lines[head["external_id"]]):
                    # Odoo reads rows with an empty header as more lines of the same document.
                    rows.append([head[c] if i == 0 else "" for _, c in head_cols] + [line[c] for _, c in line_cols])
            file = f"{name}_part{part:02d}.csv"
            files.append((file, header_table, write(folder / file, columns, rows)))

    name, table, columns = STOCK
    stock = query(db, f"SELECT * FROM odoo_ready.{table} ORDER BY external_id")
    if approved_by:
        rows = [[r[c] for _, c in columns] for r in stock]
        files.append((f"{name}.csv", table, write(folder / f"{name}.csv", [h for h, _ in columns], rows)))
    else:
        pending = folder / "pending_approval"
        pending.mkdir()
        fields = "product_xid count_date inventory_quantity book_qty variance".split()
        write(pending / "opening_stock_review.csv", fields, [[r[c] for c in fields] for r in stock])
    return files


def read_back(folder, files):
    """Count records and amounts from the CSV files themselves, not from the database."""
    result = {}
    for file, entity, _ in files:
        with (folder / file).open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                stats = result.setdefault(entity, [0, 0, Decimal(0)])
                stats[0] += bool(row["id"])
                for prefix, qty in (("order_line", "product_uom_qty"), ("order_line", "product_qty"),
                                    ("invoice_line_ids", "quantity")):
                    if row.get(f"{prefix}/{qty}"):
                        stats[1] += 1
                        stats[2] += Decimal(row[f"{prefix}/{qty}"]) * Decimal(row[f"{prefix}/price_unit"])
                if row.get("inventory_quantity"):
                    stats[2] += Decimal(row["inventory_quantity"])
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


def reconcile(db, exported, approved_by):
    rows, ok = [], True
    for name, silver_sql, table, amount, errors, entity, index in CHECKS:
        s_count, s_amount = db.execute(silver_sql).fetchone()
        r_count, r_amount = db.execute(f"SELECT count(*), coalesce({amount},0) FROM odoo_ready.{table}").fetchone()
        rejected = db.execute("SELECT count(DISTINCT external_id) FROM errs WHERE entity=%s", (errors,)).fetchone()[0]
        match = s_count == r_count + rejected and (rejected > 0 or (s_amount or 0) == r_amount)
        if table == "opening_stock" and not approved_by:
            count, status = "-", "PENDING APPROVAL" if match else "MISMATCH"
        else:
            stats = exported.get(entity, [0, 0, Decimal(0)])
            count = stats[index]
            match = match and count == r_count
            if index == 1 or table == "opening_stock":
                match = match and stats[2] == r_amount
            status = "MATCH" if match else "MISMATCH"
        ok = ok and match
        rows.append(f"| {name} | {s_count} | {rejected} | {r_count} | {count} | {s_amount or 0} | {r_amount} | {status} |")
    return rows, ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--approve-inventory", metavar="NAME",
                        help="person who approved the stock count; without it no stock import file is made")
    approved_by = parser.parse_args().approve_inventory
    export_id = uuid4()
    temp = OUT.with_name("odoo_export.tmp")
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)

    with get_connection() as db:
        db.autocommit = True
        db.execute(AUDIT)
        if not db.execute("SELECT pg_try_advisory_lock(89054213)").fetchone()[0]:
            raise RuntimeError("Another pipeline stage is active")
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            db.execute((SQL / "transform.sql").read_text())
            db.execute((SQL / "validate.sql").read_text())
            files = export(db, temp, approved_by)
            report, ok = reconcile(db, read_back(temp, files), approved_by)
            if not ok:
                print("\n".join(report))
                raise RuntimeError("Reconciliation mismatch: nothing was published")
            db.execute("INSERT INTO audit.odoo_errors(export_id,entity,external_id,error) "
                       "SELECT %s,entity,external_id,error FROM errs", (export_id,))
            for file, entity, count in files:
                digest = hashlib.sha256((temp / file).read_bytes()).hexdigest()
                db.execute("INSERT INTO audit.odoo_exports(export_id,file_name,entity,rows,sha256,inventory_approved_by) "
                           "VALUES (%s,%s,%s,%s,%s,%s)", (export_id, file, entity, count, digest, approved_by))
            errors = db.execute("SELECT entity,error,count(*) FROM errs GROUP BY 1,2 ORDER BY 1,2").fetchall()

    shutil.rmtree(OUT, ignore_errors=True)
    temp.rename(OUT)
    REPORT.write_text("\n".join([
        "# Odoo Reconciliation Report (Silver vs odoo_ready vs CSV)", "",
        f"Export ID: `{export_id}`. Inventory approved by: {approved_by or 'not approved yet'}.", "",
        "| Entity | Silver | Rejected | odoo_ready | CSV | Silver amount | Ready amount | Status |",
        "|---|---|---|---|---|---|---|---|", *report, "",
        "## Validation errors", "",
        *([f"- {e} / {r}: {n}" for e, r, n in errors] or ["No rows were rejected."]), "",
    ]), encoding="utf-8")
    print("\n".join(report))
    print(f"Exported {len(files)} files to {OUT}")


if __name__ == "__main__":
    main()
