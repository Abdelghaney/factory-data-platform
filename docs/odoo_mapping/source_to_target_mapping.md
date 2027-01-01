# Source-to-Target Mapping

Source: `migration_db.silver`, rows with `is_active = true` and `source_system` as noted. Target: Odoo 19.0.
`M` = mandatory for this migration. XID = External ID (see external_id_strategy.md).

## Technical columns (all Silver tables)
`source_system, bronze_record_id, bronze_batch_id, dq_run_id, quality_status, review_reasons, is_active, changed_at` are **not imported**. They are used for filtering (`is_active`, `source_system`) and audit.

## 1. silver.customers -> res.partner
| Source | Target field | Type | M | Transformation |
|---|---|---|---|---|
| customer_id | id | XID | Y | `nool.customer_<customer_id>` |
| customer_id | ref | char | Y | as is |
| customer_name | name | char | Y | trim. Duplicated names are different customers, never merge or match by name |
| customer_type | category_id/id | many2many | Y | `nool.partner_tag_retail / wholesale / corporate / ecommerce` |
| city | city | char | N | as is; empty for the 22 REVIEW rows |
| city | state_id/id | many2one | N | governorate table below; empty when city is empty |
| raw_city | - | - | - | not imported; kept for review |
| city_source, city_update_record_id | - | - | - | not imported (lineage) |
| (constant) | country_id/id | many2one | Y | `base.eg` |
| (constant) | company_type | selection | Y | `company` (D7) |
| (constant) | customer_rank | integer | Y | `1` |

### City to governorate
| city | state_id/id | city | state_id/id |
|---|---|---|---|
| Cairo | base.state_eg_c | Port Said | base.state_eg_pts |
| Giza | base.state_eg_gz | Assiut | base.state_eg_ast |
| Alexandria | base.state_eg_alx | Hurghada (Red Sea) | base.state_eg_ba |
| Mansoura (Dakahlia) | base.state_eg_dk | Tanta (Gharbia) | base.state_eg_gh |
| Ismailia | base.state_eg_is | Beni Suef | base.state_eg_bns |
| Gharbia (a governorate, not a city) | base.state_eg_gh | | |

## 2. silver.suppliers -> res.partner
| Source | Target field | Type | M | Transformation |
|---|---|---|---|---|
| supplier_id | id | XID | Y | `nool.supplier_<supplier_id>` |
| supplier_id | ref | char | Y | as is |
| supplier_name | name | char | Y | trim; do not merge duplicated names |
| (constant) | company_type / supplier_rank | | Y | `company` / `1` |

## 3. silver.materials -> product.product
| Source | Target field | Type | M | Transformation |
|---|---|---|---|---|
| material_id | id | XID | Y | `nool.material_<material_id>` |
| material_id | default_code | char | Y | as is |
| material_name | name | char | Y | trim |
| unit | uom_id/id | many2one | Y | kg -> `uom.product_uom_kgm`, piece -> `uom.product_uom_unit`, meter -> `uom.product_uom_meter` |
| (constant) | type / is_storable | | Y | `consu` (Goods) / `True` |
| (constant) | categ_id/id | many2one | Y | `nool.categ_raw_material` |
| (constant) | purchase_ok / sale_ok | boolean | Y | `True` / `False` |
| (constant) | taxes_id/id, supplier_taxes_id/id | | N | empty (D8) |

## 4. silver.products -> product.product
One record per SKU (no Odoo attributes/variants): simpler import, and (name, color, size) is unique.
| Source | Target field | Type | M | Transformation |
|---|---|---|---|---|
| product_id | id | XID | Y | `nool.product_<product_id>` |
| product_id | default_code | char | Y | as is |
| product_name, color, size | name | char | Y | `<product_name> (<color>, <size>)` |
| standard_cost | standard_price | float(2) | Y | as is, > 0 |
| selling_price | list_price | float(2) | Y | as is; must pass rule V-P2 |
| (constant) | type / is_storable | | Y | `consu` / `True` |
| (constant) | uom_id/id | many2one | Y | `uom.product_uom_unit` |
| (constant) | categ_id/id | many2one | Y | `nool.categ_finished_goods` |
| (constant) | sale_ok / purchase_ok | boolean | Y | `True` / `False` |
| (constant) | taxes_id/id | many2many | Y | Egypt sales VAT 14% (external_id_strategy.md) |
| (constant) | supplier_taxes_id/id | many2many | N | empty (D8) |

