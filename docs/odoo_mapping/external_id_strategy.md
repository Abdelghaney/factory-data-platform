# External ID Strategy

## Rules
1. Format: `<namespace>.<entity>_<source key>`. Namespace `nool` for the application database, `nool_excel` for field sales spreadsheets.
2. Use the source key exactly (keep case and leading zeros): `C0001`, `S01`, `P001`.
3. Deterministic: built from the source key only. No row numbers, UUIDs, names or load dates. Re-importing the same file updates records instead of duplicating them.
4. No spaces in an ID. Do not use a prefix equal to an installed Odoo module name: Odoo 19 rejects the import. `nool` and `nool_excel` are not modules.
5. Relations are always given as `<field>/id` with the External ID, never by name (286 customer names and 18 supplier names are shared by several codes).
6. Never change an ID after the first import.

## Catalogue
| Entity | Odoo model | Pattern | Example |
|---|---|---|---|
| Customer | res.partner | `nool.customer_<customer_id>` | nool.customer_C0001 |
| Supplier | res.partner | `nool.supplier_<supplier_id>` | nool.supplier_SUP001 |
| Partner tag | res.partner.category | `nool.partner_tag_<type>` | nool.partner_tag_retail |
| Product category | product.category | `nool.categ_<name>` | nool.categ_raw_material |
| Finished product | product.product | `nool.product_<product_id>` | nool.product_P001 |
| Raw material | product.product | `nool.material_<material_id>` | nool.material_M01 |
| Purchase order / line | purchase.order(.line) | `nool.po_<id>` / `nool.po_line_<id>` | nool.po_15 |
| Sales order / line | sale.order(.line) | `nool.so_<id>` / `nool.so_line_<id>` | nool.so_8843 |
| Invoice / line | account.move(.line) | `nool.invoice_<id>` / `nool.invoice_line_<sales_line_id>` | nool.invoice_1 |
| Field sale / line | sale.order(.line) | `nool_excel.sale_<ticket>` / `nool_excel.sale_line_<ticket>` | nool_excel.sale_OUT-1 |

Supplier, customer, product and material codes share no namespace because the entity name is part of the ID.

## Existing Odoo records (not created by us)
| Record | External ID |
|---|---|
| Egypt | `base.eg` |
| Governorates | `base.state_eg_*` |
| Units / kg / m | `uom.product_uom_unit` / `uom.product_uom_kgm` / `uom.product_uom_meter` |
| Stock location | `stock.stock_location_stock` |
| Sales VAT 14% | `account.<company id>_eg_standard_sale_14` (company id is usually 1; check after installing l10n_eg) |

## Keys must stay stable
The source keys come from legacy_db sequences. Rebuilding the legacy database from different input files could give a purchase order a different number. Freeze one snapshot before the first import.
