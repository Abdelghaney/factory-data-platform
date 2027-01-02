"""Read the verified Gold release without exposing operational credentials."""
import os,json,hashlib
from pathlib import Path
from datetime import date,datetime
from decimal import Decimal
from scripts.central_cdc import connect
from scripts.bi_views import views
OUT=Path('/mnt/c/Users/DE/Documents/Codex/2027-01-02/new-chat-2/outputs/NOOL Power BI')
def encode(x):
    if isinstance(x,(datetime,date)):return x.isoformat()
    if isinstance(x,Decimal):return float(x)
    raise TypeError(type(x))
def export():
    OUT.mkdir(exist_ok=True)
    bundle={}
    with connect('factory_dw') as d:
        d.execute('set transaction isolation level repeatable read read only')
        run,air,status=d.execute('select run,airflow_run,status from gold.audit order by finished desc limit 1').fetchone()
        if status not in ('PASS','WARN') or os.getenv('NOOL_AIRFLOW_RUN',air)!=air:
            raise ValueError('Invalid publication')
        for table in views:
            rows=d.execute('select * from marts.nool_'+table)
            bundle[table]={'columns':[c.name for c in rows.description],'rows':rows.fetchall()}
        if len(bundle['kpis']['rows'])!=14 or any(x[-1]!=str(run) for t in views if t.startswith(('fact_','dim_')) for x in bundle[t]['rows']):
            raise ValueError('Mixed or incomplete release')
        if any(x[-1]=='BLOCKED' for x in bundle['quality']['rows']):
            raise ValueError('Blocked release')
        for metric,value in d.execute('select metric,value from gold.kpis'):
            from scripts.gold_model import metrics
            if d.execute('select '+metrics[metric][2]).fetchone()[0]!=value:raise ValueError(metric)
    raw=json.dumps(bundle,default=encode,ensure_ascii=False,separators=(',',':')).encode()
    file=OUT/'Gold.json'
    tmp=OUT/('Gold.'+str(run)+'.tmp')
    tmp.write_bytes(raw)
    tmp.replace(file)
    print('Power BI',run,len(raw),hashlib.sha256(raw).hexdigest())
if __name__=='__main__':export()

