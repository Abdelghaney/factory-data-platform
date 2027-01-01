-- Invalid rows are logged and removed. A document with one bad line is held completely.
CREATE TEMP TABLE errs (entity text, external_id text, error text) ON COMMIT DROP;

-- Block ambiguous references before removing any held rows.
DO $$
DECLARE t text;
BEGIN
    CREATE TEMP TABLE all_ids (id text PRIMARY KEY CHECK (id ~ '^(nool|nool_excel)[.][A-Za-z0-9_-]+$')) ON COMMIT DROP;
    FOREACH t IN ARRAY ARRAY['partners','products','product_categories','partner_categories',
        'sales_orders','sales_order_lines','purchase_orders','purchase_order_lines',
        'invoices','invoice_lines','opening_stock'] LOOP
        EXECUTE format('INSERT INTO all_ids SELECT external_id FROM odoo_ready.%I', t);
    END LOOP;
END $$;

INSERT INTO errs SELECT 'partners', external_id, 'BAD_PARTNER'
FROM odoo_ready.partners p WHERE nullif(trim(ref),'') IS NULL OR
    (customer_rank=1 AND ((city IS NOT NULL AND state_xid IS NULL) OR
    NOT EXISTS (SELECT FROM odoo_ready.partner_categories c WHERE c.external_id=p.category_xid)));

INSERT INTO errs SELECT 'products', external_id, 'V-P2_PRICE_REVIEW'
FROM odoo_ready.products WHERE sale_ok AND list_price > 5 * standard_price;
INSERT INTO errs SELECT 'products', external_id, 'BAD_SKU_OR_COST'
FROM odoo_ready.products WHERE nullif(trim(default_code),'') IS NULL OR
    (sale_ok AND (standard_price IS NULL OR list_price IS NULL OR standard_price <= 0 OR list_price < standard_price));
INSERT INTO errs
SELECT 'products', odoo_ready.xid('product',source_system,product_id), 'V-P3_INVALID_OR_DUPLICATE'
FROM (SELECT *, count(*) OVER (PARTITION BY product_name,color,size) AS copies
      FROM silver.products WHERE is_active) p
WHERE copies>1 OR nullif(trim(product_name),'') IS NULL OR nullif(trim(color),'') IS NULL OR nullif(trim(size),'') IS NULL;

-- Master data
INSERT INTO errs SELECT 'partners', external_id, 'MISSING_NAME' FROM odoo_ready.partners WHERE coalesce(trim(name), '') = '';
INSERT INTO errs SELECT 'partners', external_id, 'DUPLICATE_EXTERNAL_ID' FROM odoo_ready.partners GROUP BY 2 HAVING count(*) > 1;
INSERT INTO errs SELECT 'products', external_id, 'MISSING_NAME' FROM odoo_ready.products WHERE coalesce(trim(name), '') = '';
INSERT INTO errs SELECT 'products', external_id, 'DUPLICATE_EXTERNAL_ID' FROM odoo_ready.products GROUP BY 2 HAVING count(*) > 1;
INSERT INTO errs SELECT 'products', external_id, 'UNKNOWN_UNIT' FROM odoo_ready.products WHERE uom_xid IS NULL;
INSERT INTO errs SELECT 'products', external_id, 'NEGATIVE_PRICE' FROM odoo_ready.products WHERE list_price < 0 OR standard_price < 0;
DELETE FROM odoo_ready.partners WHERE external_id IN (SELECT external_id FROM errs WHERE entity = 'partners');
DELETE FROM odoo_ready.products WHERE external_id IN (SELECT external_id FROM errs WHERE entity = 'products');

CREATE INDEX ON odoo_ready.partners(external_id);
CREATE INDEX ON odoo_ready.products(external_id);
CREATE INDEX ON odoo_ready.sales_orders(external_id);
CREATE INDEX ON odoo_ready.purchase_orders(external_id);
CREATE INDEX ON odoo_ready.invoice_lines(invoice_xid);
CREATE INDEX ON odoo_ready.sales_order_lines(order_xid);
CREATE INDEX ON odoo_ready.purchase_order_lines(order_xid);
ANALYZE odoo_ready.invoice_lines;

