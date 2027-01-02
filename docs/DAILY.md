# نول | التشغيل اليومي وتقرير اختبار التسليم

## الموعد ونطاق التشغيل

تعمل مهمة Windows المسماة NOOL-Airflow-WSL يوميًا الساعة ٣:١٠ صباحًا بتوقيت الجهاز المضبوط على القاهرة، في جلسة المستخدم المسجّل دخوله. تبدأ خدمة nool-airflow.service داخل Ubuntu-24.04 وتُبقي WSL متاحًا نصف ساعة. يشغّل Airflow المسار nool_odoo_cdc الساعة ٣:١٥ بتوقيت القاهرة، وأول موعد مسجل ٣ يناير ٢٠٢٧. يتطلب التنفيذ جهازًا يعمل وWSL وDocker متاحين. عند استئناف التشغيل يستكمل المولّد الأيام غير المغلقة حتى أمس. لا يُغلق اليوم الجاري.

1. يكتب generate_odoo بحساب nool_generator في قاعدة المحاكاة odoo_sim فقط. تشمل المعاملة الواحدة بيانات التجارة والمصنع والمخزون وحركات التغيير والفحص. يضمن قفل قاعدة البيانات عدم تداخل المولّدات. عند فشل الفحص تتراجع المعاملة ويُسجل الفشل.
2. يقرأ check_capture_and_reconcile أحداث CDC من governance.nool_events ويطابق Bronze بالمصدر. يسجل nool.applied كل معرف حدث مطبّق. يوصل nool.delivery_runs رقم تشغيل Airflow برقم التوليد ودفعة Bronze.
3. ينشر publish_silver الجداول المهيكلة بعد المطابقة. ينشر publish_gold نموذج التحليل والمؤشرات. تبقى كل طبقة على آخر إصدار ناجح عند فشل نشرها. لا توجد معاملة واحدة تتراجع عبر جميع الطبقات.
4. يفحص verify_delivery حداثة اليوم ومعرّفات الأحداث وترابط دفعات النشر ويطابق عدد بنود البيع وكمياتها وصافي قيمتها بين Odoo وGold. يوقف عدم التطابق نجاح المسار ويُسجل في Airflow.

## نتائج الاختبار المعزول

شغّلنا DAG محليًا على نسختي اختبار مستقلتين، مع ضبط تاريخ الأعمال في كود الاختبار فقط على ٣ يناير لمحاكاة إقفال ٢ يناير ٢٠٢٧. بقيت القاعدة الأساسية عند ١ يناير، ٣٦٦ يومًا وصفر أحداث جديدة أثناء الاختبار.

| القياس | الاختبار الأول | تكرار اليوم |
|---|---:|---:|
| أيام مضافة | ١ | ٠ |
| تغييرات مولدة ومطبقة | ٣٨٦ | ٠ |
| بنود البيع في اليوم | ٤٥ | ٤٥ |
| قطع مباعة | ٢٧٢ | ٢٧٢ |
| صافي البيع بالجنيه | ١٠٠٬٤٤٠ | ١٠٠٬٤٤٠ |

شمل التشغيل ٢٧٩ إضافة و١٠٧ تعديلات و٢٢ طلب بيع و٩ أوامر إنتاج و٤٢٠ قطعة سليمة و٢١ مرفوضة. ارتبطت بنود البيع الـ٤٥ كلها بدفعة Bronze الصحيحة. انتهى التشغيلان بنجاح مع WARN. لا تزال المدن الناقصة وضريبة المشتريات المجهولة قيد المراجعة. لا تعني نتائج الاختبار أن التشغيل المجدول الأساسي قد حدث.

## مفاتيح تتبع الاختبار الأول

~~~text
Airflow    manual__2027-01-02T12:17:15.516467+00:00
Generator  e01fa260-a46c-4f78-9f81-431f46400312
Bronze     57cb46c1-52a9-48d2-b20c-c2fa005b981d
Silver     afddc9f9-0011-43d1-88b0-3f578a2b1ad3
Gold       62e34dbe-8e21-4222-90ff-dfd2836b5774
~~~

## مراجعة التشغيل الأساسي

بعد أول تحميل مجدول استخدم الاستعلام التالي داخل factory_dw. يظهر التشغيل الذي وصل إلى Bronze حتى لو لم يُنشر في Gold. راجع أيضًا حالة verify_delivery في Airflow وسجل governance.generation_runs في odoo_sim عند وجود فشل قبل التحميل.

~~~sql
SELECT r.airflow_run, r.generation_run, b.closed_through, r.days_added,
       r.events, b.batch AS bronze, b.status AS bronze_status,
       s.run AS silver, s.status AS silver_status,
       g.run AS gold, g.status AS gold_status
FROM nool.delivery_runs r
JOIN nool.runs b ON b.batch=r.bronze_run
LEFT JOIN silver.audit s ON s.bronze_run=b.batch AND s.airflow_run=r.airflow_run
LEFT JOIN gold.audit g ON g.silver_run=s.run AND g.airflow_run=r.airflow_run
ORDER BY b.finished DESC LIMIT 10;
~~~

للمتابعة من مجلد المشروع في Ubuntu

~~~bash
systemctl --user status nool-airflow.service
bash scripts/airflow_local.sh dags list-runs -d nool_odoo_cdc
~~~

لإيقاف الجدولة مؤقتًا استخدم dags pause nool_odoo_cdc من خلال نفس سكربت Airflow. لإعادتها استخدم dags unpause nool_odoo_cdc. ملفات الاختبار المؤقتة منفصلة عن المشروع التشغيلي. لا تستخدم إعداد الساعة التجريبية في التشغيل الأساسي.
