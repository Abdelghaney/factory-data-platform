-- Run after validation, inside the same snapshot. Keep excluded records in Silver.
CREATE TEMP TABLE exclusions (
    entity text, external_id text, reason text, PRIMARY KEY (entity, external_id)
) ON COMMIT DROP;

INSERT INTO exclusions
SELECT 'purchase_orders', external_id, 'D4 textile' FROM odoo_ready.purchase_orders
WHERE partner_ref IS NOT NULL;
INSERT INTO exclusions
SELECT 'purchase_order_lines', l.external_id, 'D4 textile'
FROM odoo_ready.purchase_order_lines l JOIN odoo_ready.purchase_orders o ON o.external_id=l.order_xid
WHERE o.partner_ref IS NOT NULL;
INSERT INTO exclusions
SELECT 'partners', partner_xid, 'D4 textile-only supplier'
FROM odoo_ready.purchase_orders GROUP BY partner_xid HAVING bool_and(partner_ref IS NOT NULL);
INSERT INTO exclusions
SELECT 'products', l.product_xid, 'D4 textile-only material'
FROM odoo_ready.purchase_order_lines l JOIN odoo_ready.purchase_orders o ON o.external_id=l.order_xid
GROUP BY l.product_xid HAVING bool_and(o.partner_ref IS NOT NULL);

DELETE FROM odoo_ready.purchase_order_lines l USING exclusions e
WHERE e.entity='purchase_order_lines' AND e.external_id=l.external_id;
DELETE FROM odoo_ready.purchase_orders WHERE partner_ref IS NOT NULL;
DELETE FROM odoo_ready.partners p USING exclusions e WHERE e.entity='partners' AND p.external_id=e.external_id;
DELETE FROM odoo_ready.products p USING exclusions e WHERE e.entity='products' AND p.external_id=e.external_id;

CREATE TABLE odoo_ready.pending_approval AS
SELECT 'Materials' AS scope, count(*) AS records, NULL::numeric AS amount, 'D8 purchase tax' AS reason
FROM odoo_ready.products WHERE purchase_ok
UNION ALL SELECT 'Products', count(*), NULL, 'D8 sales VAT' FROM odoo_ready.products WHERE sale_ok
UNION ALL SELECT 'Purchases', count(distinct o.external_id), sum(line_total), 'D8 purchase tax'
FROM odoo_ready.purchase_orders o JOIN odoo_ready.purchase_order_lines l ON o.external_id=l.order_xid
UNION ALL SELECT CASE source_system WHEN 'NOOL' THEN 'Sales' ELSE 'Field sales' END,
    count(distinct o.external_id), sum(line_total), 'D8 sales VAT'
FROM odoo_ready.sales_orders o JOIN odoo_ready.sales_order_lines l ON o.external_id=l.order_xid GROUP BY source_system
UNION ALL SELECT 'Invoices', count(*), sum(total_egp), 'D8 sales VAT, journal and income account'
FROM odoo_ready.invoices
UNION ALL SELECT 'Opening stock', count(*), sum(inventory_quantity), 'D3 approved; waits for D8 product file'
FROM odoo_ready.opening_stock;
