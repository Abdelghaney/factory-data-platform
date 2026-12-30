"""Run with .venv/bin/python -m migration.ingestion.bronze"""
from pathlib import Path
import hashlib, io, json, uuid, os, logging, time
from collections import Counter
import psycopg
from openpyxl import load_workbook
from migration.utils.db import get_connection

ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger('bronze')
TABLES = """customers products suppliers materials purchase_orders purchase_lines
production_orders sales_orders sales_lines invoices inventory_movements""".split()
BOOKS = {
    'field_sales': ('FieldSales', 'ticket legacy_order_id sale_date customer_id product_id qty price_egp', 1),
    'stock_count': ('StockCount', 'count_date product_id physical_qty', 2),
    'customer_updates': ('CustomerUpdates', 'customer_id city approved_on', 1)
}

def setup_logging():
    folder = ROOT/'logs'
    folder.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)-7s %(message)s',
        handlers=[logging.StreamHandler(),
                  logging.FileHandler(folder/'bronze.log', encoding='utf-8')])

def encode(values):
    return json.dumps(values, ensure_ascii=False, separators=(',',':'))

def sheet(name):
    title, fields, keys = BOOKS[name]
    data = (ROOT/'data/nool/Excel'/f'{title}.xlsx').read_bytes()
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    try:
        if book.sheetnames != [title]:
            raise ValueError('Unexpected workbook layout')
        rows = book[title].iter_rows(values_only=True)
        cols = fields.split()
        if list(next(rows)) != cols:
            raise ValueError('Unexpected header')
        values = [(i,tuple(None if v is None else str(v) for v in row))
                  for i,row in enumerate(rows,2) if any(v is not None for v in row)]
        return cols, values, keys, hashlib.sha256(data).hexdigest()
    finally:
        book.close()

def source_table(src,name):
    cur = src.execute(f'select * from public.{name} order by 1')
    cols = [c.name for c in cur.description]
    if not all(c.isidentifier() and not c.startswith('_') for c in cols):
        raise ValueError('Unexpected column name')
    return cols, enumerate(cur,1), 1, None

def prepare(db,t,cols):
    q = db.execute
    fields = ','.join(f'"{c}" text' for c in cols)
    q(f"""create table if not exists bronze.{t}(
        _record_id bigint generated always as identity primary key,{fields},
        _batch_id uuid not null references audit.ingestion_logs,
        _source_file text not null,_source_sheet text not null,_source_row int not null,
        _ingested_at timestamptz not null default clock_timestamp(),
        unique(_batch_id,_source_sheet,_source_row))""")
    old = [c.name for c in q(f'select * from bronze.{t} limit 0').description if not c.name.startswith('_')]
    if set(cols)!=set(old):
        raise ValueError('Source columns changed')
    if not q("select 1 from information_schema.columns where table_schema='bronze' and table_name=%s and column_name='_source_key'",(t,)).fetchone():
        q(f"""alter table bronze.{t} add _source_key text not null,add _row_hash text not null,
            add _op text not null check(_op in ('I','U','D'))""")
        q(f'create index on bronze.{t}(_source_key,_record_id desc)')
        q(f"""create view bronze.{t}_current as select * from
            (select distinct on (_source_key) * from bronze.{t}
             order by _source_key,_record_id desc) latest where _op<>'D'""")

