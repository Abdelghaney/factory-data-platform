CREATE TABLE IF NOT EXISTS audit.silver_publications (
    publication_id uuid, dq_run_id uuid NOT NULL REFERENCES audit.dq_runs,
    dataset text, source_rows bigint NOT NULL, active_rows bigint NOT NULL,
    excluded_rows bigint NOT NULL, changed_rows bigint NOT NULL,
    published_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    PRIMARY KEY (publication_id,dataset),
    CHECK(source_rows = active_rows + excluded_rows AND excluded_rows >= 0)
);

CREATE OR REPLACE VIEW reconciliation.stock_variance AS
SELECT c.count_date,c.product_id,c.physical_qty,coalesce(sum(m.quantity_change),0) AS book_qty,
       c.physical_qty-coalesce(sum(m.quantity_change),0) AS variance
FROM silver.stock_count c LEFT JOIN silver.inventory_movements m
 ON m.product_id=c.product_id AND m.movement_date<=c.count_date AND m.is_active
WHERE c.is_active
GROUP BY c.count_date,c.product_id,c.physical_qty;

CREATE OR REPLACE VIEW reconciliation.sales_net AS
SELECT 'NOOL' AS source_system, count(*) AS documents, sum(subtotal_egp) AS net_egp
FROM silver.invoices WHERE is_active
UNION ALL
SELECT 'EXCEL', count(*), sum(qty*price_egp)
FROM silver.field_sales WHERE is_active;
