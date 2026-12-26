"""
Data profiling for the textile factory data. It only reads the data, nothing is changed.

  pip install pandas openpyxl
  python profile_textile_data.py                 # reads .\textile_parts
  python profile_textile_data.py other_folder

Output: profiling_report.xlsx
  Summary, Columns, Issues, Values : column profiling of the CSV tables
  Checks                           : cross-field rules, invoices vs sales lines, phone format
  Legacy, Legacy_Columns           : profiling of legacy_factory_files.xlsx
"""
import sys
from pathlib import Path

import pandas as pd

root = Path(sys.argv[1] if len(sys.argv) > 1 else "textile_parts")
if not list(root.glob("*/csv/*.csv")):
    sys.exit(f"No CSV files found in '{root}'. Run this from the folder that contains it.")

MISSING = ["", "NULL", "N/A", "-"]
PRIMARY = {
    "suppliers": "supplier_id", "customers": "customer_id", "materials": "material_id",
    "products": "product_id", "dpp_product_data": "product_id",
    "purchase_orders": "purchase_order_id", "purchase_lines": "purchase_line_id",
    "production_orders": "manufacturing_order_id", "sales_orders": "sales_order_id",
    "sales_lines": "sales_line_id", "invoices": "invoice_id", "inventory_movements": "movement_id"}
FOREIGN = {  # column -> tables that must contain the value
    "materials": {"default_supplier_id": ["suppliers"]},
    "dpp_product_data": {"product_id": ["products"]},
    "purchase_orders": {"supplier_id": ["suppliers"]},
    "purchase_lines": {"purchase_order_id": ["purchase_orders"], "material_id": ["materials"]},
    "production_orders": {"product_id": ["products"]},
    "sales_orders": {"customer_id": ["customers"]},
    "sales_lines": {"sales_order_id": ["sales_orders"], "product_id": ["products"]},
    "invoices": {"sales_order_id": ["sales_orders"], "customer_id": ["customers"]},
    "inventory_movements": {"item_id": ["materials", "products"],
                            "source_document_id": ["purchase_orders", "production_orders", "sales_orders"]}}
NUMERIC = {"unit_cost_egp", "standard_cost", "selling_price", "estimated_co2e_kg_per_unit",
           "estimated_water_liters_per_unit", "quantity", "line_total_egp", "planned_qty", "produced_qty",
           "rejected_qty", "workers_count", "energy_kwh", "quantity_change", "unit_price_egp",
           "subtotal_egp", "demo_vat_rate_pct", "vat_amount_egp", "total_egp",
           "Qty", "Unit Price", "Total"}
CATEGORY = {"city", "customer_type", "unit", "category", "color", "size", "currency", "status",
            "movement_type", "fiber_origin_country", "fiber_composition", "material_claim",
            "care_instructions", "data_quality_note", "Customer City"}


def load(table):
    files = sorted(root.glob(f"*/csv/{table}.csv"))
    return pd.concat((pd.read_csv(f, dtype=str, keep_default_na=False, encoding="utf-8-sig")
                      for f in files), ignore_index=True)


keys = {}       # valid IDs of every table, filled in order (parents come first)
summary, columns, issues, values = [], [], [], []


def issue(table, column, check, count, total, examples):
    if count:
        issues.append({"table": table, "column": column, "issue": check, "count": int(count),
                       "percent": round(100 * count / total, 2),
                       "examples": " | ".join(repr(x) for x in pd.unique(examples)[:5])})


