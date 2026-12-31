from config.paths import CATALOG_DIR


def load_catalog(db):
    folder = CATALOG_DIR
    q=db.execute
    with db.transaction():
        q('lock table seed_history in exclusive mode')
        if q("select 1 from seed_history where dataset='textile_catalog_v1'").fetchone():
            return
        if not folder.exists():
            print('No additional catalog available')
            return
        for table,cols in [('products',['standard_cost','selling_price']),('sales_lines',['unit_price_egp','line_total_egp']),('invoices',['subtotal_egp']),('purchase_lines',['unit_cost_egp'])]:
            for col in cols:
                q(f'alter table {table} alter column {col} type numeric(18,2)')
        q('alter table purchase_orders add column source_order_id text unique')
        q('alter table purchase_lines add column source_line_id text unique')
        q('create temp table old_orders(code text primary key,d text,supplier text) on commit drop')
        q('create temp table old_lines(code text primary key,parent text references old_orders,material text,n int,price numeric(18,2)) on commit drop')
        for t in ['customers','suppliers','materials','products','purchase_orders','purchase_lines']:
            target={'purchase_orders':'old_orders','purchase_lines':'old_lines'}.get(t,t)
            with (folder/(t+'.csv')).open('rb') as f,db.cursor() as cur:
                with cur.copy(f'copy {target} from stdin with (format csv)') as cp:
                    while block:=f.read(65536):cp.write(block)
            print('Loaded',t)
        q('insert into purchase_orders(order_date,supplier_id,source_order_id) select d,supplier,code from old_orders order by d,code')
        q('''insert into purchase_lines(purchase_order_id,material_id,quantity,unit_cost_egp,source_line_id)
             select purchase_order_id,material,n,price,code from old_lines join purchase_orders on source_order_id=parent''')
        q("insert into seed_history(dataset) values ('textile_catalog_v1')")

