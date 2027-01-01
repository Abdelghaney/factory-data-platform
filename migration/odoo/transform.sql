-- Rebuild odoo_ready from the active Silver rows (Odoo 19 field names).
-- Keep source keys intact. Validation blocks malformed or duplicate IDs.
CREATE OR REPLACE FUNCTION odoo_ready.xid(prefix text, source text, key text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE WHEN source = 'NOOL' THEN 'nool.' || prefix
                WHEN source = 'EXCEL' AND prefix = 'so' THEN 'nool_excel.sale'
                WHEN source = 'EXCEL' AND prefix = 'so_line' THEN 'nool_excel.sale_line'
           END || '_' || key
$$;

DROP TABLE IF EXISTS odoo_ready.partner_categories, odoo_ready.partners, odoo_ready.products,
    odoo_ready.sales_orders, odoo_ready.sales_order_lines,
    odoo_ready.purchase_orders, odoo_ready.purchase_order_lines,
    odoo_ready.invoices, odoo_ready.invoice_lines, odoo_ready.opening_stock, odoo_ready.product_categories, odoo_ready.pending_approval;

CREATE TABLE odoo_ready.product_categories AS
SELECT * FROM (VALUES ('nool.categ_raw_material', 'Raw material'),
                    ('nool.categ_finished_goods', 'Finished goods')) AS c(external_id, name);

CREATE TEMP TABLE states ON COMMIT DROP AS
SELECT city, 'base.state_eg_' || code AS xid FROM (VALUES
    ('Cairo','c'), ('Port Said','pts'), ('Giza','gz'), ('Assiut','ast'),
    ('Alexandria','alx'), ('Hurghada','ba'), ('Mansoura','dk'), ('Tanta','gh'),
    ('Ismailia','is'), ('Beni Suef','bns'), ('Gharbia','gh')) AS s(city, code);

CREATE TABLE odoo_ready.partner_categories AS
SELECT DISTINCT odoo_ready.xid('partner_tag', 'NOOL', replace(lower(customer_type), '-', '')) AS external_id, customer_type AS name
FROM silver.customers WHERE is_active AND customer_type IN ('Retail','Wholesale','Corporate','E-commerce');

-- Customers and suppliers are both res.partner.
CREATE TABLE odoo_ready.partners AS
SELECT odoo_ready.xid('customer', source_system, customer_id) AS external_id,
       trim(customer_name) AS name, customer_id AS ref, city, 'base.eg'::text AS country_xid,
       odoo_ready.xid('partner_tag', 'NOOL', replace(lower(customer_type), '-', '')) AS category_xid,
       1 AS customer_rank, 0 AS supplier_rank, 'company'::text AS company_type, states.xid AS state_xid
FROM silver.customers LEFT JOIN states USING (city) WHERE is_active
UNION ALL
SELECT odoo_ready.xid('supplier', source_system, supplier_id), trim(supplier_name), supplier_id,
       NULL, 'base.eg', NULL, 0, 1, 'company', NULL
FROM silver.suppliers WHERE is_active;

-- Finished goods and raw materials are both product.product.
CREATE TABLE odoo_ready.products AS
SELECT odoo_ready.xid('product', source_system, product_id) AS external_id,
       trim(product_name) || ' (' || color || ', ' || size || ')' AS name, product_id AS default_code,
       'consu'::text AS type, true AS is_storable, true AS sale_ok, false AS purchase_ok,
       selling_price AS list_price, standard_cost AS standard_price,
       'uom.product_uom_unit'::text AS uom_xid, 'nool.categ_finished_goods'::text AS category_xid
FROM silver.products WHERE is_active
UNION ALL
SELECT odoo_ready.xid('material', source_system, material_id), trim(material_name), material_id,
       'consu', true, false, true, 0, 0,
       CASE unit WHEN 'kg' THEN 'uom.product_uom_kgm' WHEN 'meter' THEN 'uom.product_uom_meter'
                 WHEN 'piece' THEN 'uom.product_uom_unit' END, 'nool.categ_raw_material'
FROM silver.materials WHERE is_active;

-- NOOL orders plus the field sales that are not already in NOOL (overlaps removed in Quality).
CREATE TABLE odoo_ready.sales_orders AS
SELECT odoo_ready.xid('so', source_system, sales_order_id) AS external_id, source_system,
       odoo_ready.xid('customer', 'NOOL', customer_id) AS partner_xid,
       order_date + time '12:00' AS order_date, NULL::text AS client_order_ref,
       'SO-NOOL-' || lpad(sales_order_id, greatest(6,length(sales_order_id)), '0') AS name
FROM silver.sales_orders WHERE is_active
UNION ALL
SELECT odoo_ready.xid('so', source_system, ticket), source_system,
       odoo_ready.xid('customer', 'NOOL', customer_id), sale_date + time '12:00', ticket, 'FS-' || ticket
FROM silver.field_sales WHERE is_active;

CREATE TABLE odoo_ready.sales_order_lines AS
SELECT odoo_ready.xid('so_line', source_system, sales_line_id) AS external_id,
       odoo_ready.xid('so', source_system, sales_order_id) AS order_xid,
       odoo_ready.xid('product', source_system, product_id) AS product_xid,
       quantity, unit_price_egp AS price_unit, line_total_egp AS line_total
FROM silver.sales_lines WHERE is_active
UNION ALL
SELECT odoo_ready.xid('so_line', source_system, ticket), odoo_ready.xid('so', source_system, ticket),
       odoo_ready.xid('product', 'NOOL', product_id), qty, price_egp, qty * price_egp
FROM silver.field_sales WHERE is_active;

CREATE TABLE odoo_ready.purchase_orders AS
SELECT odoo_ready.xid('po', source_system, purchase_order_id) AS external_id,
       odoo_ready.xid('supplier', source_system, supplier_id) AS partner_xid,
       order_date + time '12:00' AS order_date, source_order_id AS partner_ref,
       'PO-NOOL-' || lpad(purchase_order_id, greatest(6,length(purchase_order_id)), '0') AS name
FROM silver.purchase_orders WHERE is_active;

CREATE TABLE odoo_ready.purchase_order_lines AS
SELECT odoo_ready.xid('po_line', l.source_system, l.purchase_line_id) AS external_id,
       odoo_ready.xid('po', l.source_system, l.purchase_order_id) AS order_xid,
       odoo_ready.xid('material', l.source_system, l.material_id) AS product_xid,
       l.quantity, l.unit_cost_egp AS price_unit, l.quantity * l.unit_cost_egp AS line_total,
       o.order_date::timestamp + interval '12 hours' AS date_planned
FROM silver.purchase_lines l
LEFT JOIN silver.purchase_orders o ON o.is_active AND (o.source_system,o.purchase_order_id)=(l.source_system,l.purchase_order_id)
WHERE l.is_active;

CREATE TABLE odoo_ready.invoices AS
SELECT odoo_ready.xid('invoice', i.source_system, i.invoice_id) AS external_id, 'out_invoice'::text AS move_type,
       odoo_ready.xid('customer', 'NOOL', o.customer_id) AS partner_xid,
       odoo_ready.xid('so', i.source_system, i.sales_order_id) AS order_xid,
       i.invoice_date, 'INV-NOOL-' || lpad(i.invoice_id, greatest(6,length(i.invoice_id)), '0') AS ref,
       'SO-NOOL-' || lpad(i.sales_order_id, greatest(6,length(i.sales_order_id)), '0') AS invoice_origin,
       i.subtotal_egp, i.vat_amount_egp, i.total_egp
FROM silver.invoices i
LEFT JOIN silver.sales_orders o ON o.is_active AND (o.source_system,o.sales_order_id)=(i.source_system,i.sales_order_id)
WHERE i.is_active;

-- Silver has no invoice lines: they are derived from the lines of the invoiced sales order.
CREATE TABLE odoo_ready.invoice_lines AS
SELECT replace(l.external_id, 'nool.so_line_', 'nool.invoice_line_') AS external_id, i.external_id AS invoice_xid,
       l.product_xid, l.quantity, l.price_unit, l.line_total
FROM odoo_ready.invoices i JOIN odoo_ready.sales_order_lines l USING (order_xid);

CREATE TABLE odoo_ready.opening_stock AS
SELECT odoo_ready.xid('quant', 'NOOL', c.product_id) AS external_id,
       odoo_ready.xid('product', 'NOOL', c.product_id) AS product_xid,
       'stock.stock_location_stock'::text AS location_xid, c.physical_qty AS inventory_quantity,
       c.count_date, v.book_qty, v.variance
FROM silver.stock_count c
JOIN reconciliation.stock_variance v USING (count_date, product_id)
WHERE c.is_active AND c.count_date = (SELECT max(count_date) FROM silver.stock_count WHERE is_active);
