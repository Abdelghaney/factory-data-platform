"""Build an isolated, versioned NOOL simulation release from the engineering handover."""
import csv
import hashlib
import io
import json
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from config.paths import ROOT_DIR
from migration.odoo import approvals

SOURCE = ROOT_DIR / "data/odoo_export"
POLICY = dict(version="NOOL-SIM-2025-v1", decision="D8", status="APPROVED_FOR_SIMULATION_ONLY",
              authority="Project owner simulation request", real_import=False,
              sales_vat_percent=14, purchase_vat_percent=None, purchase_basis="NET_ONLY_UNKNOWN_TAX",
              sales_tax="sim.vat_sale_14", purchase_tax="sim.purchase_unknown",
              journal="sim.sales_journal", income="sim.sales_income", currency="EGP",
              history="draft", cutover="2026-01-01")
tables = {}
rows = defaultdict(list)


def table(module, name, meaning, fields):
    cols = []
    for field in fields.split("|"):
        key, kind, desc = field.split(" ", 2)
        cols.append((key, kind, desc))
    tables[name] = (module, meaning, cols)


ID = "id pk المعرّف الخارجي الثابت من الملف أو من إعدادات المحاكاة"
NAME = "|name t الاسم المعروض"
PARTNER = "|partner_id res_partner كود العميل أو المورد من partner_id/id"
PRODUCT = "|product_id product_product كود الصنف من product_id/id"
STATE = "|state t حالة المستند، معاملات 2025 تبدأ كمسودة"
TAX = "|tax_id account_tax مرجع سياسة الضريبة حسب نوع العملية"
table("الحسابات", "account_tax", "ضريبة البيع وسياسة الشراء", ID + NAME +
      "|usage t بيع أو شراء|rate_pct n? النسبة المئوية، الفراغ يعني غير محددة")
table("الحسابات", "account_journal", "دفتر يومية المبيعات", ID + NAME + "|code t اختصار الدفتر الافتراضي")
table("الحسابات", "account_account", "حساب الإيراد", ID + NAME + "|account_type t نوع الحساب")
table("جهات الاتصال", "res_partner_category", "تصنيفات العملاء من 01", ID + NAME)
table("جهات الاتصال", "res_partner", "العملاء من 03 والموردون من 04", ID + NAME +
      "|ref t الكود القديم|company_type t نوع الكيان|country_id t كود الدولة الخارجي|city t? المدينة عند توفرها|state_id t? كود المحافظة الخارجي|category_id res_partner_category? تصنيف العميل|customer_rank i 1 للعميل|supplier_rank i 1 للمورد")
table("الأصناف", "product_category", "تصنيفات الخامات والمنتجات من 02", ID + NAME)
table("الأصناف", "product_product", "الخامات من 05 والمنتجات من 06", ID + NAME +
      "|default_code t كود الصنف الأصلي|type t نوع الصنف|is_storable b يخضع لتتبع المخزون|sale_ok b متاح للبيع|purchase_ok b متاح للشراء|uom_id t معرّف وحدة القياس الخارجي|categ_id product_category فئة الصنف|taxes_id account_tax? ضريبة البيع للمنتج|supplier_taxes_id account_tax? سياسة الشراء للخامة|list_price n? سعر البيع بالجنيه|standard_price n? التكلفة المعيارية بالجنيه")
ORDER = ID + NAME + PARTNER + "|date_order ts وقت الطلب حسب التصدير" + STATE
table("المشتريات", "purchase_order", "طلب شراء من 07", ORDER + "|partner_ref t? مرجع المورد إن وجد")
table("المبيعات", "sale_order", "طلبات نول من 08 والمندوبين من 09", ORDER +
      "|client_order_ref t? تذكرة المندوب|source_system t مصدر الطلب حسب ملف التصدير")
PRICE = "|price_unit n سعر الوحدة التاريخي بالجنيه قبل الضريبة" + TAX
table("المشتريات", "purchase_order_line", "بند خامة واحد لكل صف", ID +
      "|order_id purchase_order طلب الشراء الأب" + PRODUCT + "|product_qty n كمية الخامة" + PRICE)
table("المبيعات", "sale_order_line", "بند منتج واحد لكل صف", ID +
      "|order_id sale_order طلب البيع الأب" + PRODUCT + "|product_uom_qty n عدد الوحدات المباعة" + PRICE)
