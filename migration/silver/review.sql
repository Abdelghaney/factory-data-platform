-- Connect to migration_db. These checks are read-only.
SELECT publication_id, published_at, dq_run_id, source_rows, ready, review,
       excluded, inserted, updated, deactivated, unchanged
FROM audit.customer_publications ORDER BY publication_id DESC LIMIT 5;

SELECT city_source, quality_status, count(*) AS customers,
       count(city) AS resolved_cities
FROM silver.customers
WHERE is_active AND source_system='NOOL'
GROUP BY city_source, quality_status;

-- Show the original spelling next to suggestions, never as an approved correction.
SELECT s.customer_id, s.raw_city, s.city, s.review_reasons,
       p.candidate, p.similarity, p.alternative
FROM silver.customers s
LEFT JOIN mapping.customer_preview p ON p.customer_id=s.customer_id
WHERE s.source_system='NOOL' AND s.is_active AND s.quality_status='REVIEW'
ORDER BY s.customer_id;

-- Follow each approved spreadsheet update to its original row.
SELECT s.customer_id, s.raw_city, u.city AS excel_city, s.city,
       u.approved_on, u._source_file, u._source_row
FROM silver.customers s JOIN bronze.customer_updates u
  ON u._record_id=s.city_update_record_id
WHERE s.is_active AND s.source_system='NOOL'
ORDER BY s.customer_id;

SELECT count(*) AS unlinked_orders
FROM bronze.sales_orders_current o LEFT JOIN silver.customers c
  ON c.source_system='NOOL' AND c.customer_id=o.customer_id AND c.is_active
WHERE c.customer_id IS NULL;

SELECT * FROM audit.silver_publications
WHERE publication_id=(SELECT publication_id FROM audit.silver_publications
                      ORDER BY published_at DESC LIMIT 1)
ORDER BY dataset;

SELECT * FROM reconciliation.sales_net;
SELECT * FROM reconciliation.stock_variance WHERE variance <> 0;
