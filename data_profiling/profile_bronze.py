"""Run from repository root: .venv/bin/python -m data_profiling.profile_bronze"""
from collections import Counter,defaultdict
from datetime import datetime
from decimal import Decimal as D, InvalidOperation, ROUND_HALF_UP
from config.paths import PROFILING_DIR
from html import escape
import json
from migration.utils.db import get_connection
from migration.ingestion.bronze import TABLES,BOOKS


def missing(v):
    return v is None or str(v).strip().upper() in ('','NULL','N/A','-')
def num(v):
    try:
        d=D(v)
        return d if d.is_finite() else D('-999999999')
    except (InvalidOperation,TypeError):
        return D('-999999999')
def date(v):
    for f in ('%Y-%m-%d','%d/%m/%Y'):
        try:return datetime.strptime(v,f).date().isoformat()
        except (ValueError,TypeError):pass
    return None


def main():
    out = PROFILING_DIR
    out.mkdir(exist_ok=True,parents=True)
    data={}
    columns=[]
    overview=[]
    checks=[]
    def check(title,n,rule):
        checks.append([title,n,rule])

    with get_connection() as db:
        db.execute('set transaction isolation level repeatable read read only')
        run,stamp,total=db.execute("select run_id,finished_at,source_rows from audit.summary where status='SUCCESS' order by finished_at desc limit 1").fetchone()
        for t in [*TABLES,*BOOKS]:
            cur=db.execute(f'select * from bronze.{t}_current order by _record_id')
            names=[c.name for c in cur.description]
            cols=[c for c in names if not c.startswith('_')]
            rows=data[t]=[{k:v for k,v in zip(names,row) if k in cols} for row in cur]
            keys=cols[:2] if t=='stock_count' else cols[:1]
            count=Counter(tuple(r[c] for c in keys) for r in rows)
            dup=len(rows)-len(set(tuple(r.values()) for r in rows))
            nulls=bad=0
            for c in cols:
                vals=[r[c] for r in rows if not missing(r[c])]
                empty=len(rows)-len(vals)
                nulls+=empty
                invalid=0
                bounds=''
                if c.endswith(('_date','_on')):
                    parsed=[date(x) for x in vals]
                    invalid=parsed.count(None)
                    valid=[x for x in parsed if x]
                    if valid:bounds=f'{min(valid)} … {max(valid)}'
                elif c.endswith(('_egp','_qty')) or c in ('standard_cost','selling_price','qty','quantity','quantity_change'):
                    a=[num(v) for v in vals]
                    invalid=sum(v==D('-999999999') or (v==0 if c=='quantity_change' else v<0 if c in ('rejected_qty','physical_qty','vat_amount_egp') else v<=0) or (('qty' in c or 'quantity' in c) and v!=int(v)) for v in a)
                    if a:bounds=f'{min(a)} … {max(a)}'
                bad+=invalid
                columns.append([t,c,len(set(vals)),empty,invalid,bounds])
            overview.append([t,len(rows),len(count),len(rows)-len(count),dup,nulls,bad])

    customers = data["customers"]
    products = data["products"]
    suppliers = data["suppliers"]
    materials = data["materials"]
    purchase_orders = data["purchase_orders"]
    purchase_lines = data["purchase_lines"]
    production_orders = data["production_orders"]
    sales_orders = data["sales_orders"]
    sales_lines = data["sales_lines"]
    invoices = data["invoices"]
    inventory_movements = data["inventory_movements"]
    field_sales = data["field_sales"]
    stock_count = data["stock_count"]
    customer_updates = data["customer_updates"]

    check('فرق عدد الصفوف عن سجل التشغيل',abs(int(total)-sum(len(x) for x in data.values())),'راجع الدفعة قبل النشر')
    for t,parents in dict(sales_orders=['customers'],sales_lines=['sales_orders','products'],invoices=['sales_orders'],purchase_orders=['suppliers'],purchase_lines=['purchase_orders','materials'],production_orders=['products'],inventory_movements=['products'],stock_count=['products'],field_sales=['customers','products'],customer_updates=['customers']).items():
        for parent in parents:
            key=parent[:-1]+'_id'
            ids={r[key] for r in data[parent]}
            check(t+' → '+parent,sum(r[key] not in ids for r in data[t]),'اعزل المرجع المفقود وراجع الكود')
    def index(rows,k):return {r[k]:r for r in rows}
    cust=index(customers,'customer_id')
    orders=index(sales_orders,'sales_order_id')
    items=index(products,'product_id')
    for rows,key in [(customers,'customer_name'),(suppliers,'supplier_name')]:
        a=Counter(r[key] for r in rows)
        check(key+' | أسماء مرتبطة بأكثر من كود',sum(n>1 for n in a.values()),'احتفظ بالأكواد منفصلة لحين وجود دليل هوية')
    cities='Cairo|Tanta|Ismailia|Giza|Assiut|Alexandria|Port Said|Hurghada|Gharbia|Mansoura|Beni Suef'.split('|')
    ar=['القاهرة','الجيزة','طنطا','الإسكندرية','المنصورة']
    standard={c.lower() for c in cities}
    unknown=Counter(r['city'] for r in customers if r['city'] and r['city'] not in ar and r['city'].lower().rstrip('.') not in standard)
    updates=[r for r in customer_updates if r['customer_id'] in cust and missing(cust[r['customer_id']]['city']) and date(r['approved_on']) and r['city'] in ar]
    check('مدينة ناقصة',sum(missing(r['city']) for r in customers),'استكمل من تحديث معتمد وسجّل المصدر والتاريخ')
    check('تحديث صالح لاستكمال مدينة ناقصة',len(updates),'طبّق أحدث تحديث معتمد لكل كود')
    check('مدن إنجليزية تختلف في الحالة أو النقطة فقط',sum(bool(r['city']) and r['city'] not in cities and r['city'].lower().rstrip('.') in standard for r in customers),'وحّد الكتابة قبل الربط')
    check('تهجئة مدينة تحتاج اعتمادًا',sum(unknown.values()),'راجع قاموس المدن دون إيقاف معاملات العميل')
    check('مقاسات تحتاج توحيدًا',sum(r['size']!=r['size'].upper().rstrip('.') for r in products),'حوّل إلى أحرف كبيرة واحذف النقطة الأخيرة')
    check('ألوان إنجليزية تختلف في حالة الحروف',sum(r['color'].isascii() and r['color']!=r['color'].title() for r in products),'وحّد حالة الحروف واربط اللون بكود')
    check('سعر بيع أقل من التكلفة',sum(num(r['selling_price'])<num(r['standard_cost']) for r in products),'راجع مع مسؤول التسعير')
    lines=defaultdict(list)
    for r in sales_lines:lines[r['sales_order_id']].append(r)
    po={r['purchase_order_id'] for r in purchase_lines}
    check('أوامر شراء بلا بنود',sum(r['purchase_order_id'] not in po for r in purchase_orders),'علّق الأمر لحين اكتمال البنود')
    check('أوامر بيع بلا بنود',len(set(orders)-set(lines)),'علّق الطلب')
    ic=Counter(r['sales_order_id'] for r in invoices)
    check('طلبات منتهية بلا فاتورة وحيدة',sum(ic[k]!=1 for k in orders if orders[k]['status']=='DONE'),'راجع الطلب والفواتير')
    check('فرق قيمة بند المبيعات',sum(num(r['quantity'])*num(r['unit_price_egp'])!=num(r['line_total_egp']) for r in sales_lines),'اعزل البند وعلّق فاتورته')
    check('فرق صافي الفاتورة عن مجموع البنود',sum(num(r['subtotal_egp'])!=sum(num(l['line_total_egp']) for l in lines[r['sales_order_id']]) for r in invoices),'اجمع البنود على مستوى الطلب')
    check('اختلاف الضريبة التدريبية أو الإجمالي',sum(num(r['subtotal_egp'])+num(r['vat_amount_egp'])!=num(r['total_egp']) or (num(r['subtotal_egp'])*D('.14')).quantize(D('.01'),rounding=ROUND_HALF_UP)!=num(r['vat_amount_egp']) for r in invoices),'راجع نموذج نول التدريبي')
    check('اختلاف ربط الإنتاج بحركات الإضافة',sum((Counter((r['production_order_id'],r['product_id'],num(r['produced_qty'])) for r in production_orders)-Counter((r['reference_id'],r['product_id'],num(r['quantity_change'])) for r in inventory_movements if r['movement_type']=='MAKE')).values()),'راجع الإنتاج السليم فقط')

    for kind,expected in [('MAKE',Counter((r['production_order_id'],r['product_id'],num(r['produced_qty'])) for r in production_orders)),('SALE',Counter((r['sales_order_id'],r['product_id'],-num(r['quantity'])) for r in sales_lines))]:
        actual=Counter((r['reference_id'],r['product_id'],num(r['quantity_change'])) for r in inventory_movements if r['movement_type']==kind)
        check(kind+' | حركات ناقصة أو زائدة',sum((actual-expected).values())+sum((expected-actual).values()),'راجع المرجع والصنف وإشارة الكمية')
    tickets=defaultdict(set)
    for r in field_sales:tickets[r['ticket']].add(tuple(r.items()))
    sales=Counter()
    net=D(0)
    for ticket,group in tickets.items():
        if len(group)>1:sales['conflict']+=1;continue
        r=dict(next(iter(group)))
        k=r['legacy_order_id']
        p=r['product_id']
        c=r['customer_id']
        n=num(r['qty'])
        price=num(r['price_egp'])
        if not missing(k):
            same=k in orders and orders[k]['customer_id']==c and date(orders[k]['order_date'])==date(r['sale_date']) and len(lines[k])==1 and any(x['product_id']==p and num(x['quantity'])==n and num(x['unit_price_egp'])==price for x in lines[k])
            sales['overlap' if same else 'conflict']+=1
        elif c not in cust or p not in items or not date(r['sale_date']) or n<=0 or n!=int(n) or price<=0 or missing(ticket):sales['hold']+=1
        else:
            sales['new']+=1
            net+=n*price
    check('نسخ تذاكر مطابقة زائدة',len(field_sales)-sum(map(len,tickets.values())),'احتفظ بنسخة واحدة مع ربط الصفوف الأصلية')
    check('تذاكر تطابق طلب نول بالكامل',sales['overlap'],'اربط بالطلب واحتسب الإيراد مرة واحدة')
    check('تذاكر متعارضة',sales['conflict'],'اعزل التذكرة ولا تختار أول صف عشوائيًا')
    check('تذاكر خارجية تحتاج عزلًا',sales['hold'],'صحّح المرجع أو القيمة ثم أعد المعالجة')
    check('تذاكر خارجية مرشحة للقبول',sales['new'],'مفتاح مستقل للمصدر والتذكرة، دون توليد فاتورة نول')
    balances=defaultdict(D)
    for cut in {date(r['count_date']) for r in stock_count}:
        for r in inventory_movements:
            d=date(r['movement_date'])
            if cut and d and d<=cut:balances[cut,r['product_id']]+=num(r['quantity_change'])
    diff=[]
    for r in stock_count:
        p=r['product_id']
        cut=date(r['count_date'])
        b=balances[cut,p]
        physical=num(r['physical_qty'])
        if physical!=b:diff.append([p,cut,b,physical,physical-b])
    check('منتجات بلا صف جرد',len(set(items)-{r['product_id'] for r in stock_count}),'سجّل خارج نطاق الجرد ولا تفترض رصيدًا فعليًا صفرًا')
    check('فروق جرد',len(diff),'احتفظ بالرصيدين واعرض الفروق للمراجعة دون تسوية آلية')
    print(overview)
    print([x[:2] for x in checks if x[1]])
    print(unknown,sales,net,diff)
    print([c for c in columns if c[3] or c[4]])

    def table(headers,rows):
        def cell(x):
            return escape(f'{x:,}' if isinstance(x,int) else str(x))
        return '<div><table><thead><tr>'+''.join('<th>'+cell(h)+'</th>' for h in headers.split('|'))+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td dir="auto">'+cell(x)+'</td>' for x in r)+'</tr>' for r in rows)+'</tbody></table></div>'
    suggest={'Prt Said':'Port Said','Aexandria':'Alexandria','Ciro':'Cairo','Hrghada':'Hurghada','Mnsoura':'Mansoura','Gza':'Giza','Bni Suef':'Beni Suef','Tnta':'Tanta','Asiut':'Assiut','Garbia':'Gharbia'}
    aliases=[[k,v,suggest.get(k,'مراجعة')] for k,v in unknown.most_common()]
    badids=Counter(r['customer_id'] for r in field_sales+customer_updates if r['customer_id'] not in cust)
    signed=sum(r[-1] for r in diff)
    absolute=sum(abs(r[-1]) for r in diff)
    html="""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>نول | جودة بيانات المصنع</title>
    <style>
    body{font:16px/1.8 Tahoma,Arial;color:#18394a;background:#f4f6f6;margin:0}main{max-width:1080px;margin:auto;padding:22px}header{background:#10384a;color:white;padding:24px;border-radius:12px}small{color:#b7e4de}h1,h2{margin:8px 0}h2{margin-top:28px;color:#135964}nav{padding:12px 0}a{color:#086358;margin-left:22px}div{overflow:auto;border-radius:8px}table{width:100%;border-collapse:collapse;background:white;font-size:14px}th,td{padding:8px 12px;text-align:right;border-bottom:1px solid #e2e9eb}th{background:#125869;color:white;white-space:nowrap}tr:nth-child(even){background:#edf4f5}p,details{background:white;padding:16px;border-right:4px solid #d8aa57}summary{cursor:pointer}b{color:#116558}code{direction:ltr;display:inline-block}tr:hover{background:#ffefcd}@media print{div{overflow:visible}tr{break-inside:avoid}td,th{padding:3px}body{font-size:12px}}
    </style><main>"""
    html+=f"""<header><small>NOOL　 /　 BRONZE　 •　 {stamp:%Y-%m-%d %H:%M %Z}</small><h1>جودة بيانات المصنع وقرارات Silver</h1>
    {len(data)} مصدرًا　 ·　 {sum(len(x) for x in data.values()):,} صفًا　 ·　 {len(columns)} عمود بيانات
    <br><small>{run}</small></header>
    <nav><a href="#silver">قرارات التنظيف</a><a href="#stock">الجرد</a><a href="#all">الجداول</a><a href="#checks">الفحوص</a><a href="#cols">الأعمدة</a></nav>
    <h2 id="silver">مبيعات المندوبين</h2><p>من {len(field_sales)} صفًا، نرشح <b>{sales['new']} تذكرة خارجية بقيمة {net:,.2f} جنيه قبل الضريبة</b>. أرقام نول تظل مستقلة عن مبيعات المندوبين. الأرقام أدناه مقترحة للمعالجة ولم تُرحّل إلى Silver.</p>"""
    html+=table('التصنيف|العدد|القرار', [x for x in checks if x[0].startswith(('نسخ','تذاكر'))])
    html+='<h2>قواعد التنفيذ المقترحة</h2>'+table('الأولوية|النطاق|القرار',[
    [1,'التتبّع والأنواع','ابدأ من عروض current. احتفظ بمعرّف سجل Bronze والدفعة. استخدم نصًا للأكواد وdecimal للمبالغ واقبل YYYY-MM-DD وDD/MM/YYYY. اعزل القيم غير القابلة للتحويل.'],
    [2,'العملاء','اربط بالكود. طبّق أحدث مدينة معتمدة على الفراغات فقط، واعزل تعارض التحديثات في نفس التاريخ. احتفظ بالاسم الأصلي.'],
    [3,'القواميس','وحّد المدن والألوان ونوع العميل والمقاسات. اربط جملة بـ Wholesale وتجزئة بـ Retail بعد اعتماد الترجمة. راجع التهجئات قبل اعتماد القاموس.'],
    [4,'المبيعات','أزل النسخ التامة قبل فحص التداخل. طابق رقم الطلب مع العميل والتاريخ والصنف والكمية والسعر. اعزل التعارض. استخدم مفتاح المصدر ورقم المستند لمنع double counting.'],
    [5,'العزل','احفظ سبب الرفض ومفتاح المصدر والدفعة في quarantine. أعد معالجة السجلات بعد تصحيح المرجع. لا تنشئ عميلًا من تذكرة أو تحديث فقط.'],
    [6,'النشر','طابق عدد الصفوف حسب القرار وصافي المبيعات مع المصدر، واجمع البنود قبل الربط بالفاتورة. افصل أوامر الشراء التاريخية باستخدام source_order_id.']])
    html+=table('كود غير موجود|صفوف البيع والتحديث المتأثرة',list(badids.items()))
    html+='<h2>قاموس مدن للمراجعة</h2>'+table('القيمة الأصلية|الصفوف|الاقتراح',aliases)
    html+=f'<h2 id="stock">الجرد الفعلي مقابل الرصيد الدفتري</h2><p>الفارق هو الفعلي ناقص مجموع الحركات حتى نهاية يوم الجرد. صافي الفرق {signed:+} قطعة، ومجموع الفروق المطلقة {absolute} قطعة. لا تعدّل الرصيد تلقائيًا. قارن الأصناف المشمولة فقط.</p>'
    html+=table('الصنف|التاريخ|الدفتري|الفعلي|الفرق',diff)
    html+='<h2 id="all">ملخص الجداول</h2><p>الفراغات محسوبة بالخلايا. مرجع حركة الافتتاح اختياري، وأرقام المصدر التاريخي تخص المشتريات المستوردة، ورقم طلب نول قد يغيب عن التذكرة الخارجية. لا تجمع مؤشرات الفحوص لأنها قد تتداخل.</p>'
    html+=table('الجدول|صفوف|مفاتيح مختلفة|زيادة بالمفتاح|نسخ تامة زائدة|فراغات|قيم رقمية أو تواريخ غير صالحة',overview)
    html+='<h2 id="checks">نتائج الفحوص</h2>'+table('الفحص|العدد|الإجراء',checks)
    html+='<h2 id="cols">تفاصيل الأعمدة</h2><p>التميّز يستبعد القيم الفارغة. فحص النطاق يشمل التواريخ والأرقام المحددة بقواعد التحليل. التحليل يصف آخر نسخة في Bronze ولا يثبت صحة البيانات في الواقع.</p>'+table('الجدول|الحقل|قيم مختلفة|فراغات|غير صالح|المدى',columns)
    (out/'bronze.html').write_text(html+'</main></html>',encoding='utf8')
    (out/'profile.json').write_text(json.dumps(dict(run=str(run),snapshot=str(stamp),tables=overview,columns=columns,checks=checks,inventory=diff,city_mapping=aliases,external_net=net),default=str,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
