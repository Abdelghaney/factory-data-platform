# Data Dictionary (Silver)

Generated from the published `migration_db.silver` tables. Keys are `(source_system, first column)`; stock_count uses `(source_system, count_date, product_id)`. Statistics cover active rows.

## Technical columns (every table)

| Column | Meaning |
|---|---|
| source_system | NOOL or EXCEL |
| bronze_record_id | Source row in Bronze |
| bronze_batch_id | Ingestion batch |
| dq_run_id | Quality run |
| quality_status | READY or REVIEW |
| review_reasons | Reasons for review |
| is_active | Current row flag |
| changed_at | Last change time |

## silver.customers
Customers (NOOL, city completed from Excel). Rows: 4,746.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| customer_id | text | no | Customer code | 0 | 4,746 |  |
| customer_name | text | no | Customer name | 0 | 675 |  |
| customer_type | text | no | Customer segment | 0 | 4 | Corporate, E-commerce, Retail, Wholesale |
| raw_city | text | yes | City as written in the source | 12 | 52 |  |
| city | text | yes | Standardised city | 22 | 11 | Alexandria, Assiut, Beni Suef, Cairo, Gharbia, Giza, Hurghada, Ismailia, Mansoura, Port Said, Tanta |
| city_source | text | no | Where the city came from: NOOL, EXCEL, PENDING | 0 | 3 | EXCEL, NOOL, PENDING |
| city_update_record_id | bigint | yes | Bronze row of the Excel update used | 4,734 | 12 | 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12 |

## silver.suppliers
Suppliers. Rows: 109.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| supplier_id | text | no | Supplier code | 0 | 109 |  |
| supplier_name | text | no | Supplier name | 0 | 90 |  |

## silver.materials
Raw materials. Rows: 60.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| material_id | text | no | Material code | 0 | 60 |  |
| material_name | text | no | Material name | 0 | 60 |  |
| unit | text | no | Unit of measure | 0 | 3 | kg, meter, piece |

## silver.products
Finished products (SKU). Rows: 423.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| product_id | text | no | Product (SKU) code | 0 | 423 |  |
| product_name | text | no | Product model name | 0 | 348 |  |
| color | text | no | Colour | 0 | 5 | Black, Grey, Navy, Red, White |
| size | text | no | Size | 0 | 5 | L, M, S, XL, XXL |
| standard_cost | numeric | no | Unit cost, EGP | 0 | 343 | 90.01 .. 270.00 |
| selling_price | numeric | no | Unit sales price, EGP | 0 | 346 | 150.89 .. 31089.00 |

## silver.purchase_orders
Purchase order headers. Rows: 16,985.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| purchase_order_id | text | no | Purchase order number | 0 | 16,985 |  |
| order_date | date | no | Order date | 0 | 365 | 2025-01-01 .. 2025-12-31 |
| supplier_id | text | no | Supplier code | 0 | 109 |  |
| source_order_id | text | yes | Order code in the textile catalogue | 730 | 16,255 |  |

## silver.purchase_lines
Purchase order lines. Rows: 33,970.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| purchase_line_id | text | no | Purchase line number | 0 | 33,970 |  |
| purchase_order_id | text | no | Purchase order number | 0 | 16,985 |  |
| material_id | text | no | Material code | 0 | 60 |  |
| quantity | bigint | no | Quantity | 0 | 570 | 30 .. 599 |
| unit_cost_egp | numeric | no | Purchase unit price, EGP | 0 | 5,509 | 0.97 .. 225.00 |
| source_line_id | text | yes | Line code in the textile catalogue | 1,460 | 32,510 |  |

## silver.sales_orders
Sales order headers. Rows: 8,843.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| sales_order_id | text | no | Sales order number | 0 | 8,843 |  |
| order_date | date | no | Order date | 0 | 365 | 2025-01-01 .. 2025-12-31 |
| customer_id | text | no | Customer code | 0 | 300 |  |
| status | text | no | Order status | 0 | 1 | DONE |

