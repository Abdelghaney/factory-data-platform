> [Daily Odoo generation and Airflow schedule](DAILY.md) · 03:15 Cairo. Manual DAG tests on the primary environment can now write completed days. Use isolated copies for simulation tests.

# نول | تشغيل ومراجعة Silver

## مسار النشر

داخل قاعدة factory_dw يقرأ scripts/silver.py من nool.bronze فقط. يشغّل DAG المسمى nool_odoo_cdc مهمة publish_silver بعد نجاح check_capture_and_reconcile. التشغيل مجدول يوميًا. يستخدم الناشر نفس قفل Bronze ويختار آخر تشغيل عند حصوله على القفل. إذا كانت حالته BLOCKED يتوقف. يربط silver.audit تشغيل Silver بالدفعة الفعلية التي قرأها.

عند تثبيت جديد بعد إعداد Bronze، ينفذ مسؤول قاعدة factory_dw مرة واحدة

```sql
CREATE SCHEMA silver AUTHORIZATION nool_pipeline;
REVOKE ALL ON SCHEMA silver FROM PUBLIC;
GRANT TEMPORARY ON DATABASE factory_dw TO nool_pipeline;
```

للتشغيل من جذر المشروع في Ubuntu اختر الأمر المناسب. الأول للسلسلة كاملة، والثاني لإعادة نشر Silver فقط، والثالث لاختبار التراجع في بيئة المحاكاة.

```bash
bash scripts/airflow_local.sh dags test nool_odoo_cdc
.venv/bin/python -m scripts.silver
.venv/bin/python -m scripts.test_silver_rollback
```

## قواعد التحويل

- تغطي العقود في config/silver_contract.json الجداول الـ٢٦. لكل جدول نفس الاسم الأساسي داخل silver. يحتفظ outbox ببيانات الدفعة فقط لأن محتوى الرسالة مكرر ومتاح في Bronze. لا يُحسب كمعاملة بيع أو إنتاج.
- تُحفظ المفاتيح دون تعديل. تزال المسافات الطرفية من الأسماء والمدن وبعض المراجع وتتحول القيم النصية الفارغة فيها إلى NULL. الأسعار والكميات من نوع numeric. تواريخ المستندات تحافظ على نوع المصدر.
- is_operational يميّز أوامر البيع والشراء المؤكدة والفواتير المرحلة منذ ١ يناير ٢٠٢٦. اربط البنود بالرأس وطبّق الفلتر قبل التجميع. استخدم مصدرًا واحدًا للإيراد حتى لا تجمع الفاتورة وأمر البيع مرتين.
- net_amount حاصل ضرب الكمية في سعر الوحدة قبل الضريبة. لا تُستنتج ضريبة المشتريات. attempted يجمع الإنتاج السليم والمرفوض.
- تُفحص كل الصفوف في جداول مؤقتة، ثم تُكتب الفروق فقط. يتتبع silver.changes السجلات المعدلة أو المضافة كـ UPSERT والمحذوفة كـ DELETE. في الحذف تشير bronze_batch إلى آخر نسخة معروفة، وتحدد دفعة التشغيل تاريخ اكتشاف الحذف.
- عند فشل التحويل أو شرط مانع أو علاقة مرجعية تُلغى معاملة النشر. يسجل audit سبب الفشل مع بقاء النسخة المنشورة السابقة. حالة WARN تسمح بالنشر مع مراجعة التحذيرات في الطبقتين. لا تجمع الاستثناءات عبر الدفعات لحساب الحالات الحالية.
- التصنيفات في silver.fields إرشادية. البيانات التفصيلية مقيدة في المخطط. لا توجد أدوار تقارير جديدة أو صلاحيات على مستوى العمود. سجل المراجعة قابل للتعديل بواسطة مالك المخطط. قبل النشر المؤسسي يلزم اعتماد المسؤولين وفترة الاحتفاظ والصلاحيات.
- عند تغيير عقد البيانات راجع الأنواع والمفاتيح والعلاقات ونفّذ ترحيلًا معتمدًا للمخطط قبل التشغيل. revision بصمة كود التحويل والعقد. احتفظ بإصداراتهما لإعادة تفسير التحويلات. تتبع الصفوف يسجل المفاتيح والبصمات، ولا يحتفظ بنسخة كاملة من كل قيمة تاريخية.

## مراجعة آخر تشغيل

```sql
SELECT a.run, a.airflow_run, a.finished, a.status, a.error_type,
       a.bronze_run, b.closed_through, b.status AS bronze_status,
       a.checks, b.checks AS bronze_checks
FROM silver.audit a LEFT JOIN nool.runs b ON b.batch=a.bronze_run
ORDER BY a.finished DESC LIMIT 1;

WITH latest AS (
  SELECT run FROM silver.audit WHERE status IN ('PASS','WARN')
  ORDER BY finished DESC LIMIT 1
)
SELECT rule, steward, count(*) FROM silver.exceptions JOIN latest USING(run)
GROUP BY rule, steward;
```

## تتبع بند بيع

المثال يطابق مفتاح البند وبصمته مع Bronze. يوضح silver_run آخر تشغيل غيّر الصف، وقد يكون أقدم من آخر فحص ناجح. إذا تغيرت Bronze بعد نشر Silver قد تفشل مطابقة النسخة الحالية. راجع سجل التغييرات في هذه الحالة.

```sql
SELECT l.id, l.net_amount, l.source_key, l.bronze_batch, l.silver_run,
       a.bronze_run AS publication_snapshot, a.revision, f.expression,
       b.batch=l.bronze_batch AND l.fingerprint=
         encode(sha256(convert_to(b.payload::text,'UTF8')),'hex') AS matches_bronze
FROM silver.sale_order_line l
JOIN silver.sale_order s ON s.id=l.order_id
JOIN silver.audit a ON a.run=l.silver_run
JOIN silver.fields f ON f.revision=a.revision
 AND f.target='silver.sale_order_line' AND f.field='net_amount'
LEFT JOIN nool.bronze b ON b.src=f.src AND b.pk=l.source_key
WHERE s.is_operational ORDER BY l.id LIMIT 1;
```

