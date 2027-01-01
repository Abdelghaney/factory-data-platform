# Import Dependency Diagram

```mermaid
flowchart TD
    S0["0. Setup: modules, company, EGP, l10n_eg, UoM enabled"]
    S1["1. Partner tags + product categories"]
    C["2a. Customers (4,746)"]
    V["2b. Suppliers (109)"]
    M["3a. Materials (60)"]
    P["3b. Products (423)"]
    PO["4a. Purchase orders + lines (16,985 / 33,970)"]
    SO["4b. Sales orders + lines (8,843 / 17,764)"]
    FS["4c. Field sales (195)"]
    INV["5. Invoices + lines (8,843 / 17,764)"]
    ST["6. Opening balance (80 products)"]

    S0 --> S1
    S1 --> C
    S0 --> V
    S1 --> M
    S1 --> P
    V --> PO
    M --> PO
    C --> SO
    P --> SO
    C --> FS
    P --> FS
    SO --> INV
    P --> ST
    INV -. "approval" .-> ST
```

## Order
| Step | File | Model | Depends on |
|---|---|---|---|
| 1 | 01_partner_tags.csv | res.partner.category | setup |
| 2 | 02_product_categories.csv | product.category | setup |
| 3 | 03_customers.csv | res.partner | 1 |
| 4 | 04_suppliers.csv | res.partner | setup |
| 5 | 05_materials.csv | product.product | 2 |
| 6 | 06_products.csv | product.product | 2 |
| 7 | 07_purchase_orders.csv | purchase.order | 4, 5 |
| 8 | 08_sales_orders.csv | sale.order | 3, 6 |
| 9 | 09_field_sales.csv | sale.order | 3, 6, decision D5 |
| 10 | 10_invoices.csv | account.move | 3, 6 (business order: after 8) |
| 11 | 11_opening_stock.csv | stock.quant | 6, approval D3 |

## Notes
- Header and lines go in the same file: the order columns on the first row, following lines leave them empty.
- Split large files into batches (for example 1,000 orders), never splitting one order.
- Run **Test** in the import screen before every import.
- Settings needed first: Units of Measure enabled, Egypt fiscal localization, currency EGP.
- The dotted arrow is a process gate, not a data dependency.
