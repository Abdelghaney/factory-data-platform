"""Publish a consistent snapshot of all 14 sources with python -m migration.silver.run."""
from uuid import uuid4

from config.paths import MIGRATION_DIR
from migration.ingestion.bronze import BOOKS, TABLES
from migration.quality.rules import INTEGERS, MONEY, OPTIONAL
from migration.utils.db import get_connection

SQL = MIGRATION_DIR / "silver"

# Fixed identifiers only. The leading column is the key except for physical counts.
FIELDS = {
    "suppliers": "supplier_id supplier_name",
    "materials": "material_id material_name unit",
    "products": "product_id product_name color size standard_cost selling_price",
    "purchase_orders": "purchase_order_id order_date supplier_id source_order_id",
    "purchase_lines": "purchase_line_id purchase_order_id material_id quantity unit_cost_egp source_line_id",
    "sales_orders": "sales_order_id order_date customer_id status",
    "sales_lines": "sales_line_id sales_order_id product_id quantity unit_price_egp line_total_egp",
    "invoices": "invoice_id sales_order_id invoice_date subtotal_egp vat_amount_egp total_egp",
    "production_orders": "production_order_id production_date product_id produced_qty rejected_qty",
    "inventory_movements": "movement_id movement_date product_id movement_type quantity_change reference_id",
    "customer_updates": "customer_id city approved_on",
    "field_sales": "ticket legacy_order_id sale_date customer_id product_id qty price_egp",
    "stock_count": "count_date product_id physical_qty",
}


def column_type(name):
    if name in MONEY:
        return "numeric(18,2)"
    if name in INTEGERS:
        return "bigint"
    if name.endswith(("_date", "_on")):
        return "date"
    return "text"


def stage(db, table, expected):
    names = FIELDS[table].split()
    source = "EXCEL" if table in BOOKS else "NOOL"
    keys = names[:2] if table == "stock_count" else names[:1]
    definitions = []
    projections = []
    for name in names:
        dtype = column_type(name)
        optional = name in OPTIONAL.get(table, ())
        definitions.append(f"{name} {dtype}" + ("" if optional else " NOT NULL"))
        value = f"coalesce(d.changes->>'{name}', b.{name})"
        if optional:
            value = f"CASE WHEN upper(trim({value})) IN ('','NULL','N/A','-') THEN NULL ELSE {value} END"
        projections.append(f"({value})::{dtype} AS {name}")

    db.execute(f"""
        CREATE TABLE IF NOT EXISTS silver.{table} (
            source_system text NOT NULL, {', '.join(definitions)},
            bronze_record_id bigint NOT NULL REFERENCES bronze.{table}(_record_id),
            bronze_batch_id uuid NOT NULL REFERENCES audit.ingestion_logs,
            dq_run_id uuid NOT NULL REFERENCES audit.dq_runs,
            quality_status text NOT NULL, review_reasons jsonb NOT NULL,
            is_active boolean NOT NULL DEFAULT true,
            changed_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
            PRIMARY KEY (source_system, {', '.join(keys)})
        )""")
    join = f"""FROM bronze.{table}_current b JOIN dq_snapshot d
               ON d.dataset='{table}' AND d.record_id=b._record_id AND d.batch_id=b._batch_id"""
    if db.execute("SELECT count(*) " + join).fetchone()[0] != expected:
        raise ValueError(f"Incomplete quality decisions for {table}")
    allowed = "d.decision='READY'"
    if table == "stock_count":
        allowed += """ OR (d.decision='REVIEW' AND jsonb_array_length(d.reasons)=1
                         AND d.reasons->>0 LIKE 'STOCK_DIFF:%')"""
    db.execute(f"""
        CREATE TEMP TABLE stg_{table} ON COMMIT DROP AS
        SELECT '{source}'::text AS source_system, {', '.join(projections)},
               b._record_id AS bronze_record_id, b._batch_id AS bronze_batch_id,
               d.run_id AS dq_run_id, d.decision AS quality_status, d.reasons AS review_reasons
        {join} WHERE {allowed}""")
    db.execute(f"ALTER TABLE stg_{table} ADD PRIMARY KEY (source_system,{','.join(keys)})")


