> [Daily Odoo generation and Airflow schedule](DAILY.md) · 03:15 Cairo. Manual DAG tests on the primary environment can now write completed days. Use isolated copies for simulation tests.

# NOOL Gold

Run once on a fresh factory_dw after Silver as the database administrator.

```sql
CREATE SCHEMA gold AUTHORIZATION nool_pipeline;
REVOKE ALL ON SCHEMA gold FROM PUBLIC;
```

From the project root, run the manual Airflow chain and the rollback-only test.

```bash
bash scripts/airflow_local.sh dags test nool_odoo_cdc
.venv/bin/python -m scripts.test_gold_rollback
.venv/bin/python -m scripts.gold_guide
```

The current snapshot is rebuilt atomically via DELETE and INSERT under the shared advisory lock. Dimensions reflect current attributes (Type 1). Preserve natural keys and domain prefixes. Apply reviewed schema migrations before changing physical column definitions. KPI history stores aggregates per successful run. Row history is not archived. The HTML guide is a static export. Review access before distributing internal metrics.

A BLOCKED run retains the last published tables. Check the latest audit before consuming the last successful KPI view. WARN inherits Silver exceptions. Inspect the Bronze audit for underlying quality issues. Use a restricted aggregate view for approved reporting. No grants to BI users are included. Stewards are proposed. The pipeline role owns the audit tables, so independent retention and immutable auditing remain separate controls.

```sql
SELECT * FROM gold.audit ORDER BY finished DESC LIMIT 1;
SELECT * FROM gold.kpis ORDER BY metric;
SELECT f.line_key, f.net_egp, f.gold_run, f.lineage, a.silver_run,
       s.bronze_run, b.batch AS last_change, b.pk,
       encode(sha256(convert_to(b.payload::text,'UTF8')),'hex')
         = f.lineage->'sale_order_line'->>'fingerprint' AS verified
FROM gold.fact_sales f JOIN gold.audit a ON a.run=f.gold_run
JOIN silver.audit s ON s.run=a.silver_run
JOIN nool.bronze b ON b.src='odoo_sim.sale_order_line'
 AND b.pk=f.lineage->'sale_order_line'->'key'
ORDER BY f.line_key LIMIT 1;
```

Use gold.field_catalog and gold.kpi_catalog filtered to the publication revision. For Power BI use one-to-many, single direction dimension relationships. Duplicate dim_item for output_item_key and dim_location for from_key/to_key. Use measures filtered by units. Never sum order counts across groups or average rejection percentages. Inventory is the latest close only. The reporting scope assumes one delivery per sales line and closed simulation days.
