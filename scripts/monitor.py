"""Independent, read-only probes. No row payloads or credentials leave PostgreSQL."""
import json,sqlite3,shutil
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from contextlib import closing
from config.paths import ROOT_DIR
from scripts.central_cdc import connect

DAG='nool_odoo_cdc'
CAIRO=ZoneInfo('Africa/Cairo')
START=datetime(2027,1,3,3,15,tzinfo=CAIRO)
NAMES={'customer city missing':'missing customer city','purchase tax unknown':'unknown purchase tax'}
def age(now,stamp):
    return int(now.timestamp()-datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).timestamp())

def airflow(now,add,stats,path):
    with closing(sqlite3.connect(f'file:{path}?mode=ro',uri=True,timeout=4)) as db:
        def one(sql,args=()):
            return db.execute(sql,args).fetchone()
        heartbeat=one("select latest_heartbeat,state from job where job_type='SchedulerJob' order by id desc limit 1")
        lag=age(now,heartbeat[0]) if heartbeat and heartbeat[0] else None
        stats['Scheduler heartbeat (s)']=lag
        if lag is None or lag>150 or heartbeat[1]!='running':
            add('scheduler','Airflow','Scheduler heartbeat stale or stopped','systemctl --user status nool-airflow.service')
        dag=one('select is_paused,is_active,next_dagrun_create_after from dag where dag_id=?',(DAG,))
        if not dag or dag[0] or not dag[1]:
            add('paused','Airflow','DAG paused or missing','Check dags/nool_cdc.py and DAG pause state')
        if one("select count(*) from import_error where filename like '%nool_cdc.py'")[0]:
            add('import','Airflow','DAG import error','bash scripts/airflow_local.sh dags list-import-errors')
        if dag and dag[2]:
            stats['Next Cairo']=datetime.fromisoformat(dag[2]).replace(tzinfo=timezone.utc).astimezone(CAIRO).isoformat()
        latest=one('select run_id,state,coalesce(start_date,queued_at) from dag_run where dag_id=? order by id desc limit 1',(DAG,))
        if latest:
            rid,state,start=latest
            stats['Airflow']=state
            stats['Run ID']=rid
            if state=='failed' or (state in ('running','queued') and start and age(now,start)>1800):
                add('dag','Airflow','DAG failed or exceeds 30 min',rid)
            for task,status,attempt,begin in db.execute('select task_id,state,try_number,coalesce(start_date,queued_dttm) from task_instance where dag_id=? and run_id=?',(DAG,rid)):
                if status in ('failed','up_for_retry') or (status in ('running','queued') and begin and age(now,begin)>900):
                    reason=''
                    folder=path.parent/'logs'/('dag_id='+DAG)/('run_id='+rid)/('task_id='+task)
                    logs=sorted(folder.glob('attempt=*.log'),key=lambda p:p.stat().st_mtime)
                    if logs:
                        with logs[-1].open('rb') as stream:
                            stream.seek(max(0,logs[-1].stat().st_size-32768))
                            tail=stream.read().decode(errors='ignore')
                        for name in ['CDC delivery gap','Daily sales mismatch','No matching publication','Stale close','InsufficientPrivilege','OperationalError','SerializationFailure','UniqueViolation','ForeignKeyViolation','Timeout','ValueError','RuntimeError']:
                            if name in tail:
                                reason=' / '+name
                                break
                    add('task.'+task,task,status+reason+' / attempt '+str(attempt),str(folder.relative_to(ROOT_DIR)) if folder.is_relative_to(ROOT_DIR) else task)
        if now>=START:
            due=now.replace(hour=3,minute=15,second=0,microsecond=0)
            if now<due:due-=timedelta(days=1)
            scheduled=one("select state,data_interval_end from dag_run where dag_id=? and run_type='scheduled' order by data_interval_end desc limit 1",(DAG,))
            if now>=due+timedelta(minutes=15) and (not scheduled or not scheduled[1] or age(now,scheduled[1])>now.timestamp()-due.timestamp()+60 or scheduled[0]!='success'):
                add('schedule','Airflow','Daily scheduled run missing or incomplete','Check scheduler, Windows wake task and verify_delivery')

def audit(row,layer,add,stats):
    if not row:return
    rid,state,checks,error=row
    stats[layer]=state
    stats[layer+' ID']=str(rid)
    for item in checks or []:
        rule=item.get('rule') or item.get('error') or 'unclassified'
        if item.get('status')=='BLOCKED':
            add('blocked.'+layer+'.'+rule,layer,rule+' / '+str(error or item.get('error') or 'blocked'),str(rid))
        if item.get('status')=='WARN' and rule!='upstream quality':
            rule=NAMES.get(rule,rule)
            count=item.get('count',item.get('exceptions'))
            owner={'missing customer city':'Sales','missing supplier city':'Procurement','unknown purchase tax':'Finance'}.get(rule,layer)
            add('dq.'+rule,'Data Quality',rule+(' · '+str(count) if count is not None else ''),owner+' / '+str(rid),'WARN')
    if state=='BLOCKED' and not any(c.get('status')=='BLOCKED' for c in checks or []):
        add('blocked.'+layer,layer,str(error or 'blocked'),str(rid))