table("الفواتير", "account_move", "رأس فاتورة العميل من 10", ID +
      "|move_type t نوع الفاتورة" + PARTNER + "|invoice_date d تاريخ الفاتورة|ref t مرجع الفاتورة|invoice_origin t اسم أمر البيع في المصدر|sale_id sale_order? ربط تحليلي باسم الطلب المطابق|journal_id account_journal دفتر يومية المحاكاة" + STATE)
table("الفواتير", "account_move_line", "بنود الفواتير من ملف 10", ID +
      "|move_id account_move الفاتورة الأم" + PRODUCT + "|quantity n الكمية المفوترة" + PRICE +
      "|account_id account_account حساب إيراد المحاكاة")
table("المخزون", "stock_location", "مواقع التخزين", ID + NAME)
table("المخزون", "stock_quant", "الرصيد الحالي يبدأ بجرد 31 ديسمبر من 11", ID + PRODUCT +
      "|location_id stock_location موقع التخزين|quantity n الكمية الحالية من inventory_quantity عند البداية|as_of d تاريخ الرصيد")
table("المخزون", "stock_move", "حركات 2026، يبدأ فارغًا", ID + PRODUCT +
      "|date ts وقت الحركة|location_id stock_location موقع المصدر|location_dest_id stock_location موقع الوجهة|quantity n كمية موجبة|state t حالة الحركة|reference t مرجع الشحنة أو الإنتاج|sale_line_id sale_order_line? بند البيع للتسليم|purchase_line_id purchase_order_line? بند الشراء للاستلام")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load():
    profile = approvals.load_profile()
    m = json.loads((SOURCE / "reports/manifest.json").read_text())
    if m["profile"] != profile or m["profile_sha256"] != approvals.PROFILE_HASH or m["status"] != "ENGINEERING_HANDOVER_ONLY":
        raise ValueError("Unexpected handover")
    p = POLICY
    rows["account_tax"] = [(p["sales_tax"], "Sales VAT", "sale", p["sales_vat_percent"]),
                           (p["purchase_tax"], "Unknown purchase VAT", "purchase", None)]
    rows["account_journal"] = [(p["journal"], "Simulation sales", "SIMSALE")]
    rows["account_account"] = [(p["income"], "Simulation revenue", "income")]
    rows["stock_location"] = [("stock.stock_location_stock", "Stock"), ("sim.customer", "Customers"),
                              ("sim.vendor", "Vendors"), ("sim.production", "Production")]
    sales = {}
    groups = set()
    for item in sorted(m["files"], key=lambda x: x["file"]):
        path = Path(item["file"])
        if path.parent.as_posix() not in ("approved", "pending_approval"):
            continue
        if approvals.destination(path.stem) != path.parent.name:
            raise ValueError(path)
        data = (SOURCE / path).read_bytes()
        if sha(data) != item["sha256"]:
            raise ValueError(path)
        group = int(path.name[:2])
        groups.add(group)
        parent = None
        count = 0
        for r in csv.DictReader(io.StringIO(data.decode("utf-8"))):
            count += 1
            xid = r.get("id")
            if group in (1, 2):
                rows["res_partner_category" if group == 1 else "product_category"].append((xid, r["name"]))
            elif group in (3, 4):
                rows["res_partner"].append((xid, r["name"], r["ref"], r["company_type"], r["country_id/id"],
                    r.get("city"), r.get("state_id/id"), r.get("category_id/id"), r.get("customer_rank", 0), r.get("supplier_rank", 0)))
            elif group in (5, 6):
                rows["product_product"].append((xid, r["name"], r["default_code"], r["type"], r["is_storable"],
                    r["sale_ok"], r["purchase_ok"], r["uom_id/id"], r["categ_id/id"], p["sales_tax"] if group == 6 else None,
                    p["purchase_tax"] if group == 5 else None, r.get("list_price"), r.get("standard_price")))
            elif group in (7, 8, 9):
                buy = group == 7
                target = "purchase_order" if buy else "sale_order"
                if xid:
                    parent = xid
                    head = (xid, r["name"], r["partner_id/id"], r["date_order"], "draft")
                    if buy:
                        rows[target].append(head + (r["partner_ref"],))
                    else:
                        if r["name"] in sales:
                            raise ValueError("Ambiguous order name")
                        sales[r["name"]] = xid
                        rows[target].append(head + (r.get("client_order_ref"), "NOOL" if group == 8 else "EXCEL"))
                rows[target + "_line"].append((r["order_line/id"], parent, r["order_line/product_id/id"],
                    r["order_line/product_qty" if buy else "order_line/product_uom_qty"], r["order_line/price_unit"],
                    p["purchase_tax" if buy else "sales_tax"]))
            elif group == 10:
                if xid:
                    parent = xid
                    rows["account_move"].append((xid, r["move_type"], r["partner_id/id"], r["invoice_date"], r["ref"],
                        r["invoice_origin"], sales[r["invoice_origin"]], p["journal"], "draft"))
                rows["account_move_line"].append((r["invoice_line_ids/id"], parent, r["invoice_line_ids/product_id/id"],
                    r["invoice_line_ids/quantity"], r["invoice_line_ids/price_unit"], p["sales_tax"], p["income"]))
            elif group == 11:
                rows["stock_quant"].append(("sim.quant_" + r["product_id/id"], r["product_id/id"],
                    r["location_id/id"], r["inventory_quantity"], profile["cutoff"]))
        if count != item["rows"]:
            raise ValueError(path)
    if groups != set(range(1, 12)):
        raise ValueError("Incomplete handover")
    return m