def merge(db, table, run):
    names = FIELDS[table].split()
    width = 2 if table == "stock_count" else 1
    keys = ["source_system", *names[:width]]
    values = names[width:] + ["bronze_record_id", "bronze_batch_id", "quality_status", "review_reasons"]
    columns = keys + values + ["dq_run_id"]
    match = " AND ".join(f"s.{k}=t.{k}" for k in keys)
    db.execute(f"""
        INSERT INTO silver.{table} AS t ({','.join(columns)})
        SELECT {','.join(columns)} FROM stg_{table}
        ON CONFLICT ({','.join(keys)}) DO UPDATE SET
            {', '.join(f'{v}=excluded.{v}' for v in values)},
            dq_run_id=excluded.dq_run_id, is_active=true, changed_at=transaction_timestamp()
        WHERE NOT t.is_active OR ROW({','.join('t.'+v for v in values)})
              IS DISTINCT FROM ROW({','.join('excluded.'+v for v in values)})""")
    db.execute(f"""
        UPDATE silver.{table} t SET is_active=false, dq_run_id=%s, changed_at=transaction_timestamp()
        WHERE t.is_active AND NOT EXISTS (SELECT FROM stg_{table} s WHERE {match})""", (run,))


def publish(db):
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    run = db.execute("SELECT run_id FROM audit.dq_current LIMIT 1").fetchone()
    if not run:
        raise RuntimeError("Run quality for the latest Bronze load first")
    run = run[0]
    db.execute("CREATE TEMP TABLE dq_snapshot ON COMMIT DROP AS SELECT * FROM audit.dq_current")
    db.execute("CREATE UNIQUE INDEX ON dq_snapshot(dataset,record_id)")
    db.execute("ANALYZE dq_snapshot")
    expected = dict(db.execute("""
        SELECT dataset_name, source_row_count FROM audit.ingestion_logs l
        JOIN audit.dq_runs q ON l.run_id=q.bronze_run WHERE q.id=%s AND l.status='SUCCESS'
    """, (run,)))
    if set(expected) != set(TABLES) | set(BOOKS) or set(expected) != set(FIELDS) | {"customers"}:
        raise RuntimeError("Incomplete dataset list")
    db.execute((SQL / "customers.sql").read_text())
    for table in FIELDS:
        stage(db, table, expected[table])
    db.execute((SQL / "relationships.sql").read_text())
    for table in FIELDS:
        merge(db, table, run)
    db.execute((SQL / "reconciliation.sql").read_text())
    publication = uuid4()
    for table, count in expected.items():
        active, changed = db.execute(f"""
            SELECT count(*) FILTER (WHERE is_active),
                   count(*) FILTER (WHERE changed_at=transaction_timestamp())
            FROM silver.{table}""").fetchone()
        staged = "customer_delta" if table == "customers" else "stg_" + table
        if active != db.execute(f"SELECT count(*) FROM {staged}").fetchone()[0] or active > count:
            raise RuntimeError(f"Count mismatch for {table}")
        db.execute("""INSERT INTO audit.silver_publications
            (publication_id,dq_run_id,dataset,source_rows,active_rows,excluded_rows,changed_rows)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (publication, run, table, count, active, count-active, changed))
        print(f"{table}: {active}/{count} active, {changed} changed")
    return publication


def main():
    with get_connection() as db:
        db.autocommit = True
        if not db.execute("SELECT pg_try_advisory_lock(89054213)").fetchone()[0]:
            raise RuntimeError("Another pipeline stage is active")
        with db.transaction():
            publication = publish(db)
    print("Published", publication)


if __name__ == "__main__":
    main()
