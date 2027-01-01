# Data Validation Rules

Severity: **BLOCK** = the file is not exported. **HOLD** = the record and its dependants are excluded and logged. **WARN** = exported and reported.

## General
| ID | Rule | Severity |
|---|---|---|
| V-G1 | Only `is_active = true` rows of the latest successful Silver publication | BLOCK |
| V-G2 | Mandatory fields are not null or blank | HOLD |
| V-G3 | External ID is unique in the file and matches `^(nool|nool_excel)\.[A-Za-z0-9_-]+$` | BLOCK |
| V-G4 | Every `/id` reference exists in an earlier file or is a known Odoo record | BLOCK |
| V-G5 | Dates are valid ISO and within 2025-01-01..2025-12-31 (cutoff) | HOLD |
| V-G6 | CSV is UTF-8, comma separated, dot as decimal separator, no thousands separator | BLOCK |
| V-G7 | A document is exported complete: header and all lines, or nothing | HOLD |

## Per entity
| ID | Entity | Rule | Severity | Today |
|---|---|---|---|---|
| V-C1 | customers | customer_type in Retail, Wholesale, Corporate, E-commerce | HOLD | 0 failing |
| V-C2 | customers | city empty (REVIEW) | WARN | 22 |
| V-C3 | customers / suppliers | name shared by several codes | WARN | 286 / 18 names |
| V-M1 | materials | unit in kg, piece, meter | HOLD | 0 |
| V-P1 | products | standard_cost > 0 and selling_price >= standard_cost | HOLD | 0 |
| V-P2 | products | selling_price <= 5 x standard_cost (proposed outlier limit) | HOLD | 1 (PRD257) |
| V-P3 | products | (product_name, color, size) unique | HOLD | 0 |
| V-PO1 | purchase | order has at least one line; quantity > 0; unit cost > 0 | HOLD | 0 |
| V-SO1 | sales | line_total = quantity x unit_price | HOLD | 0 |
| V-SO2 | sales | order has at least one line | HOLD | 0 |
| V-I1 | invoices | subtotal = sum of order lines | HOLD | 0 |
| V-I2 | invoices | vat = round(subtotal x 0.14, 2) and total = subtotal + vat | HOLD | 0 |
| V-I3 | invoices | one invoice per sales order | HOLD | 0 |
| V-S1 | stock | physical count differs from book quantity | WARN, needs approval | 8 products |

## Missing or invalid data
| Case | Handling |
|---|---|
| Missing city | import with empty city and state; list in the handover report |
| Missing source_order_id / source_line_id | normal for NOOL purchases |
| Missing mandatory value or reference | HOLD and log in audit; fix at source, rerun Bronze -> quality -> Silver |
| Rows already rejected before Silver | 5 field sales with unknown customer, 1 customer update with unknown customer; 10 duplicate and 30 overlapping tickets are excluded on purpose |

No value is invented to fill a gap.

## Reconciliation targets (full dataset, publication of the committed data)
| Check | Expected |
|---|---|
| Customers / suppliers | 4,746 / 109 |
| Materials / products | 60 / 423 (1 held by V-P2 until fixed) |
| Purchase orders / lines | NOOL 730 / 1,460, amount 8,356,344.00; textile 16,255 / 32,510, amount 364,120,905.40 |
| Sales orders / lines | 8,843 / 17,764, untaxed 39,927,950.00 |
| Invoices | 8,843, untaxed 39,927,950.00, VAT 5,589,913.00, total 45,517,863.00 |
| Field sales | 195, 305,890.00 |
| Stock at 2025-12-31 | physical 27,370; book 27,366 (80 products) |

PRD257 is not sold in any sales line; holding it does not change sales totals. Check that no purchase or stock row refers to it.
