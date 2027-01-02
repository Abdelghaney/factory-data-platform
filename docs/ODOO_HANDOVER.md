# NOOL 2025 engineering handover

**Scope approved for simulation. Accounting configuration pending.** No import, posting, or connection to Odoo.
Owner approval applies to the training scenario only. The receiving team owns testing and import.
Use the [versioned profile](../config/migration_approvals.json) over the earlier proposals in
[the mapping](odoo_mapping/README.md). Never combine older CSV batches with this batch.

## Decisions and scope

| Decision | Engineering disposition |
|---|---|
| D1 | Odoo 19 Community, Egypt, EGP. Contacts, Sales, Purchase, Inventory, Invoicing and Egyptian localization. |
| D2 | 2025 transactions remain drafts. Target cutover 2026-01-01. Do not confirm historical movements. |
| D3 | Physical balance 27,370 at 2025-12-31, book 27,366. All eight differences accepted. The complete stock snapshot is fingerprinted. |
| D4 | Retain textile only in Silver and the future warehouse. Exclude 16,255 orders, 32,510 lines, 97 exclusive suppliers and 48 exclusive materials. |
| D5 | 195 pre-tax field orders, separate from 8,843 core orders. No extra invoices. |
| D6 | Hold PRD257 for price review. Keep the original price in Silver. |
| D7 | Company contacts. Keep 22 missing cities blank. Never merge identical names. |
| D8 | 14% source VAT accepted as a simulation assumption. Target sales VAT, purchase tax treatment, sales journal and income account remain pending. |
| D9 | Retain production orders and historical stock movements for analytics only. |

## Reproduce and verify

Run `.venv/bin/python run_pipeline.py` on Ubuntu. An Odoo-only replay uses
`.venv/bin/python -m migration.odoo.run`. Use the export ID in
`data/odoo_export/reports/manifest.json` to reconcile the Silver publication with
`audit.migration_approvals`, `audit.odoo_exports` and `audit.odoo_errors`.
The database records decision snapshots at run time. Recorded time is distinct from business approval time.
The profile hash guards against accidental changes. It is not a digital signature.
A revised scope needs a new version, reviewed rules and tests in approvals.py and scope.sql.
A failed run does not authorize reuse of an old batch for new data.

| Folder | Contents |
|---|---|
| approved | 01 tags, 02 categories, 03 customers, 04 suppliers. Engineering approval only. |
| pending_approval | 05–06 wait on tax settings. 07–10 also need these masters. 11 contains approved physical quantities and waits on 06. |
| excluded | Keys and reasons for D4 and D6. Never load this register. |
| reports | Reconciliation across all scoped CSV including drafts, inventory variances and file hashes. |

Silver count = excluded + held + scoped rows. Each CSV reference must resolve within the ordered batch or expected target setup.
Sales lines total EGP 40,233,840 including EGP 305,890 of field sales. Invoice net EGP 39,927,950
covers core sales only. Gross invoice amount EGP 45,517,863. Core purchases EGP 8,356,344.
Do not add invoice value to order value as revenue.

## Implementation team checklist

1. Verify modules, company, currency, units, state IDs, stock location and existing external IDs.
2. Provide confirmed ODOO_SALES_VAT_XID, ODOO_JOURNAL_XID and ODOO_INCOME_ACCOUNT_XID for preview.
   Agree purchase tax treatment separately. Empty tax columns do not signify zero tax.
   Environment values alone cannot approve D8. A reviewed follow-up is needed to implement the purchase rule and release dependent files.
3. Test a sample in dependency order. Verify invoice_origin availability, accounts and VAT.
   A text reference alone does not establish an Odoo billing relationship.
4. Compare draft counts, line totals and inventory against the handover reports before any real import.