def load(db,src,t,batch,path):
    excel = t in BOOKS
    started = time.perf_counter()
    log.info('%s: reading %s', t, path)
    cols,rows,width,filehash = sheet(t) if excel else source_table(src,t)
    prepare(db,t,cols)
    prior = dict(db.execute(f'select _source_key,_row_hash from bronze.{t}_current'))
    seen,counts = Counter(),Counter()
    digest = hashlib.sha256(encode(cols).encode())
    fields = ','.join(f'"{c}"' for c in cols)
    title = BOOKS[t][0] if excel else t
    n = 0
    with db.cursor() as cur,cur.copy(f"""copy bronze.{t}
      ({fields},_batch_id,_source_file,_source_sheet,_source_row,_source_key,_row_hash,_op)
      from stdin""") as cp:
        for number,row in rows:
            n += 1
            values = tuple(None if v is None else str(v) for v in row)
            key = values[:width]
            seen[key] += 1
            if not excel and (None in key or seen[key]>1):
                raise ValueError('Invalid primary key')
            uid = encode([*key,seen[key]])
            h = hashlib.sha256(encode(values).encode()).hexdigest()
            digest.update(bytes.fromhex(h))
            before = prior.pop(uid,None)
            if before == h:
                counts['same'] += 1
                continue
            op = 'I' if before is None else 'U'
            counts[op] += 1
            cp.write_row((*values,batch,path,title,number,uid,h,op))
        if not n and prior:
            raise ValueError('Empty snapshot would remove all rows')
        for i,(uid,h) in enumerate(prior.items(),1):
            key = json.loads(uid)[:-1]
            cp.write_row((*key,*([None]*(len(cols)-width)),batch,path,title,-i,uid,h,'D'))
            counts['D'] += 1
    written = counts['I']+counts['U']+counts['D']
    db.execute("""update audit.ingestion_logs set status='SUCCESS',file_hash=%s,
        source_row_count=%s,loaded_row_count=%s,inserted_count=%s,updated_count=%s,
        deleted_count=%s,unchanged_count=%s,finished_at=clock_timestamp() where batch_id=%s""",
        (filehash or digest.hexdigest(),n,written,counts['I'],counts['U'],counts['D'],counts['same'],batch))
    log.info('%s: rows=%d inserted=%d updated=%d deleted=%d unchanged=%d (%.1fs)',
        t, n, counts['I'], counts['U'], counts['D'], counts['same'], time.perf_counter()-started)
    if counts['D']:
        log.warning('%s: %d rows disappeared from the source', t, counts['D'])

def main():
    run = uuid.uuid4()
    with get_connection() as db:
        db.autocommit = True
        q = db.execute
        if not q('select pg_try_advisory_lock(89054213)').fetchone()[0]:
            raise RuntimeError('Another Bronze run is active')
        log.info('Run %s started', run)
        with db.transaction():
            for f in sorted((ROOT/'migration/sql').glob('0[123]_*.sql')):
                q(f.read_text())
            stale = q("select count(*) from audit.runs where status='RUNNING'").fetchone()[0]
            if stale:
                log.warning('%d earlier interrupted run(s) will be marked FAILED', stale)
            q("""update audit.ingestion_logs set status='FAILED',finished_at=now(),error_message='Interrupted'
                 where status='RUNNING' and run_id in (select run_id from audit.runs where status='RUNNING')""")
            q("update audit.runs set status='FAILED',finished_at=now(),error_message='Interrupted' where status='RUNNING'")
            q("insert into audit.runs(run_id,status) values(%s,'RUNNING')",(run,))
            jobs = {}
            for t in [*TABLES,*BOOKS]:
                path = 'data/nool/Excel/'+BOOKS[t][0]+'.xlsx' if t in BOOKS else 'legacy_db.public.'+t
                batch = uuid.uuid4()
                jobs[t] = batch,path
                q("""insert into audit.ingestion_logs(batch_id,run_id,dataset_name,source_file,status)
                    values(%s,%s,%s,%s,'RUNNING')""",(batch,run,t,path))
        t = 'connection'
        try:
            with psycopg.connect(host=os.environ['MIGRATION_DB_HOST'],port=os.environ['MIGRATION_DB_PORT'],
                    dbname='legacy_db',user=os.environ['MIGRATION_DB_USER'],
                    password=os.environ['MIGRATION_DB_PASSWORD'],connect_timeout=10) as src,db.transaction():
                src.execute('set transaction isolation level repeatable read read only')
                for t,(batch,path) in jobs.items():
                    load(db,src,t,batch,path)
                q("update audit.runs set status='SUCCESS',finished_at=clock_timestamp() where run_id=%s",(run,))
        except Exception as e:
            error = f'{t}: {type(e).__name__} '+(str(e) if isinstance(e,ValueError) else (getattr(e,'sqlstate',None) or ''))
            log.error('Run %s failed at %s, data rolled back', run, t)
            with db.transaction():
                q("update audit.runs set status='FAILED',finished_at=clock_timestamp(),error_message=%s where run_id=%s",(error,run))
                q("update audit.ingestion_logs set status='FAILED',finished_at=clock_timestamp(),error_message=%s where run_id=%s",('Run rolled back: '+error,run))
            raise
        status,datasets,source_rows,written,unchanged = q(
            "select status,datasets,source_rows,written,unchanged from audit.summary where run_id=%s",(run,)).fetchone()
        log.info('Run %s %s: datasets=%s source_rows=%s written=%s unchanged=%s',
            run, status, datasets, source_rows, written, unchanged)

if __name__ == '__main__':
    setup_logging()
    try:
        main()
    except Exception:
        log.exception('Bronze ingestion stopped')
        raise SystemExit(1)
