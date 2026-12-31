-- Only stage tables are filtered. Keep complete documents or hold the entire document.
DELETE FROM stg_customer_updates u WHERE NOT EXISTS
    (SELECT FROM customer_delta c WHERE c.customer_id=u.customer_id);
DELETE FROM stg_field_sales f WHERE NOT EXISTS
    (SELECT FROM customer_delta c WHERE c.customer_id=f.customer_id)
    OR NOT EXISTS (SELECT FROM stg_products p WHERE p.product_id=f.product_id);
DELETE FROM stg_production_orders o WHERE NOT EXISTS
    (SELECT FROM stg_products p WHERE p.product_id=o.product_id);

DELETE FROM stg_purchase_lines l WHERE NOT EXISTS
    (SELECT FROM stg_materials m WHERE m.material_id=l.material_id);
DELETE FROM stg_purchase_orders o WHERE NOT EXISTS
    (SELECT FROM stg_suppliers s WHERE s.supplier_id=o.supplier_id)
    OR o.purchase_order_id NOT IN (
        SELECT purchase_order_id FROM stg_purchase_lines GROUP BY purchase_order_id
        EXCEPT
        SELECT trim(purchase_order_id) FROM bronze.purchase_lines_current b
        WHERE NOT EXISTS (SELECT FROM stg_purchase_lines l WHERE l.bronze_record_id=b._record_id)
    );
DELETE FROM stg_purchase_lines l WHERE NOT EXISTS
    (SELECT FROM stg_purchase_orders o WHERE o.purchase_order_id=l.purchase_order_id);

DELETE FROM stg_sales_lines l WHERE NOT EXISTS
    (SELECT FROM stg_products p WHERE p.product_id=l.product_id);
DELETE FROM stg_sales_orders o WHERE NOT EXISTS
    (SELECT FROM customer_delta c WHERE c.customer_id=o.customer_id)
    OR o.sales_order_id NOT IN (
        SELECT l.sales_order_id FROM stg_sales_lines l
        JOIN stg_invoices i USING (sales_order_id)
        GROUP BY l.sales_order_id HAVING sum(l.line_total_egp)=max(i.subtotal_egp)
        EXCEPT
        SELECT trim(sales_order_id) FROM bronze.sales_lines_current b
        WHERE NOT EXISTS (SELECT FROM stg_sales_lines l WHERE l.bronze_record_id=b._record_id)
    );
DELETE FROM stg_sales_lines l WHERE NOT EXISTS
    (SELECT FROM stg_sales_orders o WHERE o.sales_order_id=l.sales_order_id);
DELETE FROM stg_invoices i WHERE NOT EXISTS
    (SELECT FROM stg_sales_orders o WHERE o.sales_order_id=i.sales_order_id);

DELETE FROM stg_inventory_movements m
WHERE NOT EXISTS (SELECT FROM stg_products p WHERE p.product_id=m.product_id)
   OR (movement_type='SALE' AND NOT EXISTS
       (SELECT FROM stg_sales_orders o WHERE o.sales_order_id=m.reference_id))
   OR (movement_type='MAKE' AND NOT EXISTS
       (SELECT FROM stg_production_orders o WHERE o.production_order_id=m.reference_id));
DELETE FROM stg_stock_count c WHERE NOT EXISTS
    (SELECT FROM stg_products p WHERE p.product_id=c.product_id);

-- Match signed quantities by document and product, including repeated identical lines.
DO $$
BEGIN
    IF EXISTS (
        WITH expected AS (
            SELECT 'SALE' AS kind,sales_order_id AS ref,product_id,-quantity AS qty FROM stg_sales_lines
            UNION ALL
            SELECT 'MAKE',production_order_id,product_id,produced_qty FROM stg_production_orders
        ), actual AS (
            SELECT movement_type,reference_id,product_id,quantity_change
            FROM stg_inventory_movements WHERE movement_type IN ('SALE','MAKE')
        )
        (SELECT * FROM expected EXCEPT ALL SELECT * FROM actual)
        UNION ALL
        (SELECT * FROM actual EXCEPT ALL SELECT * FROM expected)
    ) THEN
        RAISE EXCEPTION 'Stock movements do not match published documents';
    END IF;
END $$;