def cdc(events,applied,now,add,stats):
    pending=[stamp for eid,stamp in events if eid not in applied]
    stats['CDC pending']=len(pending)
    lag=int((now-min(pending)).total_seconds()) if pending else 0
    stats['CDC backlog (s)']=lag
    if lag>=600:
        add('cdc','CDC','Unapplied changes older than 10 min: '+str(len(pending)),'Check check_capture_and_reconcile and nool.applied')

def collect(now):
    incidents={}
    stats={}
    def add(key,component,cause,hint,severity='CRITICAL'):
        incidents[key]=dict(id=key,component=component,cause=cause,hint=hint,severity=severity)
    def failed(label,ex):
        add('probe.'+label,label,type(ex).__name__+' / '+str(getattr(ex,'sqlstate',None) or 'unavailable'),'Check connection, permissions and service health')
    try:airflow(now,add,stats,ROOT_DIR/'.airflow-local/airflow.db')
    except Exception as e:failed('Airflow',e)
    free=round(shutil.disk_usage(ROOT_DIR).free/1024**3,1)
    stats['WSL free GB']=free
    if free<5:add('disk','WSL','Less than 5 GB free','Check Docker volumes and Airflow logs')
    due=now.date()-timedelta(days=1 if (now.hour,now.minute)>=(3,30) else 2)
    events=None
    for dbname in ['odoo_sim','factory_dw']:
        try:
            with connect(dbname) as db:
                db.execute('set transaction isolation level repeatable read read only')
                db.execute("set local statement_timeout='8s'")
                def row(q):return db.execute(q).fetchone()
                if dbname=='odoo_sim':
                    last=row('select max(day) from sim_control.days')[0]
                    stats['Odoo closed']=str(last)
                    if not last or last<due or last>=now.date():
                        add('generator','Generator','Unexpected closure: '+str(last),'Check sim_control.days and generation_runs')
                    a=row('select run,status,checks,error_type from governance.generation_runs order by finished desc limit 1')
                    audit(a,'Generator',add,stats)
                    if not a:
                        stats['Generator']='Awaiting first run'
                        if now>=START+timedelta(minutes=15):add('no_run','Generator','No generator audit','Check generate_odoo')
                    n=row("""select count(*) from pg_trigger t join governance.nool_sources s on s.src::regclass=t.tgrelid
                          where tgname in ('nool_changes','nool_truncate') and tgenabled in ('A','O')""")[0]
                    stats['CDC triggers']=n
                    if n!=52:add('capture','CDC','Expected 52 active triggers, found '+str(n),'Check governance.nool_sources and pg_trigger')
                    events=db.execute('select eid,changed_at from governance.nool_events').fetchall()
                else:
                    for layer,q in [('Bronze','batch,status,checks,null from nool.runs'),('Silver','run,status,checks,error_type from silver.audit'),('Gold','run,status,checks,error_type from gold.audit')]:
                        record=row('select '+q+' order by finished desc limit 1')
                        if not record:add('empty.'+layer,layer,'Missing release audit','Check publication')
                        audit(record,layer,add,stats)
                    if events is not None:cdc(events,{r[0] for r in db.execute('select eid from nool.applied')},now,add,stats)
                    last,n=row('select max(closed_through),count(value) from gold.kpis')
                    stats['Gold closed']=str(last)
                    stats['KPIs']=n
                    if not last or last<due or n!=14:
                        add('gold','Gold','Stale release or incomplete KPIs','Check gold.audit, then silver.audit and nool.runs')
                    lineage=row("""select g.run,s.run,b.batch from gold.audit g join silver.audit s on s.run=g.silver_run
                      join nool.runs b on b.batch=s.bronze_run where g.run=(select run from gold.kpis limit 1)""")
                    if not lineage or (now.hour!=3 or now.minute>=30) and any(str(v)!=stats.get(k+' ID') for v,k in zip(lineage,['Gold','Silver','Bronze'])):
                        add('lineage','Lineage','Publication chain differs from latest audits','Compare gold.audit, silver.audit and Bronze batch IDs')
        except Exception as e:failed(dbname,e)
    return dict(checked=now.isoformat(timespec='seconds'),stats=stats,alerts=list(incidents.values()))

if __name__=='__main__':
    print(json.dumps(collect(datetime.now(CAIRO))))

