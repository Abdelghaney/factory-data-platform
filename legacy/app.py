from factory import *
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import urlsplit,parse_qs
import secrets
token=secrets.token_hex(16)
class App(BaseHTTPRequestHandler):
    def send(self,data,code=200,html=False):
        body=(data if html else json.dumps(data,default=float)).encode()
        self.send_response(code)
        self.send_header('Content-Type',('text/html' if html else 'application/json')+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.headers.get('Host') not in hosts:return self.send_error(403)
        if self.path=='/':return self.send(Path('index.html').read_text(encoding='utf8').replace('TOKEN_HERE',token),html=True)
        if self.path=='/info':
            return self.send(dict(customers=[list(x) for x in q('select customer_id,customer_name from customers')],
                products=[list(x) for x in q('''select p.product_id,product_name,color,size,selling_price,coalesce(balance,0)
                from products p left join (select product_id,sum(quantity_change) balance from inventory_movements group by product_id) i using(product_id)
                order by coalesce(balance,0)>0 desc,p.product_id''')],
                counts=[q('select count(*),sum(total_egp) from invoices').fetchone()[:],q('select sum(quantity_change) from inventory_movements').fetchone()[0]],tables=tables))
        if not self.path.startswith('/rows?'):return self.send_error(404)
        args=parse_qs(urlsplit(self.path).query)
        t=args.get('t',[''])[0]
        if t not in tables:return self.send_error(400)
        cols=[x.name for x in q('select * from '+t+' limit 0').description]
        criteria=' OR '.join(c+'::text ILIKE ?' for c in cols)
        offset=args.get('offset',['0'])[0]
        if not offset.isdigit() or len(offset)>7:return self.send_error(400)
        data=q('select * from '+t+' where '+criteria+' order by 1 desc limit 51 offset ?', ['%'+args.get('s',[''])[0]+'%']*len(cols)+[int(offset)])
        self.send([cols,[list(x) for x in data]])
    def do_POST(self):
        if self.headers.get('Host') not in hosts or self.headers.get('X-Key')!=token:return self.send_error(403)
        try:
            if self.path=='/export':
                export()
                return self.send('تم تحديث ملفات extracts')
            data=json.loads(self.rfile.read( min(4096,int(self.headers['Content-Length'])) ))
            n=int(data['qty'])
            p=data['product']
            if not 1<=n<=100000: raise ValueError('راجع الكمية')
            d=str(dt.date.today())
            with db.transaction():
                if self.path=='/sale': msg='تم إصدار فاتورة للطلب رقم '+str(sale(d,data['customer'],[(p,n)]))
                elif self.path=='/make':
                    produce(d,p,n,0)
                    msg='تمت إضافة الإنتاج للمخزون'
                else:return self.send_error(404)
            self.send(msg)
        except (KeyError,ValueError,psycopg.Error,OSError) as e:self.send(str(e),400)
port=int(os.getenv('LEGACY_PORT','8765'))
hosts={'localhost:'+str(port),'127.0.0.1:'+str(port)}
server=HTTPServer(('0.0.0.0',8765),App)
server.serve_forever()
