from html import escape as esc
from scripts.central_cdc import connect
from scripts.gold_model import models,links,metrics
from pathlib import Path
titles=['صافي المبيعات','طلبات البيع','متوسط قيمة الطلب','القطع المباعة','القطع المسلّمة','صافي المشتريات','مشتريات النسيج','مشتريات النظام التجاري','أوامر الإنتاج','القطع السليمة','القطع المرفوضة','نسبة الرفض','استهلاك الخيط','رصيد المنتج التام']
units={'EGP':'جنيه','orders':'طلب','piece':'قطعة','jobs':'أمر إنتاج','kg':'كجم','%':'٪'}
grains=['يوم تشغيل مغلق','عميل','مورد داخل مصدره','صنف داخل مصدره','موقع مخزني','بند بيع مؤكد','بند شراء مؤكد أو عملية شراء نسيج','أمر إنتاج','خامة داخل أمر إنتاج','حركة مخزون بإشارة موجبة أو سالبة','رصيد سجل مخزني في آخر يوم']
with connect('factory_dw') as d:
 run,silver,rev,counts,checks,bronze=d.execute("""select g.run,g.silver_run,g.revision,g.counts,g.checks,s.bronze_run
 from gold.audit g join silver.audit s on s.run=g.silver_run where g.status in ('PASS','WARN') order by g.finished desc limit 1""").fetchone()
 values=dict(d.execute("select metric,value from gold.kpis").fetchall())
 assert len(values)==14
 out=['''<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>نول | دليل Gold</title>
<style>body{margin:0 auto;max-width:1040px;padding:24px;background:#f3f6f5;color:#123338;font:16px/1.8 Tahoma,Arial}header{background:#10383e;color:white;border-radius:20px;padding:26px}a{color:#087467}header a{color:#8ce7ce;margin-left:16px}h1,h2{line-height:1.4}h2{margin-top:35px}details{background:white;padding:14px;border-radius:10px;margin:7px 0;break-inside:avoid}summary{cursor:pointer;font-weight:bold}strong{color:#087467;float:left}pre,code{direction:ltr;unicode-bidi:isolate;overflow-wrap:anywhere;white-space:pre-wrap}pre{background:#eef5f3;padding:10px;text-align:left;font-size:14px}small{color:#536573}aside{padding:14px;background:#fff1d1;border-radius:10px;margin:15px 0}summary:after{content:"";display:block;clear:both}table{width:100%;text-align:right}td{border-bottom:1px solid #dde6e1;overflow-wrap:anywhere}td:first-child{direction:ltr;text-align:left}</style>
<header>NOOL &nbsp; / &nbsp; GOLD &nbsp; / &nbsp; 01.01.2026 — 01.01.2027<h1>دليل مؤشرات المصنع ونموذج البيانات</h1>لقطة ثابتة من بيانات المحاكاة. افتح أي مؤشر لقراءة معادلته وأي جدول لتتبّع أعمدته.<br><a href="#metrics">المؤشرات</a><a href="#star">العلاقات</a><a href="#quality">الجودة والتتبّع</a></header>
<aside>النشر مسموح بتحذير. تنقص المدينة لدى ٢٢ عميلًا و١٢ موردًا، وضريبة المشتريات مجهولة. القيم صافية قبل الضريبة ولا تمثل الربح.</aside>
<h2 id="metrics">مؤشرات الفترة</h2>''']
 for title,(name,(owner,unit,sql)) in zip(titles,metrics.items(),strict=True):
  v=f'{values[name]:,.4f}'.rstrip('0').rstrip('.')
  out.append(f'<details><summary><strong><bdi>{v}</bdi> {units[unit]}</strong>{title}</summary><small>المسؤول المقترح · {owner}</small><pre>{name}\nSELECT {esc(sql)}</pre></details>')
 out.append('''<h2 id="star">العلاقات ومصادر الأعمدة</h2>اربط كل بُعد بالوقائع بعلاقة واحد إلى متعدد واتجاه تصفية واحد. استخدم نسختين من بُعد الموقع للمنشأ والوجهة، ونسختين من بُعد الصنف للخامة والمنتج في الاستهلاك. لا تربط جداول الوقائع ببعضها. لا تجمع وحدات مختلفة. موقع النسيج غير متاح في المصدر. المورد والصنف معرّفان داخل مصدرهما.<p>تاريخ البيع والشراء هو تاريخ الطلب. الرصيد الختامي متاح لآخر يوم فقط. نسبة الرفض تُحسب من مجموع المرفوض على مجموع المحاولات بعد التصفية.</p>''')
 for grain,(t,(_,owner,fields,_,mapping)) in zip(grains,models.items(),strict=True):
  out.append(f'<details id="{t}"><summary><strong>{counts[t]:,}</strong><code>{t}</code> · {grain}</summary>المفتاح · <code>{fields[0]}</code> — {owner}<br>')
  if t.startswith('fact'):
   for k in fields:
    if k in links:out.append(f'<a href="#{links[k]}"><code>{k} → {links[k]}</code></a> &nbsp; ')
  for tail in dict.fromkeys(m[3] for m in mapping):
   out.append('<pre>'+esc(tail)+'</pre><table>')
   for field,expr,sources,join in mapping:
    if join==tail:out.append(f'<tr><td>{field}</td><td><code>{esc(expr)}</code></td></tr>')
   out.append('</table>')
  out.append('</details>')
 out.append(f'''<h2 id="quality">الجودة والتتبّع</h2>٤٧ فحصًا ناجحًا وتحذير موروث واحد. كل صف يحمل gold_run وlineage وفيه مفاتيح Silver وبصمات المصدر ودفعات Bronze. سجلّ التشغيل يحدد النسخة المنشورة، وقد يرجع آخر تعديل لصف Silver إلى تشغيل سابق.
 <pre>Gold   {run}
 Silver {silver}
 Bronze {bronze}
 Model  {rev}</pre><details><summary>نتائج الفحوص</summary><pre>''')
 out.append('\n'.join(x['status']+'  '+x['rule'] for x in checks))
 out.append('</pre></details></html>')
 Path('docs/NOOL-Gold.html').write_text(''.join(out))

