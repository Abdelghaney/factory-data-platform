from datetime import datetime,timedelta
import sqlite3,tempfile
from pathlib import Path
from scripts.monitor import airflow,audit,cdc,CAIRO

def test_monitor():
    now=datetime(2027,1,4,5,tzinfo=CAIRO)
    seen={}
    def add(key,*args):seen[key]=args
    stats={}
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'airflow.db'
        c=sqlite3.connect(path)
        c.executescript("""
        create table job(id,job_type,state,latest_heartbeat);
        insert into job values(1,'SchedulerJob','running','2027-01-04 02:30:00');
        create table dag(dag_id,is_paused,is_active,next_dagrun_create_after);
        insert into dag values('nool_odoo_cdc',1,1,null);
        create table import_error(filename);
        create table dag_run(id,dag_id,run_id,state,start_date,queued_at,run_type,data_interval_end);
        insert into dag_run values(1,'nool_odoo_cdc','test','failed','2027-01-04 01:15:00',null,'scheduled','2027-01-04 01:15:00');
        create table task_instance(task_id,state,try_number,start_date,queued_dttm,dag_id,run_id);
        insert into task_instance values('generate_odoo','failed',2,null,null,'nool_odoo_cdc','test');
        """)
        c.close()
        airflow(now,add,stats,path)
    cdc([(1,now-timedelta(hours=1)),(2,now-timedelta(minutes=11))],{1},now,add,stats)
    assert stats['CDC pending']==1
    audit(('fake','BLOCKED',[{'rule':'invoice mismatch','status':'BLOCKED'}],'ValueError'),'Silver',add,stats)
    assert set(seen)=={'scheduler','paused','dag','schedule','task.generate_odoo','cdc','blocked.Silver.invoice mismatch'},seen
    print('Detected',sorted(seen))
    seen.clear()
    cdc([(1,now-timedelta(minutes=3))],set(),now,add,stats)
    assert not seen
    print('CDC grace period passed')

if __name__=='__main__':
    test_monitor()