def profile_columns(table, df):
    """Fills the columns / issues / values lists and returns the number of missing cells."""
    n = len(df)
    missing_cells = 0

    for col in df.columns:
        s = df[col]
        miss = s.str.strip().isin(MISSING)
        v = s[~miss]
        missing_cells += int(miss.sum())
        info = {"table": table, "column": col, "rows": n, "missing": int(miss.sum()),
                "missing_percent": round(100 * miss.mean(), 2), "distinct": v.nunique()}
        issue(table, col, "missing", miss.sum(), n, s[miss])

        spaces = v.str.contains(r"^\s|\s$|\s{2,}", regex=True)
        issue(table, col, "extra spaces", spaces.sum(), n, v[spaces])

        if col in NUMERIC:
            num = pd.to_numeric(v, errors="coerce")
            bad = num.isna()
            issue(table, col, "not a number", bad.sum(), n, v[bad])
            num = num.dropna()
            if col == "quantity_change":  # deliveries and rejects are negative on purpose
                kind = df.loc[num.index, "movement_type"].str.strip().str.lower()
                wrong = (kind.isin(["receipt", "production output"]) & (num < 0)) | \
                        (kind.isin(["delivery", "production reject"]) & (num > 0))
                issue(table, col, "wrong sign for movement type", wrong.sum(), n, v[num.index][wrong])
            else:
                issue(table, col, "negative", (num < 0).sum(), n, v[num.index][num < 0])
            issue(table, col, "zero", (num == 0).sum(), n, v[num.index][num == 0])
            size = num.abs()
            q1, q3 = size.quantile([0.25, 0.75])
            high = size > q3 + 3 * (q3 - q1) if q3 > q1 else size > q3 * 10
            issue(table, col, "outlier (too large)", high.sum(), n, v[num.index][high])
            info.update(min=num.min(), median=num.median(), max=num.max())
        elif col.lower().endswith("date"):
            iso = v.str.fullmatch(r"\d{4}-\d{2}-\d{2}")
            d = pd.to_datetime(v.where(iso), format="%Y-%m-%d", errors="coerce")
            issue(table, col, "different date format", (~iso).sum(), n, v[~iso])
            impossible = iso & d.isna()
            issue(table, col, "impossible date", impossible.sum(), n, v[impossible])
            outside = d.notna() & (d.dt.year != 2025)
            issue(table, col, "date outside 2025", outside.sum(), n, v[outside])
            good = d[d.dt.year == 2025]
            if len(good):
                info.update(min=str(good.min().date()), max=str(good.max().date()))
        elif col in CATEGORY:
            freq = v.value_counts()
            usual = freq[freq >= max(1, 0.01 * len(v))].index
            odd = ~v.isin(usual)
            issue(table, col, "unusual spelling / category", odd.sum(), n, v[odd])
            values.extend({"table": table, "column": col, "value": k, "count": int(c)}
                       for k, c in freq.head(20).items())

        parents = FOREIGN.get(table, {}).get(col)
        if parents:
            valid = set().union(*(keys[t] for t in parents))
            orphan = ~v.isin(valid)
            issue(table, col, f"orphan key (not in {'/'.join(parents)})", orphan.sum(), n, v[orphan])
        columns.append(info)
    return missing_cells


for table, pk in PRIMARY.items():
    print(f"profiling {table} ...", flush=True)
    df = load(table)
    n = len(df)
    exact = int(df.duplicated().sum())
    same_id = int(df[pk].duplicated().sum())

    missing_cells = profile_columns(table, df)

    keys[table] = set(df[pk])
    summary.append({"table": table, "rows": n, "columns": df.shape[1], "missing_cells": missing_cells,
                    "missing_percent": round(100 * missing_cells / df.size, 2),
                    "exact_duplicate_rows": exact, "duplicate_ids": same_id,
                    "same_id_different_data": same_id - exact})
    del df

# ---------------- cross-field checks (read-only) ----------------
checks = []


def num(s):
    return pd.to_numeric(s.str.strip(), errors="coerce")


def check(table, rule, bad, tested, note=""):
    checks.append({"table": table, "rule": rule, "rows_tested": int(tested), "rows_failing": int(bad),
                   "percent": round(100 * bad / tested, 2) if tested else 0, "note": note})


def compare(table, rule, left, right, tolerance=0.02):
    both = left.notna() & right.notna()
    check(table, rule, ((left - right).abs()[both] > tolerance).sum(), both.sum())


def not_greater(table, rule, small, big):
    both = small.notna() & big.notna()
    check(table, rule, (small[both] > big[both]).sum(), both.sum())


