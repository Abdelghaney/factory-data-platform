> [Daily Odoo generation and Airflow schedule](docs/DAILY.md) · 03:15 Cairo. Manual DAG tests on the primary environment can now write completed days. Use isolated copies for simulation tests.

[Gold model and operations](docs/GOLD.md) · [Silver](docs/SILVER.md)

> **2027-01-02** [Central Odoo operations and governance](docs/CENTRAL.md) supersedes split-source instructions below. Do not run historical loaders or generators.

# Factory Data Platform | دليل الفريق

المشروع بيجمع بيانات مصنع نول من PostgreSQL وملفات Excel وبيحفظ التغييرات في Bronze داخل migration_db. التنفيذ الحالي يشمل Bronze وAudit وتحليل البيانات وتقييم الجودة. تم نشر 14 جدولًا في Silver، وبعدها يتم تجهيز مسودات Odoo للمراجعة.

## لو عندك قاعدة المشروع بالفعل

من جذر المشروع على Ubuntu تأكد من اكتمال ملفات Excel الثلاثة ثم شغّل المايجريشن يدويًا.

```bash
docker compose up -d --wait postgres
.venv/bin/python run_pipeline.py
```

ينفذ [run_pipeline.py](run_pipeline.py) مراحل Bronze ثم Quality ثم Silver ثم تجهيز مسودات Odoo بالترتيب. عند الفشل يتوقف بكود خروج غير صفري وتظل المراحل الناجحة محفوظة. بعد معالجة السبب أعد نفس الأمر. قفل محلي في logs يمنع تداخل تشغيلين من نفس المجلد ويتحرر عند انتهاء العملية.

لإنشاء تقرير التحليل اختياريًا استخدم `.venv/bin/python -m data_profiling.profile_bronze`. تم تأجيل Airflow لمرحلة المستودع.

## أول تشغيل على جهاز جديد

محتاج Ubuntu أو WSL وDocker Compose وPython 3.12 مع venv. الأوامر التالية لنسخة جديدة.

```bash
git clone https://github.com/Abdelghaney/factory-data-platform.git
cd factory-data-platform
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

اضبط POSTGRES_USER على factory_admin وPOSTGRES_DB على postgres وPOSTGRES_PORT وMIGRATION_DB_PORT على 5434. استخدم localhost وmigration_db وmigration_user. حدد ثلاث كلمات سر مختلفة لـ POSTGRES_PASSWORD وMIGRATION_DB_PASSWORD وLEGACY_PASSWORD. احتفظ بالملف محليًا.

ملفات التدريب موجودة في المستودع داخل `data/nool`. بيقرأ التأسيس ملفات `extracts` و`catalog`، وبيقرأ التحميل الدوري ملفات `Excel` مع قاعدة نول الحية.

لتوليد عينة أصغر في مساحة تدريب منفصلة خالية من المدخلات فقط، استخدم `.venv/bin/python -m scripts.demo_inputs`. المولّد بيتوقف لو أي مجلد مدخلات موجود. تخطّاه في النسخة العادية.

```bash
docker compose up -d --wait postgres
.venv/bin/python -m scripts.bootstrap
docker compose up -d --build legacy
.venv/bin/python run_pipeline.py
```

افتح [نول](http://localhost:8765). التحديث يدوي. `scripts.bootstrap` مخصص للتأسيس ويضبط كلمات مرور الأدوار من ملف البيئة. استخدم أوامر التحديث أعلى الصفحة للتشغيل اليومي.

## ازاي الملفات بتتربط؟

- شغّل أوامر `python -m` من جذر المشروع عشان Python يلاقي الحزم. مثلًا `scripts.bootstrap` يقابل `scripts/bootstrap.py` ويستورد `load_catalog` من `scripts.catalog`.
- [paths.py](config/paths.py) بيحسب الجذر من مكان الملف نفسه. `EXCEL_DIR` بيحدد مكان الملفات اللي بيكتبها مولّد العينة وبيقراها Bronze. لو غيّرت مكان فولدر مشترك مع Docker راجع مسارات الربط في Compose كمان.
- [settings.py](config/settings.py) بيقرأ إعدادات التأسيس من `.env`، وبيسمح لمتغيرات البيئة بتجاوز قيم اتصال الترحيل. [db.py](migration/utils/db.py) بيفتح الاتصال لما تنادي الدالة.
- [دليل الجودة](migration/quality/README.md) بيشرح قرارات التقييم. التقارير في `data/profiling` والسجل في `logs/bronze.log`.
- `dags/` محجوز للجدولة المستقبلية.

## ابدأ المراجعة هنا

اتصل بـ migration_db على localhost:5434 بحساب migration_user.

```sql
SELECT * FROM audit.summary ORDER BY started_at DESC LIMIT 5;

SELECT dataset_name, status, source_row_count, inserted_count,
       updated_count, deleted_count, unchanged_count, error_message
