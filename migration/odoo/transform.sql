-- Rebuild odoo_ready from the active Silver rows (Odoo 19 field names).
CREATE OR REPLACE FUNCTION odoo_ready.xid(prefix text, source text, key text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT 'nool.' || prefix || '_' || lower(source) || '_' || regexp_replace(trim(key), '[^A-Za-z0-9_-]', '_', 'g')
$$;

DROP TABLE IF EXISTS odoo_ready.partner_categories, odoo_ready.partners, odoo_ready.products,
    odoo_ready.sales_orders, odoo_ready.sales_order_lines,
    odoo_ready.purchase_orders, odoo_ready.purchase_order_lines,
    odoo_ready.invoices, odoo_ready.invoice_lines, odoo_ready.opening_stock CASCADE;

CREATE TABLE odoo_ready.partner_categories AS
SELECT DISTINCT odoo_ready.xid('partner_category', 'NOOL', customer_type) AS external_id, customer_type AS name
FROM silver.customers WHERE is_active;

-- Customers and suppliers are both res.partner.
CREATE TABLE odoo_ready.partners AS
SELECT odoo_ready.xid('customer', source_system, customer_id) AS external_id,
       customer_name AS name, customer_id AS ref, city, 'base.eg'::text AS country_xid,
       odoo_ready.xid('partner_category', 'NOOL', customer_type) AS category_xid,
       1 AS customer_rank, 0 AS supplier_rank
FROM silver.customers WHERE is_active
UNION ALL
SELECT odoo_ready.xid('supplier', source_system, supplier_id), supplier_name, supplier_id,
       NULL, 'base.eg', NULL, 0, 1
FROM silver.suppliers WHERE is_active;

-- Finished goods and raw materials are both product.product.
CREATE TABLE odoo_ready.products AS
SELECT odoo_ready.xid('product', source_system, product_id) AS external_id,
       product_name || ' - ' || color || ' / ' || size AS name, product_id AS default_code,
       'consu'::text AS type, true AS is_storable, true AS sale_ok, false AS purchase_ok,
       selling_price AS list_price, standard_cost AS standard_price,
       'uom.product_uom_unit'::text AS uom_xid
FROM silver.products WHERE is_active
UNION ALL
SELECT odoo_ready.xid('material', source_system, material_id), material_name, material_id,
       'consu', true, false, true, 0, 0,
       CASE unit WHEN 'kg' THEN 'uom.product_uom_kgm' WHEN 'meter' THEN 'uom.product_uom_meter'
                 WHEN 'piece' THEN 'uom.product_uom_unit' END
FROM silver.materials WHERE is_active;

-- NOOL orders plus the field sales that are not already in NOOL (overlaps removed in Quality).
CREATE TABLE odoo_ready.sales_orders AS
SELECT odoo_ready.xid('so', source_system, sales_order_id) AS external_id, source_system,
       odoo_ready.xid('customer', 'NOOL', customer_id) AS partner_xid,
       order_date, sales_order_id AS client_order_ref
FROM silver.sales_orders WHERE is_active
UNION ALL
SELECT odoo_ready.xid('so', source_system, ticket), source_system,
       odoo_ready.xid('customer', 'NOOL', customer_id), sale_date, ticket
FROM silver.field_sales WHERE is_active;

CREATE TABLE odoo_ready.sales_order_lines AS
SELECT odoo_ready.xid('sol', source_system, sales_line_id) AS external_id,
       odoo_ready.xid('so', source_system, sales_order_id) AS order_xid,
       odoo_ready.xid('product', source_system, product_id) AS product_xid,
       quantity, unit_price_egp AS price_unit, line_total_egp AS line_total
FROM silver.sales_lines WHERE is_active
UNION ALL
SELECT odoo_ready.xid('sol', source_system, ticket), odoo_ready.xid('so', source_system, ticket),
       odoo_ready.xid('product', 'NOOL', product_id), qty, price_egp, qty * price_egp
FROM silver.field_sales WHERE is_active;

CREATE TABLE odoo_ready.purchase_orders AS
SELECT odoo_ready.xid('po', source_system, purchase_order_id) AS external_id,
       odoo_ready.xid('supplier', source_system, supplier_id) AS partner_xid,
       order_date, coalesce(source_order_id, purchase_order_id) AS partner_ref
FROM silver.purchase_orders WHERE is_active;

CREATE TABLE odoo_ready.purchase_order_lines AS
SELECT odoo_ready.xid('pol', l.source_system, l.purchase_line_id) AS external_id,
       odoo_ready.xid('po', l.source_system, l.purchase_order_id) AS order_xid,
       odoo_ready.xid('material', l.source_system, l.material_id) AS product_xid,
       l.quantity, l.unit_cost_egp AS price_unit, l.quantity * l.unit_cost_egp AS line_total,
       o.order_date::timestamp + interval '12 hours' AS date_planned
FROM silver.purchase_lines l
LEFT JOIN silver.purchase_orders o USING (source_system, purchase_order_id)
WHERE l.is_active;

CREATE TABLE odoo_ready.invoices AS
SELECT odoo_ready.xid('inv', i.source_system, i.invoice_id) AS external_id, 'out_invoice'::text AS move_type,
       odoo_ready.xid('customer', 'NOOL', o.customer_id) AS partner_xid,
       odoo_ready.xid('so', i.source_system, i.sales_order_id) AS order_xid,
       i.invoice_date, i.invoice_id AS ref, i.sales_order_id AS invoice_origin,
       i.subtotal_egp, i.vat_amount_egp, i.total_egp
FROM silver.invoices i
LEFT JOIN silver.sales_orders o USING (source_system, sales_order_id)
WHERE i.is_active;

-- Silver has no invoice lines: they are derived from the lines of the invoiced sales order.
CREATE TABLE odoo_ready.invoice_lines AS
SELECT replace(l.external_id, 'nool.sol_', 'nool.invl_') AS external_id, i.external_id AS invoice_xid,
       l.product_xid, l.quantity, l.price_unit, l.line_total
FROM odoo_ready.invoices i JOIN odoo_ready.sales_order_lines l USING (order_xid);

CREATE TABLE odoo_ready.opening_stock AS
SELECT odoo_ready.xid('quant', c.source_system, c.product_id) AS external_id,
       odoo_ready.xid('product', 'NOOL', c.product_id) AS product_xid,
       'stock.stock_location_stock'::text AS location_xid, c.physical_qty AS inventory_quantity,
       c.count_date, v.book_qty, v.variance
FROM silver.stock_count c
JOIN reconciliation.stock_variance v USING (count_date, product_id)
WHERE c.is_active AND c.count_date = (SELECT max(count_date) FROM silver.stock_count WHERE is_active);