print("cross-field checks ...", flush=True)
for table, price in [("sales_lines", "unit_price_egp"), ("purchase_lines", "unit_cost_egp")]:
    d = load(table)
    compare(table, f"quantity x {price} = line_total_egp", num(d.quantity) * num(d[price]), num(d.line_total_egp))

inv = load("invoices")
sub, vat, total = num(inv.subtotal_egp), num(inv.vat_amount_egp), num(inv.total_egp)
compare("invoices", "subtotal + vat = total", sub + vat, total)
compare("invoices", "subtotal x vat rate = vat", sub * num(inv.demo_vat_rate_pct) / 100, vat)

d = load("production_orders")
not_greater("production_orders", "rejected_qty <= produced_qty", num(d.rejected_qty), num(d.produced_qty))
not_greater("production_orders", "produced_qty <= planned_qty", num(d.produced_qty), num(d.planned_qty))
d = load("products")
not_greater("products", "selling_price >= standard_cost", num(d.standard_cost), num(d.selling_price))

# invoice subtotal against the sum of its sales lines (only orders whose lines all have a usable total)
lines = load("sales_lines").drop_duplicates("sales_line_id")
amount = num(lines.line_total_egp)
usable = amount.between(1, 100_000)
order = lines.sales_order_id.str.strip()
broken = set(order[~usable])
sums = amount[usable].groupby(order[usable]).sum()
inv = inv.drop_duplicates("invoice_id")
order = inv.sales_order_id.str.strip()
sub = num(inv.subtotal_egp).where(lambda x: x.between(1, 1_000_000))
ok = sub.notna() & order.isin(sums.index) & ~order.isin(broken)
bad = (sub[ok] - order[ok].map(sums)).abs() > 0.05
check("invoices", "subtotal = sum of its sales lines", bad.sum(), ok.sum(),
      "a line with a broken or missing order ID also makes its invoice fail")

phone = load("suppliers").phone
filled = ~phone.str.strip().isin(MISSING)
wrong = filled & ~phone.str.fullmatch(r"010\d{8}")
check("suppliers", "phone = 11 digits starting with 010", wrong.sum(), filled.sum(),
      " | ".join(repr(x) for x in phone[wrong].unique()[:5]))

# ---------------- legacy workbook ----------------
legacy_rows, legacy_columns = [], []
legacy_file = root / "legacy_factory_files.xlsx"
if legacy_file.exists():
    print("profiling legacy workbook ...", flush=True)
    before = len(columns), len(issues), len(values)
    for sheet, d in pd.read_excel(legacy_file, sheet_name=None, dtype=str, keep_default_na=False).items():
        name = f"legacy_{sheet}"
        profile_columns(name, d)
        issue(name, "(row)", "exact duplicate row", d.duplicated().sum(), len(d), d[d.duplicated()].iloc[:, 0])
        if {"Qty", "Unit Price", "Total"} <= set(d.columns):
            left, right = num(d["Qty"]) * num(d["Unit Price"]), num(d["Total"])
            both = left.notna() & right.notna()
            wrong = both & ((left - right).abs() > 0.02)
            issue(name, "Total", "Qty x Unit Price does not match Total", wrong.sum(), len(d), d["Total"][wrong])
    legacy_columns = columns[before[0]:]
    legacy_rows = issues[before[1]:]
    del columns[before[0]:], issues[before[1]:], values[before[2]:]
else:
    print("legacy_factory_files.xlsx not found, skipped")

with pd.ExcelWriter("profiling_report.xlsx", engine="openpyxl") as w:
    for name, rows in [("Summary", summary), ("Columns", columns), ("Issues", issues), ("Values", values),
                       ("Checks", checks), ("Legacy", legacy_rows), ("Legacy_Columns", legacy_columns)]:
        pd.DataFrame(rows).to_excel(w, sheet_name=name, index=False)
        ws = w.sheets[name]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cells in ws.columns:
            width = max(len(str(c.value or "")) for c in cells)
            ws.column_dimensions[cells[0].column_letter].width = min(width + 3, 60)

print("\n", pd.DataFrame(summary).to_string(index=False))
print("\n", pd.DataFrame(checks).to_string(index=False))
print("\nDone -> profiling_report.xlsx")
