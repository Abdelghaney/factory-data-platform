"""Current-state dimensional model. Each branch names its contributing Silver rows."""
models = {}
def model(name, grain, owner, columns, *branches):
    fields=columns.split()
    queries=[]
    mappings=[]
    for sources,tail,expressions in branches:
        refs=[]
        for alias,table in sources.items():
            refs.append(f"'{table}',jsonb_build_object('key',{alias}.source_key,'silver_run',{alias}.silver_run,'bronze_batch',{alias}.bronze_batch,'fingerprint',{alias}.fingerprint)")
        select=[]
        for field,expr in zip(fields,expressions,strict=True):
            select.append(expr+' as '+field)
            mappings.append((field,expr,sources,tail))
        queries.append('select '+','.join(select)+',jsonb_build_object('+','.join(refs)+') as lineage '+tail)
    models[name]=(grain,owner,fields,' union all '.join(queries),mappings)

model('dim_date','closed calendar day','Operations','date_key year_no quarter_no month_no month_start iso_weekday',
      ({'d':'outbox'},'from silver.outbox d',['d.day','extract(year from d.day)::int','extract(quarter from d.day)::int','extract(month from d.day)::int',"date_trunc('month',d.day::timestamp)::date",'extract(isodow from d.day)::int']))
model('dim_customer','customer','Sales','customer_key city city_missing',
      ({'c':'res_partner'},'from silver.res_partner c where c.customer_rank>0',['c.id',"coalesce(c.city,'غير محدد')",'c.city_missing']))
model('dim_supplier','supplier within source','Procurement','supplier_key source_domain',
      ({'s':'res_partner'},'from silver.res_partner s where s.supplier_rank>0',["'erp:'||s.id","'erp'::text"]),
      ({'s':'supplier'},'from silver.supplier s',["'textile:'||s.id","'textile'::text"]))
model('dim_item','item within source','Inventory','item_key item_name unit item_group',
      ({'p':'product_product'},'from silver.product_product p',["'erp:'||p.id",'p.name',
       "case p.uom_id when 'uom.product_uom_unit' then 'piece' when 'uom.product_uom_kgm' then 'kg' end",
       "case when p.sale_ok then 'finished' when p.uom_id='uom.product_uom_kgm' then 'yarn' else 'other' end"]),
      ({'m':'material'},'from silver.material m',["'textile:'||m.id",'m.name','m.unit',"'textile'::text"]))
model('dim_location','stock location','Inventory','location_key location_name',
      ({'l':'stock_location'},'from silver.stock_location l',['l.id','l.name']))
model('fact_sales','confirmed sales order line','Sales','line_key date_key customer_key item_key order_id qty net_egp',
      ({'l':'sale_order_line','h':'sale_order'},'from silver.sale_order_line l join silver.sale_order h on h.id=l.order_id where h.is_operational',
       ['l.id','h.date_order::date','h.partner_id',"'erp:'||l.product_id",'h.id','l.product_uom_qty','l.net_amount']))
model('fact_purchases','confirmed purchase line or textile purchase','Procurement','line_key date_key supplier_key item_key order_id channel qty net_egp',
      ({'l':'purchase_order_line','h':'purchase_order'},'from silver.purchase_order_line l join silver.purchase_order h on h.id=l.order_id where h.is_operational',
       ["'erp:'||l.id",'h.date_order::date',"'erp:'||h.partner_id","'erp:'||l.product_id","'erp:'||h.id","'erp'::text",'l.product_qty','l.net_amount']),
      ({'p':'textile_purchase'},'from silver.textile_purchase p',["'textile:'||p.id",'p.day',"'textile:'||p.supplier","'textile:'||p.material","'textile:'||p.id","'textile'::text",'p.qty','p.net_amount']))
model('fact_production','production job','Production','job_key date_key item_key good rejects attempted',
      ({'p':'production'},'from silver.production p',['p.id','p.day',"'erp:'||p.product",'p.good','p.rejects','p.attempted']))
