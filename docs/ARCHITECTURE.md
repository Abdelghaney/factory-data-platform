# Factory Data Platform — Ubuntu

Run all commands from the repository root, one level above docs/. Set .env from .env.example with distinct passwords.
Keep POSTGRES_PORT and MIGRATION_DB_PORT aligned (5434). Use migration_user for migration_db.
Source snapshots live locally in data/nool/extracts and independent inputs in data/nool/Excel.
The training inputs are tracked in Git. Keep credentials in the ignored .env file.

    docker compose up -d --wait postgres
    .venv/bin/python -m scripts.bootstrap
    docker compose up -d --build legacy

Bootstrap uses the existing admin account locally, applies schema updates to the existing volume,
syncs migration_user and legacy_user passwords from .env, and seeds an empty legacy_db once.
Open http://localhost:8765. CSV exports go to data/nool/exports. Stop with docker compose stop.
Only the two local services are deployed. Existing odoo_db is dormant.

## Data flow

- NOOL → legacy_db.public (11 operational tables). migration_user reads them.
- Department Excel files alongside legacy_db → migration_db.bronze + audit.
- Current quality evaluation: mapping.aliases → audit.dq_decisions → quarantine and reconciliation views.
- Run `.venv/bin/python -m migration.silver.run` after quality to publish all 14 tables atomically. Use is_active for current rows. Review audit.silver_publications.
- Planned: silver → odoo_ready → import files for the Odoo team.
- Planned: silver → extract_user → factory_dw.raw → staging → intermediate → dimensions/facts → marts → Power BI.
- airflow_db is reserved for orchestration. Bronze ingestion runs on demand. Scheduling and warehouse transformations are pending.

Do not ingest CSV copies together with live tables. The older data/raw sources were archived outside the repository.
Run `.venv/bin/python -m migration.quality.quality` after each refresh. For profiling use `.venv/bin/python -m data_profiling.profile_bronze`. Reports are saved in data/profiling/.
Opening inventory is OPEN, output MAKE, shipments SALE. Only finished goods are tracked.
FieldSales has 240 rows including 10 repeats, 30 overlaps and 5 unknown customers.
Expected incremental net is EGP 305890 from 195 tickets. StockCount is as of 2025-12-31.
Use the source date cutoff for reconciliation, excluding subsequent interactive entries.

## Catalog extension
The 2025 training database includes selected textile master records and complete closed purchase orders.
Use live legacy_db.public as the extraction source. Include source_order_id and source_line_id for historical purchases.
The original and supplemental CSVs in data/nool/extracts and data/nool/catalog are bootstrap inputs only.
The three spreadsheets in data/nool/Excel are separate operational sources.
Products PRD* have no opening stock. StockCount only covers the original 80 products.
No old sales, invoices, production or stock movements were brought forward.
Purchase orders with a non-null source_order_id belong to the separate textile scenario.
Filter them out for original NOOL comparisons. Customer categories and cities require normalization in Silver.

## Bronze refresh

From the project root after bootstrap, run the same command for initial and incremental ingestion.

    .venv/bin/python -m migration.ingestion.bronze

Use the project virtual environment and migration_user. The loader reads the 11 tables from
legacy_db in a read-only repeatable-read transaction and the three workbooks from data/nool/Excel.
Publish complete workbooks before starting. No CSV copies or archived data are ingested.
Every run scans the full sources. Only changed rows are written. Changes between scans cannot be recovered.
Headers and sheet names must match the configured layout. Formulas are preserved as text.
Database row numbers are positions in primary-key order. Excel uses physical row numbers including the header.
Keys are the first database column, ticket, count_date + product_id, or customer_id respectively,
with a 1-based occurrence counter for repeated keys. Changing duplicate order may produce updates.
Keep raw duplicate rows for Silver reconciliation.

Use bronze.<dataset>_current for the latest live version. The base tables hold append-only
I/U/D events, including deletes with negative synthetic row numbers and the prior hash.
_source_row for a live row refers to its last changed batch. A completely empty replacement
of a nonempty source fails the run. A partial snapshot can look like deletions.
After a failure correct the input and rerun. All 14 batches commit together. A subsequent
run marks interrupted runs failed after acquiring the session lock.

    SELECT * FROM audit.summary ORDER BY started_at DESC LIMIT 10;
    SELECT dataset_name,status,source_row_count,inserted_count,updated_count,
           deleted_count,unchanged_count,error_message
    FROM audit.ingestion_logs
    WHERE run_id=(SELECT run_id FROM audit.runs ORDER BY started_at DESC LIMIT 1)
    ORDER BY dataset_name;

A successful unchanged dataset has loaded_row_count = 0. file_hash is SHA-256 over workbook
bytes or over the ordered table column list and row digests. No automatic schedule is enabled.
