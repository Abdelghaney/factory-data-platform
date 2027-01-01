# Odoo Migration Handover (Task 2)

## Status and assumptions to confirm
No approved Task 1 mapping was in the repository, so this work uses the mapping below. **Please confirm it before a real import.**
- Target version: **Odoo 19**. Modules: Contacts, Sales, Purchase, Invoicing, Inventory, Egypt localisation.
- The files have **not** been test-imported into an Odoo instance. Start with a small sample on a test database.
- All partners are in Egypt (`base.eg`). Currency is EGP (the company currency must be EGP).
- Sales tax is written as the tax name `14%`. Check the exact name in Odoo; if purchase and sales taxes share it, replace it with the tax external ID.
- No purchase tax is known from the source. Check the product default taxes before importing purchase orders.

## How to run (after the Silver pipeline)
```bash
.venv/bin/python run_pipeline.py
.venv/bin/python -m migration.odoo.run
# only after the stock count is approved:
.venv/bin/python -m migration.odoo.run --approve-inventory "Approver Name"
```
Output: `odoo_ready` tables, CSV files in `data/odoo_export/`, `docs/ODOO_RECONCILIATION.md`, and the audit tables `audit.odoo_exports` and `audit.odoo_errors`.

## Import order (dependencies)
```mermaid
flowchart LR
    C[01 Partner tags] --> P[02 Customers and suppliers]
    P --> SO[04 Sales orders and lines]
    PR[03 Products and materials] --> SO
    P --> PO[05 Purchase orders and lines]
    PR --> PO
    P --> INV[06 Invoices and lines]
    PR --> INV
    PR --> ST[07 Opening stock, after approval]
```
Import files in numeric order, then `part01`, `part02`, and so on. In Odoo: open the list view, Import records, upload the CSV, **Test**, then Import. Enable Units of Measure first (for kg and meter).

## Source-to-target mapping
| Odoo model | Odoo field | Source (Silver) | Type | Required | Rule |
|---|---|---|---|---|---|
| res.partner.category | name | customers.customer_type | text | yes | distinct values |
| res.partner | id | customer_id / supplier_id | external ID | yes | see below |
| res.partner | name | customer_name / supplier_name | text | yes | |
| res.partner | ref | customer_id / supplier_id | text | yes | legacy code |
| res.partner | city | customers.city | text | no | empty when unresolved in Silver |
| res.partner | country_id/id | constant | relation | yes | base.eg |
| res.partner | category_id/id | customers.customer_type | relation | no | customers only |
| res.partner | customer_rank, supplier_rank | source table | integer | yes | 1 / 0 |
| product.product | name | product_name, color, size / material_name | text | yes | "name - color / size" for products |
| product.product | default_code | product_id / material_id | text | yes | |
| product.product | type, is_storable | constant | selection, boolean | yes | consu, True |
| product.product | sale_ok, purchase_ok | source table | boolean | yes | products sold, materials purchased |
| product.product | list_price, standard_price | selling_price, standard_cost | decimal | yes | 0 for materials |
| product.product | uom_id/id | materials.unit | relation | yes | kg, meter, piece to Odoo UoM; products use Units |
| sale.order | partner_id/id | customer_id | relation | yes | |
| sale.order | date_order | order_date / field_sales.sale_date | date | yes | |
| sale.order | client_order_ref | sales_order_id / ticket | text | yes | |
| sale.order.line | product_id/id, product_uom_qty, price_unit | sales_lines, field_sales | relation, decimal | yes | |
| sale.order.line | tax_ids | constant | relation | yes | 14% |
| purchase.order | partner_id/id, date_order | supplier_id, order_date | relation, date | yes | |
| purchase.order | partner_ref | source_order_id, else purchase_order_id | text | yes | |
| purchase.order.line | product_id/id, product_qty, price_unit | purchase_lines | relation, decimal | yes | |
| purchase.order.line | date_planned | order_date | datetime | yes | order date at 12:00 |
| account.move | move_type | constant | selection | yes | out_invoice |
| account.move | partner_id/id | sales_orders.customer_id | relation | yes | through the order |
| account.move | invoice_date, ref, invoice_origin | invoice_date, invoice_id, sales_order_id | date, text | yes | |
| account.move.line | product_id/id, quantity, price_unit, tax_ids | sales lines of the invoiced order | relation, decimal | yes | derived |
| stock.quant | product_id/id, inventory_quantity | stock_count (latest date) | relation, decimal | yes | location stock.stock_location_stock |

## Data dictionary (`odoo_ready`)
`external_id` is the unique record key; columns ending in `_xid` point to another record's external ID.

| Table | Contains | Columns |
|---|---|---|
| partner_categories | customer types | external_id, name |
| partners | customers and suppliers | external_id, name, ref, city, country_xid, category_xid, customer_rank, supplier_rank |
| products | finished goods and materials | external_id, name, default_code, type, is_storable, sale_ok, purchase_ok, list_price, standard_price, uom_xid |
| sales_orders | NOOL orders and new field sales | external_id, source_system, partner_xid, order_date, client_order_ref |
| sales_order_lines | order lines | external_id, order_xid, product_xid, quantity, price_unit, line_total |
| purchase_orders | purchase headers | external_id, partner_xid, order_date, partner_ref |
| purchase_order_lines | purchase lines | external_id, order_xid, product_xid, quantity, price_unit, line_total, date_planned |
| invoices | customer invoices | external_id, move_type, partner_xid, order_xid, invoice_date, ref, invoice_origin, subtotal_egp, vat_amount_egp, total_egp |
| invoice_lines | derived invoice lines | external_id, invoice_xid, product_xid, quantity, price_unit, line_total |
| opening_stock | latest physical count | external_id, product_xid, location_xid, inventory_quantity, count_date, book_qty, variance |

## External ID strategy
`nool.<entity>_<source>_<legacy key>`, for example `nool.customer_nool_C0001` or `nool.so_excel_OUT-1`.
Characters other than letters, digits, `_` and `-` become `_`. The IDs are built only from source keys, so a re-import updates records instead of duplicating them.

## Validation rules and missing data
- Only active Silver rows are used (duplicates, overlaps and rejected rows were already excluded there).
- Required name, unique external ID, known unit, no negative price.
- Lines need a known product, quantity above 0, price of 0 or more, and a correct line total.
- Orders need a known partner and at least one line. One bad line holds the whole order.
- Invoices need their order, VAT of 14%, subtotal + VAT = total, and subtotal = sum of lines.
- Rejected records are not exported; they are logged in `audit.odoo_errors`.
- A missing city is allowed and left empty.

## Notes for the Odoo team
- Orders and invoices import as **draft**. Do not confirm historical orders without a plan: confirming creates deliveries that would change the opening stock again.
- Legacy invoice numbers are kept in `ref`; Odoo assigns its own numbers on posting. No payments are migrated.
- Field sales (source `excel`) have no legacy invoice.
- Opening stock: the import file is made only with `--approve-inventory`. Review `pending_approval/opening_stock_review.csv` first. It covers the original 80 products. After import, apply the inventory adjustment in Odoo.
- Production orders and stock movement history are not in scope.