-- Lines
INSERT INTO errs SELECT 'sales_order_lines', external_id,
    CASE WHEN NOT EXISTS (SELECT FROM odoo_ready.products p WHERE p.external_id = l.product_xid) THEN 'MISSING_PRODUCT'
         WHEN quantity <= 0 OR price_unit < 0 THEN 'BAD_QTY_OR_PRICE' ELSE 'LINE_TOTAL_MISMATCH' END
FROM odoo_ready.sales_order_lines l
WHERE NOT EXISTS (SELECT FROM odoo_ready.products p WHERE p.external_id = l.product_xid)
   OR quantity IS NULL OR quantity <= 0 OR price_unit IS NULL OR price_unit < 0 OR quantity * price_unit IS DISTINCT FROM line_total;
INSERT INTO errs SELECT 'purchase_order_lines', external_id, 'MISSING_PRODUCT_OR_BAD_VALUE'
FROM odoo_ready.purchase_order_lines l
WHERE NOT EXISTS (SELECT FROM odoo_ready.products p WHERE p.external_id = l.product_xid)
   OR quantity IS NULL OR quantity <= 0 OR price_unit IS NULL OR price_unit <= 0 OR date_planned IS NULL;

-- Headers
INSERT INTO errs SELECT 'sales_orders', external_id, 'MISSING_CUSTOMER_LINES_OR_BAD_LINE'
FROM odoo_ready.sales_orders o
WHERE order_date IS NULL OR order_date::date NOT BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
   OR NOT EXISTS (SELECT FROM odoo_ready.partners p WHERE p.external_id = o.partner_xid)
   OR NOT EXISTS (SELECT FROM odoo_ready.sales_order_lines l WHERE l.order_xid = o.external_id)
   OR EXISTS (SELECT FROM odoo_ready.sales_order_lines l JOIN errs e
              ON e.entity = 'sales_order_lines' AND e.external_id = l.external_id WHERE l.order_xid = o.external_id);
INSERT INTO errs SELECT 'purchase_orders', external_id, 'MISSING_SUPPLIER_LINES_OR_BAD_LINE'
FROM odoo_ready.purchase_orders o
WHERE order_date IS NULL OR order_date::date NOT BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
   OR NOT EXISTS (SELECT FROM odoo_ready.partners p WHERE p.external_id = o.partner_xid)
   OR NOT EXISTS (SELECT FROM odoo_ready.purchase_order_lines l WHERE l.order_xid = o.external_id)
   OR EXISTS (SELECT FROM odoo_ready.purchase_order_lines l JOIN errs e
              ON e.entity = 'purchase_order_lines' AND e.external_id = l.external_id WHERE l.order_xid = o.external_id);
DELETE FROM odoo_ready.sales_orders WHERE external_id IN (SELECT external_id FROM errs WHERE entity = 'sales_orders');
DELETE FROM odoo_ready.purchase_orders WHERE external_id IN (SELECT external_id FROM errs WHERE entity = 'purchase_orders');
INSERT INTO errs SELECT 'sales_order_lines', external_id, 'HELD_WITH_ORDER' FROM odoo_ready.sales_order_lines l
WHERE NOT EXISTS (SELECT FROM odoo_ready.sales_orders o WHERE o.external_id = l.order_xid);
DELETE FROM odoo_ready.sales_order_lines l WHERE NOT EXISTS (SELECT FROM odoo_ready.sales_orders o WHERE o.external_id = l.order_xid);
INSERT INTO errs SELECT 'purchase_order_lines', external_id, 'HELD_WITH_ORDER' FROM odoo_ready.purchase_order_lines l
WHERE NOT EXISTS (SELECT FROM odoo_ready.purchase_orders o WHERE o.external_id = l.order_xid);
DELETE FROM odoo_ready.purchase_order_lines l WHERE NOT EXISTS (SELECT FROM odoo_ready.purchase_orders o WHERE o.external_id = l.order_xid);