## 5. silver.purchase_orders + purchase_lines -> purchase.order (order_line)
| Source | Target field | M | Transformation |
|---|---|---|---|
| purchase_order_id | id | Y | `nool.po_<purchase_order_id>` |
| purchase_order_id | name | Y | `PO-NOOL-<id padded to 6>` |
| source_order_id | partner_ref | N | as is; non-null = textile scenario (D4) |
| supplier_id | partner_id/id | Y | supplier XID |
| order_date | date_order | Y | `YYYY-MM-DD 12:00:00` |
| purchase_line_id | order_line/id | Y | `nool.po_line_<purchase_line_id>` |
| purchase_lines.purchase_order_id | (parent row) | Y | groups lines under the order |
| material_id | order_line/product_id/id | Y | material XID |
| quantity | order_line/product_qty | Y | integer > 0 |
| unit_cost_egp | order_line/price_unit | Y | 2 decimals |
| source_line_id | - | - | not imported; lineage |
| (constant) | order_line/tax_ids/id | N | include the column, leave empty (D8) |

## 6. silver.sales_orders + sales_lines -> sale.order (order_line)
| Source | Target field | M | Transformation |
|---|---|---|---|
| sales_order_id | id | Y | `nool.so_<sales_order_id>` |
| sales_order_id | name | Y | `SO-NOOL-<id padded to 6>` |
| customer_id | partner_id/id | Y | customer XID |
| order_date | date_order | Y | `YYYY-MM-DD 12:00:00` |
| status (`DONE`) | - | - | `state` is read-only on import; record arrives as quotation (D2) |
| sales_line_id | order_line/id | Y | `nool.so_line_<sales_line_id>` |
| sales_lines.sales_order_id | (parent row) | Y | grouping |
| product_id | order_line/product_id/id | Y | product XID |
| quantity | order_line/product_uom_qty | Y | integer > 0 |
| unit_price_egp | order_line/price_unit | Y | historical price, never recomputed from the product |
| line_total_egp | - | - | computed by Odoo; used in reconciliation |
| (constant) | order_line/tax_ids/id | Y | sales VAT 14% |

## 7. silver.invoices (+ sales_lines) -> account.move (invoice_line_ids)
Silver has no invoice lines table. Lines are derived from `sales_lines` joined on `sales_order_id`.
| Source | Target field | M | Transformation |
|---|---|---|---|
| invoice_id | id | Y | `nool.invoice_<invoice_id>` |
| invoice_id | ref | Y | `INV-NOOL-<id padded to 6>` |
| sales_order_id | invoice_origin | N | `SO-NOOL-...` if the field is offered by the import screen (it is read-only in the model); otherwise append to `ref` |
| sales_orders.customer_id | partner_id/id | Y | customer XID |
| invoice_date | invoice_date | Y | `YYYY-MM-DD` |
| (constant) | move_type | Y | `out_invoice` |
| (config) | journal_id | Y | Customer Invoices journal |
| sales_line_id | invoice_line_ids/id | Y | `nool.invoice_line_<sales_line_id>` |
| sales_lines.product_id | invoice_line_ids/product_id/id | Y | product XID |
| sales_lines.quantity | invoice_line_ids/quantity | Y | |
| sales_lines.unit_price_egp | invoice_line_ids/price_unit | Y | |
| (constant) | invoice_line_ids/tax_ids/id | Y | sales VAT 14% |
| (config) | invoice_line_ids/account_id | Y* | template marks it required; confirm in the test import whether the product category default is enough |
| subtotal_egp, vat_amount_egp, total_egp | - | - | computed by Odoo; reconciliation only |

Invoices imported this way are not linked to the sale order's "Invoiced" status.

## 8. silver.field_sales -> sale.order (pending D5)
| Source | Target field | Transformation |
|---|---|---|
| ticket | id, name, client_order_ref | `nool_excel.sale_<ticket>`, `FS-<ticket>`, ticket |
| sale_date | date_order | `YYYY-MM-DD 12:00:00` |
| customer_id | partner_id/id | customer XID |
| product_id | order_line/product_id/id | product XID (one line per ticket) |
| (ticket) | order_line/id | `nool_excel.sale_line_<ticket>` |
| qty | order_line/product_uom_qty | |
| price_egp | order_line/price_unit | tax treatment to confirm (D5) |
| legacy_order_id | - | overlapping tickets are already excluded in Silver |

## 9. Opening balance -> stock.quant (after approval, D3)
| Source | Target field | Transformation |
|---|---|---|
| stock_count.product_id | product_id/id | product XID |
| stock_count.physical_qty | inventory_quantity | counted quantity at 2025-12-31 (or book quantity from inventory_movements) |
| (constant) | location_id/id | `stock.stock_location_stock` |
| stock_count.count_date | - | set as the adjustment's accounting date if required |

Apply the adjustment in Odoo after checking it. Only the 80 `P###` products have stock.

## 10. Tables not imported
| Table | Columns | Reason |
|---|---|---|
| production_orders | production_order_id, production_date, product_id, produced_qty, rejected_qty | no BoM; kept for the warehouse (D9) |
| inventory_movements | movement_id, movement_date, product_id, movement_type, quantity_change, reference_id | used only to compute book stock (D9) |
| customer_updates | customer_id, city, approved_on | already applied to silver.customers |