model('fact_consumption','job and component','Production','usage_key date_key item_key output_item_key job_id qty',
      ({'c':'consumption','p':'production'},'from silver.consumption c join silver.production p on p.id=c.job',
       ['c.source_key::text','p.day',"(case c.origin when 'NOOL' then 'erp:' when 'TEXTILE' then 'textile:' end)||c.component","'erp:'||p.product",'c.job','c.qty']))
model('fact_movements','signed stock movement','Inventory','move_key date_key item_key from_key to_key flow delta',
      ({'m':'stock_move'},"from silver.stock_move m where m.state='done'",
       ["'erp:'||m.id",'m.date::date',"'erp:'||m.product_id",'m.location_id','m.location_dest_id',
        """case when m.location_id='sim.production' then 'produced' when m.location_dest_id='sim.production' then 'consumed'
        when m.location_id='sim.vendor' then 'received' when m.location_dest_id='sim.customer' then 'delivered' end""",
        "case when m.location_dest_id='stock.stock_location_stock' then m.quantity when m.location_id='stock.stock_location_stock' then -m.quantity end"]),
      ({'t':'textile_move'},'from silver.textile_move t',["'textile:'||t.id",'t.day',"'textile:'||t.material",'null::text','null::text',"case when t.delta>0 then 'received' else 'consumed' end",'t.delta']))
model('fact_inventory','latest closing balance per stock record','Inventory','balance_key date_key item_key location_key closing_qty',
      ({'s':'stock_quant'},'from silver.stock_quant s',["'erp:'||s.id",'s.as_of',"'erp:'||s.product_id",'s.location_id','s.quantity']),
      ({'s':'textile_stock','d':'outbox'},'from silver.textile_stock s cross join (select * from silver.outbox order by day desc limit 1) d',
       ["'textile:'||s.material",'d.day',"'textile:'||s.material",'null::text','s.qty']))

links={'date_key':'dim_date','customer_key':'dim_customer','supplier_key':'dim_supplier',
       'item_key':'dim_item','output_item_key':'dim_item','from_key':'dim_location','to_key':'dim_location','location_key':'dim_location'}

# Period metrics are evaluated over the full published period. Ratios use sums.
metrics={
 'net_sales_egp':('Sales','EGP','sum(net_egp) from gold.fact_sales'),
 'sales_orders':('Sales','orders','count(distinct order_id) from gold.fact_sales'),
 'avg_order_egp':('Sales','EGP','round(sum(net_egp)/nullif(count(distinct order_id),0),2) from gold.fact_sales'),
 'sold_pieces':('Sales','piece','sum(qty) from gold.fact_sales'),
 'delivered_pieces':('Inventory','piece',"-sum(delta) from gold.fact_movements where flow='delivered'"),
 'net_purchases_egp':('Procurement','EGP','sum(net_egp) from gold.fact_purchases'),
 'textile_purchases_egp':('Procurement','EGP',"sum(net_egp) from gold.fact_purchases where channel='textile'"),
 'erp_purchases_egp':('Procurement','EGP',"sum(net_egp) from gold.fact_purchases where channel='erp'"),
 'production_jobs':('Production','jobs','count(*) from gold.fact_production'),
 'good_pieces':('Production','piece','sum(good) from gold.fact_production'),
 'rejected_pieces':('Production','piece','sum(rejects) from gold.fact_production'),
 'reject_pct':('Production','%','round(100.0*sum(rejects)/nullif(sum(attempted),0),4) from gold.fact_production'),
 'yarn_kg':('Production','kg',"sum(qty) from gold.fact_consumption join gold.dim_item using(item_key) where item_group='yarn' and unit='kg'"),
 'closing_finished_pieces':('Inventory','piece',"sum(closing_qty) from gold.fact_inventory join gold.dim_item using(item_key) where item_group='finished' and unit='piece'")}