-- Invoices
INSERT INTO errs SELECT 'invoices', external_id, 'MISSING_ORDER_OR_TOTAL_MISMATCH'
FROM odoo_ready.invoices i
WHERE invoice_date IS NULL OR invoice_date NOT BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
   OR subtotal_egp IS NULL OR vat_amount_egp IS NULL OR total_egp IS NULL
   OR NOT EXISTS (SELECT FROM odoo_ready.sales_orders o WHERE o.external_id = i.order_xid)
   OR abs(subtotal_egp + vat_amount_egp - total_egp) > 0
   OR abs(round(subtotal_egp * 0.14, 2) - vat_amount_egp) > 0
   OR subtotal_egp IS DISTINCT FROM
      (SELECT sum(line_total) FROM odoo_ready.invoice_lines l WHERE l.invoice_xid = i.external_id);
INSERT INTO errs SELECT 'invoice_lines', l.external_id, 'HELD_WITH_INVOICE' FROM odoo_ready.invoice_lines l
WHERE l.invoice_xid IN (SELECT external_id FROM errs WHERE entity = 'invoices');
DELETE FROM odoo_ready.invoices WHERE external_id IN (SELECT external_id FROM errs WHERE entity = 'invoices');
DELETE FROM odoo_ready.invoice_lines l WHERE NOT EXISTS (SELECT FROM odoo_ready.invoices i WHERE i.external_id = l.invoice_xid);

-- Opening stock
INSERT INTO errs SELECT 'opening_stock', external_id, 'MISSING_PRODUCT_OR_NEGATIVE_QTY'
FROM odoo_ready.opening_stock s
WHERE inventory_quantity IS NULL OR inventory_quantity < 0 OR count_date IS DISTINCT FROM date '2025-12-31' OR NOT EXISTS (SELECT FROM odoo_ready.products p WHERE p.external_id = s.product_xid);
DELETE FROM odoo_ready.opening_stock WHERE external_id IN (SELECT external_id FROM errs WHERE entity = 'opening_stock');

-- Explicit review queue. None of these groups are released to Odoo.
CREATE TABLE odoo_ready.pending_approval AS
SELECT 'Customers' AS scope, count(*) AS records, NULL::numeric AS amount,
       'D1 / D7: confirm version and company type' AS reason
FROM odoo_ready.partners WHERE customer_rank=1
UNION ALL SELECT 'Products', count(*), NULL, 'Confirm sales VAT external ID'
FROM odoo_ready.products WHERE sale_ok
UNION ALL SELECT 'Purchases', count(distinct o.external_id), sum(line_total), 'D8: purchase tax'
FROM odoo_ready.purchase_orders o JOIN odoo_ready.purchase_order_lines l ON o.external_id=l.order_xid WHERE partner_ref IS NULL
UNION ALL SELECT 'Textile', count(distinct o.external_id), sum(line_total), 'D4 / D8: scope and purchase tax'
FROM odoo_ready.purchase_orders o JOIN odoo_ready.purchase_order_lines l ON o.external_id=l.order_xid WHERE partner_ref IS NOT NULL
UNION ALL SELECT 'Sales', count(distinct o.external_id), sum(line_total), 'D2: draft policy and VAT'
FROM odoo_ready.sales_orders o JOIN odoo_ready.sales_order_lines l ON o.external_id=l.order_xid WHERE source_system='NOOL'
UNION ALL SELECT 'Field sales', count(distinct o.external_id), sum(line_total), 'D5: scope and tax basis'
FROM odoo_ready.sales_orders o JOIN odoo_ready.sales_order_lines l ON o.external_id=l.order_xid WHERE source_system='EXCEL'
UNION ALL SELECT 'Invoices', count(*), sum(total_egp), 'D2: VAT, journal, income account and status'
FROM odoo_ready.invoices
UNION ALL SELECT 'Physical stock', count(*), sum(inventory_quantity), 'D3: physical vs book stock'
FROM odoo_ready.opening_stock
UNION ALL SELECT 'Book stock', count(*), sum(book_qty), 'D3: ' || count(*) FILTER (WHERE variance<>0) || ' differences'
FROM odoo_ready.opening_stock;
