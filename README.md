# Factory Data Platform | دليل الفريق

المشروع بيجمع بيانات مصنع نول من PostgreSQL وملفات Excel وبيحفظ التغييرات في Bronze داخل migration_db. التنفيذ الحالي لحد Bronze وAudit. الخطوة الجاية تحليل الجودة ثم Silver وQuarantine.

## لو عندك قاعدة المشروع بالفعل

من جذر المشروع على Ubuntu شغّل أمر التحميل التالي فقط بعد التأكد إن PostgreSQL شغّال وملفات Excel الثلاثة كاملة.

```bash
.venv/bin/python -m migration.ingestion.bronze
```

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

بيانات الفريق خارج Git. لو معاك النسخة المعتمدة، حط مجلدات extracts وExcel وcatalog داخل data/nool قبل أول تشغيل وتخطى أمر demo_inputs. لو عايز تجربة محلية، شغّل الأمر التالي لإنشاء بيانات اصطناعية بدون الكتالوج التاريخي. استخدم قاعدة مستقلة للتجربة لأن bootstrap بيحمّل بيانات البداية مرة واحدة.

```bash
.venv/bin/python demo_inputs.py
```

```bash
docker compose up -d --wait postgres
.venv/bin/python bootstrap.py
docker compose up -d --build legacy
.venv/bin/python -m migration.ingestion.bronze
```

افتح [نول](http://localhost:8765). التحديث يدوي. استخدم نفس أمر التحميل كل مرة. لتحليل آخر تحميل شغّل `.venv/bin/python -m data_profiling.profile_bronze`.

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

راجع [التصميم وآلية التحديث](ARCHITECTURE.md) و[كود التحميل](migration/ingestion/bronze.py) و[جداول التدقيق](migration/sql/03_incremental.sql).
