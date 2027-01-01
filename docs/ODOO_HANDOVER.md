# Odoo 19 migration review

**Pending approval.** This project produces review drafts only. It does not connect to Odoo.
No CSV in this directory tree is approved for import. Do not combine the old CSV batches
with this version. If any old IDs were used in a target, reconcile them before any import.

## Reproduce the review

From the repository root on Ubuntu with the source services running, run
`.venv/bin/python run_pipeline.py`. To rebuild only the drafts from the latest complete
Silver publication, run `.venv/bin/python -m migration.odoo.run`.
The runner rebuilds the generated `odoo_ready` tables and replaces the entire
`data/odoo_export/` directory. Keep manual edits and signed approvals elsewhere.
The previous inventory approval flag is disabled. A successful run never releases a batch.

1. [Transform](../migration/odoo/transform.sql) uses active Silver rows and the
   [mapping](odoo_mapping/source_to_target_mapping.md) and [ID strategy](odoo_mapping/external_id_strategy.md).
2. [Validate](../migration/odoo/validate.sql) blocks malformed or duplicate IDs,
   holds bad master data and dependent documents and builds `odoo_ready.pending_approval`.
   A held record is excluded from CSV. Pending records remain visible in review drafts.
3. [Export](../migration/odoo/run.py) writes UTF-8 CSV in
   `data/odoo_export/pending_approval/` in [dependency order](odoo_mapping/import_dependency_diagram.md).
   Parts contain up to 2,000 whole documents. Only the first line carries header fields.
4. CSV read-back validates IDs and references against the draft files and expected setup IDs.
   The local report ODOO_RECONCILIATION.md compares counts and amounts with Silver and
   records pending groups separately. See `audit.odoo_exports` for hashes and
   `audit.odoo_errors` for holds using the report export ID.

## Before release

Follow the [decision list](odoo_mapping/README.md). Every group remains pending D1.
Confirm the target version, modules, Egypt localization, EGP, units, states and company.
The mapping proposes company contacts (D7) and draft documents (D2).
Check the invoice origin field on the test database. If read-only, append it to the reference.
Draft invoice references do not create a sales order billing link.

| Draft | Decision |
|---|---|
| 01–06 master data | Confirm company type and product taxes. Correct PRD257 at source before rerunning (D6). |
| 07 purchases | Verify purchase tax (D8). Textile orders with source_order_id are separate (D4). |
| 08 sales | Confirm the date and VAT configuration. |
| 09 field sales | Confirm scope and whether prices include VAT (D5). No assumed tax or invoices. |
| 10 invoices | Confirm sales VAT, journal and income account. |
| 11 opening stock review | Resolve the eight differences and approve physical vs book quantities (D3). This is a worksheet, not an import file. |

For a configured preview, supply confirmed external IDs as process environment variables
`ODOO_SALES_VAT_XID`, `ODOO_JOURNAL_XID` and `ODOO_INCOME_ACCOUNT_XID`.
Unset values stay blank. They do not imply a zero tax rate. Supplying them does not release files.
Test a small sample in the implementation team's Odoo sandbox before approving a release.
Production orders and historical inventory movements remain outside the import (D9).