TYPES = {"pk":"text PRIMARY KEY", "t":"text", "b":"boolean", "i":"integer", "d":"date",
         "ts":"timestamp", "n":"numeric(20,4)"}


def publish(folder, m):
    sql = ["BEGIN;", "CREATE SCHEMA odoo_sim;", "SET LOCAL search_path = odoo_sim;"]
    copy = ["\\set ON_ERROR_STOP on", "\\ir schema.sql"]
    parts = []
    nav = []
    files = {}
    ids = {}
    for name, (module, meaning, cols) in tables.items():
        ids[name] = {r[0] for r in rows[name]}
        if len(ids[name]) != len(rows[name]):
            raise ValueError(name)
        definitions = []
        body = []
        for j, (key, kind, desc) in enumerate(cols):
            k = kind.rstrip("?")
            target = k if k in tables else None
            dtype = TYPES.get(k, "text")
            required = not kind.endswith("?")
            ref = f" REFERENCES {target}(id)" if target else ""
            definitions.append(f"  {key} {dtype}" + (" NOT NULL" if required and k != "pk" else "") + ref)
            sample = ""
            for row in rows[name]:
                val = row[j]
                if val in (None, ""):
                    if required:
                        raise ValueError((name, key))
                elif target and val not in ids[target]:
                    raise ValueError((name, key, val))
                elif not sample:
                    sample = str(val)
            link = f'<a href="#{target}">{target}.id</a>' if target else "—"
            body.append(f'<tr><td dir=ltr>{key}</td><td dir=ltr>{dtype}</td><td>{"مطلوب" if required else "اختياري"}</td><td>{desc}</td><td dir=auto>{escape(sample) or "—"}</td><td dir=ltr>{link}</td></tr>')
        sql.append("CREATE TABLE " + name + " (\n" + ",\n".join(definitions) + "\n);")
        copy.append(f"\\copy odoo_sim.{name} FROM '{name}.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')")
        file = folder / (name + ".csv")
        with file.open("w", encoding="utf-8", newline="") as f:
            out = csv.writer(f)
            out.writerow([c[0] for c in cols])
            out.writerows(rows[name])
        files[file.name] = dict(rows=len(rows[name]), sha256=sha(file.read_bytes()))
        nav.append(f'<a href="#{name}">{name}</a>')
        parts.append(f'<section id="{name}"><small>{module}</small><h2>{name}</h2><p>{meaning} · {len(rows[name]):,} صف · {len(cols)} عمود</p><div><table><thead><tr><th>العمود</th><th>نوع PostgreSQL</th><th>القيمة</th><th>المعنى</th><th>مثال من الدفعة</th><th>مرتبط بجدول</th></tr></thead><tbody>{"".join(body)}</tbody></table></div><a href="#top">رجوع للفهرس ↑</a></section>')
    # Keep the schema independently usable. The loader owns the transaction.
    (folder / "schema.sql").write_text("\n".join(sql[1:]).replace("SET LOCAL search_path", "SET search_path") + "\n")
    copy.insert(1, "BEGIN;")
    (folder / "load.psql").write_text("\n".join(copy) + "\nCOMMIT;\n")
    total = sum(len(x[2]) for x in tables.values())
    html = """<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>نول | قاموس محاكاة Odoo</title>
<style>body{margin:auto;max-width:1200px;padding:3%;background:#f1f5f7;color:#152f43;font:16px/1.7 Tahoma,Arial}header,section,nav{padding:22px;background:white;border-radius:14px;margin-bottom:20px}header{background:#10384a;color:white}h2,h1{margin:0}small,a{color:#086b68;font-weight:bold}nav a{display:inline-block;padding:4px 10px;background:#ebf6f5;border-radius:7px;margin:3px}div{overflow:auto}table{border-collapse:collapse;width:100%;margin:12px 0}th,td{padding:9px;text-align:right;border-bottom:1px solid #dce7eb}th{background:#e1edf2}td[dir=ltr],h2,nav a{font-family:Consolas,monospace}tr:nth-child(even){background:#f6f9fa}input{font:inherit;width:96%;padding:8px;border:1px solid #aac2cb;border-radius:7px}section{scroll-margin:12px}@media print{nav,section>a{display:none}section{break-before:page}body{font-size:11px;padding:0}div{overflow:visible}}</style>
<header id="top">NOOL · 2025 / 2026<h1>قاموس جداول محاكاة Odoo</h1>""" + f"""
{len(set(t[0] for t in tables.values()))} موديولات · {len(tables)} جدول · {total} عمود · الجنيه المصري
<p>قرار D8 معتمد للمحاكاة فقط. ضريبة البيع 14%، والمشتريات بالصافي ونسبتها غير معروفة. دفتر المبيعات وحساب الإيراد افتراضيان. دفعة التسليم الأصلية ما زالت معلّقة محاسبيًا.</p>
<p>مستندات 2025 مسودات تاريخية. يبدأ المخزون من 27,370 وحدة. حركات 2026 تبدأ بجدول فارغ. الإنتاج والنسيج خارج هذه القاعدة. التصميم مبسط ومخصص للمشروع.</p>
<code>{m["export_id"]}</code></header>
<nav><b>اختار جدول أو ابحث باسم عمود أو معناه</b><p><input placeholder="مثلاً partner_id أو الكمية" oninput="for(let s of document.querySelectorAll('section'))s.hidden=!s.textContent.toLowerCase().includes(this.value.trim().toLowerCase())"></p>
{" ".join(nav)}</nav>
<p>اتبع الطلب <bdi>nool.so_1</bdi> من جدول البيع لبنوده باستخدام <bdi>order_id</bdi>، وللفاتورة باستخدام <bdi>sale_id</bdi>. اضغط على اسم الجدول المرتبط للانتقال إليه. الأمثلة تعرض أول قيمة متاحة لكل عمود وقد تأتي من صفوف مختلفة.</p>
{"".join(parts)}<script>document.addEventListener('click',e=>{{if(e.target.tagName==='A'){{document.querySelector('input').value='';document.querySelectorAll('section').forEach(s=>s.hidden=false)}}}})</script></html>"""
    (folder / "dictionary.html").write_text(html, encoding="utf-8")
    receipt = dict(policy=POLICY, source_export=m["export_id"], silver_publication=m["silver_publication"],
                   source_profile=m["profile_sha256"], recorded_at=datetime.now(timezone.utc).isoformat(),
                   files=files, columns=total, tables=len(tables))
    (folder / "approval.json").write_text(json.dumps(receipt, indent=2))
    (folder / "README.txt").write_text("Simulation only. Extract the entire archive. From that folder run psql -d odoo_sim -f load.psql against an empty simulation database. The loader creates a fresh odoo_sim schema and imports the CSV files in dependency order. Do not run schema.sql first. Existing schema causes rollback. See dictionary.html and approval.json. Historical drafts must not generate new stock movements. Purchase tax unknown; use net amounts only.\n")
    print(len(tables), total, {n:len(rows[n]) for n in tables})


def main():
    m = load()
    base = ROOT_DIR / "data/odoo_sim_releases"
    base.mkdir(exist_ok=True)
    release = base / (POLICY["version"] + "-" + m["export_id"])
    with TemporaryDirectory(dir=base) as tmp:
        dest = Path(tmp) / "release"
        folder = dest / "package"
        folder.mkdir(parents=True)
        publish(folder, m)
        with ZipFile(dest / "NOOL-simulation.zip", "w", ZIP_DEFLATED) as z:
            for file in folder.iterdir():
                z.write(file, file.name)
        if release.exists():
            raise FileExistsError(release)
        dest.rename(release)
    print(release)


if __name__ == "__main__":
    main()
