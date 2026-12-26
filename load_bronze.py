import hashlib
import io
import os
import re
import sys
from pathlib import Path

import pandas as pd
import psycopg
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

COL_TYPE = "VARCHAR(255)"   
ROOT = Path(os.getenv("DATA_DIR", "/data"))
DSN = os.getenv("DSN", "host=db dbname=dwh user=admin password=admin123")


def clean(name):
    return re.sub(r"\W+", "_", name.strip().lower())


def file_hash(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def read_batches(path):
    if path.suffix == ".parquet":
        yield from pq.ParquetFile(path).iter_batches(batch_size=100_000)
    else:  # ملف الإكسيل القديم
        df = pd.read_excel(path, sheet_name="Sales_OLD", dtype=str)
        schema = pa.schema([(str(c), pa.string()) for c in df.columns])
        yield from pa.Table.from_pandas(df, preserve_index=False).cast(schema).to_batches(100_000)


def load(conn, path, table, is_master):
    name = path.relative_to(ROOT).as_posix()
    digest = file_hash(path)
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT file_hash FROM bronze.load_log WHERE file_name = %s", (name,))
        old = cur.fetchone()
        if old and old[0] == digest:
            print("skip   ", name)
            return

        batches = read_batches(path)
        first = next(batches)
        cols = [clean(c) for c in first.schema.names]
        col_list = ", ".join(f'"{c}"' for c in cols)
        col_defs = ", ".join(f'"{c}" {COL_TYPE}' for c in cols)

        cur.execute(f"""CREATE TABLE IF NOT EXISTS bronze.{table} ({col_defs},
            _row_hash CHAR(32), _source_file TEXT,
            _loaded_at TIMESTAMPTZ DEFAULT now())""")
        if is_master:
            cur.execute(f"CREATE INDEX IF NOT EXISTS {table}_hash ON bronze.{table} (_row_hash)")
        cur.execute(f"CREATE TEMP TABLE stg ({col_defs}) ON COMMIT DROP")

        with cur.copy(f"COPY stg ({col_list}) FROM STDIN WITH (FORMAT csv)") as copy:
            batch = first
            while batch is not None:
                buf = io.BytesIO()
                pacsv.write_csv(batch, buf, pacsv.WriteOptions(include_header=False))
                copy.write(buf.getvalue())
                batch = next(batches, None)

        row_hash = f"md5(ROW({col_list})::text)"
        where = ""
        if is_master:
            # master: نضيف الصفوف الجديدة أو المتغيرة بس
            where = f"WHERE NOT EXISTS (SELECT 1 FROM bronze.{table} t WHERE t._row_hash = s.h)"
        elif old:
            # ملف حركة اتعدل: نشيل نسخته القديمة ونحمله من تاني
            cur.execute(f"DELETE FROM bronze.{table} WHERE _source_file = %s", (name,))

        cur.execute(f"""INSERT INTO bronze.{table} ({col_list}, _row_hash, _source_file)
            SELECT {col_list}, h, %s
            FROM (SELECT *, {row_hash} AS h FROM stg) s {where}""", (name,))
        rows = cur.rowcount
        cur.execute("""INSERT INTO bronze.load_log (file_name, file_hash, table_name, rows_inserted)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (file_name) DO UPDATE SET file_hash = EXCLUDED.file_hash,
                rows_inserted = EXCLUDED.rows_inserted, loaded_at = now()""",
                    (name, digest, table, rows))
    print(f"loaded  {name} -> {table}: {rows} rows")


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    jobs = []
    for p in sorted(ROOT.glob("master/parquet/*.parquet")):
        jobs.append((p, clean(re.sub(r"_part\d+$", "", p.stem)), True))
    legacy = ROOT / "legacy_factory_files.xlsx"
    if legacy.exists():
        jobs.append((legacy, "sales_old", True))
    parts = sorted(ROOT.glob("part_*/parquet/*.parquet"))
    for p in parts:
        if p.parent.parent.name.startswith(only):
            jobs.append((p, clean(re.sub(r"_part\d+$", "", p.stem)), False))
    if not parts:
        sys.exit("No parquet files found. Check the folder.")

    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS bronze")
        conn.execute("""CREATE TABLE IF NOT EXISTS bronze.load_log (
            file_name TEXT PRIMARY KEY, file_hash TEXT, table_name TEXT,
            rows_inserted BIGINT, loaded_at TIMESTAMPTZ DEFAULT now())""")
        for job in jobs:
            load(conn, *job)
    print("DONE")


main()
