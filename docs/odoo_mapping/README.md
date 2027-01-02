> قرارات التصميم أدناه مقترحات أصلية. راجع [الاعتماد الحالي](../ODOO_HANDOVER.md) لتحديد نطاق التسليم.

# Task 1: تحليل Silver وتصميم الترحيل إلى Odoo

المستندات هنا تصميم مقترح يحتاج اعتماد الفريق قبل Task 2. لم يُستورد شيء في Odoo.

| المستند | المحتوى |
|---|---|
| [source_to_target_mapping.md](source_to_target_mapping.md) | ربط كل حقل في Silver بحقل Odoo وقواعد التحويل |
| [data_dictionary.md](data_dictionary.md) | وصف جداول وأعمدة Silver وأنواعها وقيمها |
| [external_id_strategy.md](external_id_strategy.md) | صيغة External ID لكل كيان |
| [import_dependency_diagram.md](import_dependency_diagram.md) | ترتيب الاستيراد والاعتماديات |
| [validation_rules.md](validation_rules.md) | الفحوص ومعالجة الناقص وأرقام المطابقة |

## النسخة والـ Modules المقترحة

**Odoo 19.0 Community** (صدرت في سبتمبر 2025). يوجد إصدار 20.0 أحدث، والاختيار النهائي للفريق. أسماء الحقول تمت مراجعتها على كود فرع `19.0` من `github.com/odoo/odoo`.

| Module | الاسم التقني | الاستخدام |
|---|---|---|
| Contacts | `contacts` | العملاء والموردين |
| Sales | `sale_management` | أوامر البيع |
| Purchase | `purchase` | أوامر الشراء |
| Inventory | `stock` | المنتجات المخزنية والرصيد الافتتاحي |
| Invoicing | `account` | الفواتير |
| Egypt Accounting | `l10n_eg` | ضريبة 14% ودليل الحسابات |

`mrp` خارج النطاق: لا يوجد Bill of Materials في المصدر.

## قوالب الاستيراد التي تمت مراجعتها (Odoo 19.0)

| القالب | المسار داخل `addons` | الأعمدة الأساسية |
|---|---|---|
| Contacts | `odoo/addons/base/static/xls/contacts_import_template.xlsx` | Name*, Company Type*, City, State, Country, Tags, Reference |
| Products | `product/static/xls/product_product.xls` | External ID, Name, Product Type, Internal Reference, Sales Price, Cost |
| Quotations | `sale/static/xls/quotations_import_template.xlsx` | Order Reference, Customer*, Order Date, Order Lines/Products*, Quantity, Unit Price, Taxes |
| RFQs | `purchase/static/xls/requests_for_quotation_import_template.xlsx` | Order Reference, Vendor*, Order Deadline, Order Lines/... |
| Customer invoices | `account/static/xls/customer_invoices_credit_notes_import_template.xlsx` | Partner, Invoice Bill Date, Journal*, Invoice Lines/Account*, Quantity, Unit Price, Taxes |
| Inventory adjustments | `stock/static/xlsx/stock_quant.xlsx` | Product, Counted Quantity |

## قرارات مطلوبة من الفريق

| # | السؤال | الاقتراح |
|---|---|---|
| D1 | نسخة Odoo؟ | 19.0 Community |
| D2 | العمليات التاريخية لسنة 2025 تتأكد (Confirm/Post) أم تفضل مسودات؟ | تفضل مسودات. تأكيد أمر البيع يغير `date_order` لتاريخ اليوم وينشئ تسليمات تؤثر على المخزون |
| D3 | الرصيد الافتتاحي: الجرد الفعلي (27,370) أم الدفتري (27,366) في 2025-12-31؟ | الجرد الفعلي بعد اعتماد الفروق الثمانية |
| D4 | هل نرحل مشتريات سيناريو النسيج (16,255 أمر) مع مشتريات نول (730)؟ | السؤال للفريق، والملفات تُفصل بينهما |
| D5 | هل مبيعات المندوبين (195 تذكرة) تدخل Odoo؟ وهل السعر قبل الضريبة؟ | تدخل كأوامر بيع منفصلة بدون فواتير، بعد تأكيد الضريبة |
| D6 | سعر المنتج `PRD257` = 31,089 وتكلفته 220.98 | تصحيحه من المصدر قبل الاستيراد |
| D7 | هل العملاء شركات أم أفراد؟ | Company |
| D8 | ضريبة المشتريات؟ لا يوجد أي بيان ضريبي في المصدر | بدون ضريبة حتى يعتمدها المحاسب |
| D9 | أوامر الإنتاج وحركات المخزون التاريخية | لا تُستورد، تظل في Silver و Data Warehouse |