FROM audit.ingestion_logs
WHERE run_id = (SELECT run_id FROM audit.runs ORDER BY started_at DESC LIMIT 1)
ORDER BY dataset_name;

SELECT ticket, count(*) AS copies
FROM bronze.field_sales_current GROUP BY ticket HAVING count(*) > 1;
```

كل تشغيل ناجح يشمل 14 مصدر. النسخة المحلية الكاملة بدأت بـ 114,378 صف. العينة الجديدة أصغر. اقرأ من عروض bronze.*_current لتحليل الجودة لأن جداول Bronze الأساسية فيها تاريخ التغييرات. ابدأ بتكرار التذاكر وتداخلها مع أوامر البيع، وبعدها راجع أكواد العملاء وفروق الجرد قبل التنظيف.

راجع [التصميم وآلية التحديث](docs/ARCHITECTURE.md) و[كود التحميل](migration/ingestion/bronze.py) و[جداول التدقيق](migration/sql/03_incremental.sql).

## فحص التغييرات قبل الدمج

[GitHub Actions](.github/workflows/ci.yml) يشغّل [اختبار التكامل](tests/ci_pipeline.py) على كل Pull Request إلى main وعلى كل تحديث لـ main. تقدر تشغله يدويًا من Actions أو على Ubuntu مع Docker من جذر المشروع بالأمر التالي.

```bash
.venv/bin/python tests/ci_pipeline.py
```

الاختبار ينسخ مدخلات التدريب في مجلد مؤقت ويستخدم مشروع Compose مستقل بمنافذ وكلمات سر مؤقتة. يراجع التأسيس وواجهة نول والتحميل الكامل وإعادة التشغيل ونتائج الجودة والتقارير، وبعدها يجرّب الإضافة والتعديل والحذف على النسخة المؤقتة. في النهاية ينظف موارد التجربة. مفيش نشر تلقائي. عند تغيير بيانات التدريب أو قواعد الجودة عمدًا، راجع التوقعات الرقمية داخل الاختبار قبل تعديلها.

## نشر Silver

نفذ `.venv/bin/python -m migration.silver.run` بعد تقييم الجودة. يقرأ [التشغيل](migration/silver/run.py) [تحويل العملاء](migration/silver/customers.sql) وتعريفات باقي الجداول و[فحوص العلاقات](migration/silver/relationships.sql) وينشر التغييرات في معاملة واحدة. استخدم [استعلامات المراجعة](migration/silver/review.sql) على migration_db.

كل صف يمثّل مصدرًا وكود عميل. استخدم is_active للقراءة الحالية. عند تعذر حسم المدينة وحدها، يظل العميل متاحًا مع city فارغة وraw_city الأصلية وحالة REVIEW. يحتفظ dq_run_id على العميل بالتقييم وقت آخر تغيير، ويسجّل audit.customer_publications كل نشر ناجح حتى لو لم تتغير القيم.

[المطابقة](migration/silver/reconciliation.sql) بتعرض صافي الفواتير والمبيعات الخارجية كل مصدر لوحده وفروق الجرد حتى تاريخ العد. راجع audit.silver_publications لكل تشغيل. changed_rows يشمل التعطيل، وexcluded_rows يحسب الفرق بين المصدر والصفوف النشطة. عند مراجعة تاريخيْن، سجلات Silver الثابتة بتشير لآخر قرار غيّر الصف.

كل جدول له مفتاح من المصدر وكود السجل. الجرد يستخدم تاريخ العد والصنف. تقرأ العملية اللقطة كاملة وتكتب الفروق فقط. الحالات المقبولة هي READY، بالإضافة إلى المراجعة الخاصة بالمدينة أو فرق الجرد. يتم استبعاد باقي الحالات وتوابع المستندات غير المكتملة. فشل مطابقة الحركات بالمستندات يوقف الدفعة كلها. عند الاستعلام عن الحالة الحالية استخدم is_active.

## تسليم بيانات Odoo

تشغّل البايبلاين [مرحلة التجهيز](migration/odoo/run.py) بعد Silver. اعتمد مالك المشروع نطاق المحاكاة في
[سجل القرارات](config/migration_approvals.json). إعدادات حسابات Odoo معلقة. لا يوجد اتصال أو استيراد إلى Odoo.

- `data/odoo_export/approved/` ملفات اجتازت اعتماد البيانات للمراجعة مع فريق التنفيذ.
- `pending_approval/` ملفات تنتظر إعدادات الحسابات أو تعتمد على ملفات معلقة.
- `excluded/` أسباب الاستبعاد ومعرفات السجلات. تظل بيانات المصدر في Silver.
- `reports/` تقرير المطابقة وفروق الجرد وملف manifest.json ببصمات ملفات CSV.

يتجدد مجلد التصدير بالكامل عند النجاح. لتكرار التجهيز فقط شغّل `.venv/bin/python -m migration.odoo.run`.
راجع [دليل التسليم](docs/ODOO_HANDOVER.md) و[خطة المستودع](docs/WAREHOUSE_PLAN.md).