## silver.sales_lines
Sales order lines. Rows: 17,764.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| sales_line_id | text | no | Sales line number | 0 | 17,764 |  |
| sales_order_id | text | no | Sales order number | 0 | 8,843 |  |
| product_id | text | no | Product (SKU) code | 0 | 80 |  |
| quantity | bigint | no | Quantity | 0 | 10 | 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 |
| unit_price_egp | numeric | no | Sales unit price, EGP | 0 | 5 | 230.00, 350.00, 420.00, 480.00, 540.00 |
| line_total_egp | numeric | no | Line amount before tax, EGP | 0 | 46 | 230.00 .. 5400.00 |

## silver.invoices
Invoice headers. Rows: 8,843.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| invoice_id | text | no | Invoice number | 0 | 8,843 |  |
| sales_order_id | text | no | Sales order number | 0 | 8,843 |  |
| invoice_date | date | no | Invoice date | 0 | 365 | 2025-01-01 .. 2025-12-31 |
| subtotal_egp | numeric | no | Amount before VAT, EGP | 0 | 982 | 230.00 .. 15600.00 |
| vat_amount_egp | numeric | no | VAT amount, EGP | 0 | 982 | 32.20 .. 2184.00 |
| total_egp | numeric | no | Amount including VAT, EGP | 0 | 982 | 262.20 .. 17784.00 |

## silver.production_orders
Production orders. Rows: 2,229.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| production_order_id | text | no | Production order number | 0 | 2,229 |  |
| production_date | date | no | Production date | 0 | 365 | 2025-01-01 .. 2025-12-31 |
| product_id | text | no | Product (SKU) code | 0 | 80 |  |
| produced_qty | bigint | no | Good quantity produced | 0 | 26 | 36 .. 100 |
| rejected_qty | bigint | no | Rejected quantity | 0 | 6 | 0, 1, 2, 3, 4, 5 |

## silver.inventory_movements
Stock movements of finished goods. Rows: 20,073.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| movement_id | text | no | Movement number | 0 | 20,073 |  |
| movement_date | date | no | Movement date | 0 | 365 | 2025-01-01 .. 2025-12-31 |
| product_id | text | no | Product (SKU) code | 0 | 80 |  |
| movement_type | text | no | OPEN, MAKE or SALE | 0 | 3 | MAKE, OPEN, SALE |
| quantity_change | bigint | no | Signed quantity | 0 | 37 | -10 .. 220 |
| reference_id | text | yes | Production or sales order number (empty for OPEN) | 80 | 8,843 |  |

## silver.customer_updates
Approved city updates (Excel). Rows: 12.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| customer_id | text | no | Customer code | 0 | 12 | C0025, C0050, C0075, C0100, C0125, C0150, C0175, C0200, C0225, C0250, C0275, C0300 |
| city | text | no | Standardised city | 0 | 2 | Cairo, Tanta |
| approved_on | date | no | Approval date of the update | 0 | 1 | 2025-12-31 |

## silver.field_sales
Sales representatives tickets (Excel). Rows: 195.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| ticket | text | no | Representative ticket number | 0 | 195 |  |
| legacy_order_id | text | yes | NOOL order number when the ticket repeats one | 195 | 0 |  |
| sale_date | date | no | Sale date | 0 | 28 | 2025-12-01 .. 2025-12-28 |
| customer_id | text | no | Customer code | 0 | 195 |  |
| product_id | text | no | Product (SKU) code | 0 | 80 |  |
| qty | bigint | no | Quantity | 0 | 7 | 1, 2, 3, 4, 5, 6, 7 |
| price_egp | numeric | no | Unit price, EGP | 0 | 5 | 230.00, 350.00, 420.00, 480.00, 540.00 |

## silver.stock_count
Physical stock count (Excel). Rows: 80.

| Column | Type | Nullable | Description | Empty | Distinct | Values / range |
|---|---|---|---|---|---|---|
| count_date | date | no | Count date | 0 | 1 | 2025-12-31 |
| product_id | text | no | Product (SKU) code | 0 | 80 |  |
| physical_qty | bigint | no | Counted quantity | 0 | 75 | 52 .. 996 |
