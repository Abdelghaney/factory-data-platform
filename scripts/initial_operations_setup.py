"""Archived provisioning for a fresh installation only. Never imported at runtime."""
from config.settings import bootstrap_settings
from scripts.bootstrap import connect
from scripts.generate_operations import START, DAY, put
from migration.utils.db import get_connection
OPS = 'factory_operations_sim'

ERP = """
CREATE SCHEMA sim_control;
CREATE TABLE sim_control.days(day date PRIMARY KEY, scenario text NOT NULL, closed_at timestamptz DEFAULT now());
CREATE TABLE sim_control.opening AS SELECT * FROM odoo_sim.stock_quant;
ALTER TABLE odoo_sim.stock_quant ADD CONSTRAINT sim_unique_stock UNIQUE(product_id,location_id);
ALTER TABLE odoo_sim.stock_quant ADD CONSTRAINT sim_nonnegative CHECK(quantity>=0);
ALTER TABLE odoo_sim.stock_move ADD CONSTRAINT sim_valid_move CHECK(quantity>0 AND location_id<>location_dest_id);
CREATE TABLE sim_control.balance(day date, product_id text, quantity numeric CHECK(quantity>=0), PRIMARY KEY(day,product_id));
"""
FACTORY = """
CREATE SCHEMA factory;
SET LOCAL search_path=factory;
CREATE TABLE material(id text PRIMARY KEY,name text NOT NULL,unit text NOT NULL);
CREATE TABLE supplier(id text PRIMARY KEY,name text NOT NULL);
CREATE TABLE offer(material text REFERENCES material,supplier text REFERENCES supplier,cost numeric CHECK(cost>0),PRIMARY KEY(material,supplier));
CREATE TABLE bom(product text,origin text CHECK(origin in ('NOOL','TEXTILE')),component text,per_unit numeric CHECK(per_unit>0),basis text CHECK(basis in ('attempt','good')),PRIMARY KEY(product,component));
CREATE TABLE production(id text PRIMARY KEY,day date NOT NULL,product text NOT NULL,good int CHECK(good>0),rejects int CHECK(rejects>=0));
CREATE TABLE consumption(job text REFERENCES production,component text,origin text,qty numeric CHECK(qty>0),PRIMARY KEY(job,component));
CREATE TABLE textile_purchase(id text PRIMARY KEY,day date,supplier text REFERENCES supplier,material text REFERENCES material,qty numeric CHECK(qty>0),unit_price numeric CHECK(unit_price>0),FOREIGN KEY(material,supplier) REFERENCES offer);
CREATE TABLE textile_move(id text PRIMARY KEY,day date,material text REFERENCES material,delta numeric CHECK(delta<>0),purchase text UNIQUE REFERENCES textile_purchase,job text REFERENCES production,CHECK((delta>0 AND purchase IS NOT NULL AND job IS NULL) OR (delta<0 AND job IS NOT NULL AND purchase IS NULL)),UNIQUE(job,material));
CREATE TABLE textile_stock(material text PRIMARY KEY REFERENCES material,qty numeric CHECK(qty>=0));
CREATE TABLE outbox(day date PRIMARY KEY,scenario text NOT NULL,payload jsonb NOT NULL,created_at timestamptz DEFAULT now());
"""
def setup(o, f):
    if not o.execute("select to_regclass('sim_control.days')").fetchone()[0]:
        with o.transaction():
            if o.execute("select count(*),sum(quantity),max(as_of) from stock_quant").fetchone() != (80,27370,START-DAY):
                raise ValueError("Unexpected opening snapshot")
            if o.execute("select 1 from stock_move limit 1").fetchone():
                raise ValueError("Existing operations")
            o.execute(ERP)
    if f.execute("select to_regclass('factory.outbox')").fetchone()[0]:
        return
    with f.transaction(),get_connection() as src:
        f.execute(FACTORY)
        src.execute('set transaction isolation level repeatable read read only')
        offers=src.execute("""select l.material_id,h.supplier_id,round(avg(l.unit_cost_egp),2)
        from silver.purchase_orders h join silver.purchase_lines l using(source_system,purchase_order_id)
        where h.is_active and l.is_active and h.source_order_id is not null group by 1,2 order by 1,2""").fetchall()
        materials=src.execute("select material_id,material_name,unit from silver.materials where is_active and material_id like 'MAT%' order by 1").fetchall()
        suppliers=src.execute("select supplier_id,supplier_name from silver.suppliers where is_active and supplier_id in (select supplier_id from silver.purchase_orders where source_order_id is not null and is_active) order by 1").fetchall()
        if (len(materials),len(suppliers))!=(48,97):
            raise ValueError('Unexpected textile master scope')
        put(f,'material',materials)
        put(f,'supplier',suppliers)
        put(f,'offer',offers)
        put(f,'textile_stock',[(m,0) for m,_,_ in materials])
        # Types are identified by the English description in the 2025 catalog.
        def pick(token,i):
            pool=[m for m,n,u in materials if token in n.lower()]
            return pool[i%len(pool)]
        recipes=[]
        meters={'تيشيرت':'1.1','قميص':'1.5','بنطلون':'1.4','بيجامة':'2.2','سويت شيرت':'1.7'}
        for i,(sku,name) in enumerate(o.execute("select p.id,p.name from product_product p join sim_control.opening b on b.product_id=p.id order by 1")):
            kind=name.split(' (')[0]
            recipes.extend([(sku,'NOOL',f'nool.material_M{i%12+1:02d}','0.025','attempt'),
                            (sku,'TEXTILE',pick('fabric',i),meters[kind],'attempt'),
                            (sku,'TEXTILE',pick('bag',i),1,'good')])
            if kind=='بنطلون':
                recipes.append((sku,'TEXTILE',pick('zipper',i),1,'attempt'))
            if kind=='قميص':
                recipes.append((sku,'TEXTILE',pick('button',i),7,'attempt'))
        put(f,'bom',recipes)


def provision_once():
    with connect(bootstrap_settings(),'postgres') as admin:
        if not admin.execute("select 1 from pg_database where datname=%s",(OPS,)).fetchone():
            admin.execute("create database factory_operations_sim owner migration_user")
            admin.execute("revoke all on database factory_operations_sim from public")
    with get_connection('odoo_sim') as o,get_connection(OPS) as f:
        o.execute('set local search_path=odoo_sim')
        f.execute('set local search_path=factory')
        setup(o,f)
