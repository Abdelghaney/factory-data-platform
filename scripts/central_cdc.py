"""Odoo only. A single read snapshot feeds controls, bootstrap and replay."""
import uuid,os
import psycopg
from dotenv import dotenv_values
from psycopg.types.json import Jsonb
from config.paths import ROOT_DIR,ENV_FILE
from scripts.operations_quality import evaluate

def connect(name):
    env=dotenv_values(ENV_FILE)
    return psycopg.connect(host=env['MIGRATION_DB_HOST'],port=env['MIGRATION_DB_PORT'],
       user='nool_pipeline',dbname=name,connect_timeout=10,
       password=dotenv_values(ROOT_DIR/'.credentials/nool')['NOOL_PASSWORD'])

def replay(o,d,run,initial):
    seen={r[0] for r in d.execute('select eid from nool.applied')}
    ids=[i for i, in o.execute('select eid from governance.nool_events order by eid') if i not in seen]
    changes={}
    if ids:
        for eid,src,b,a,p in o.execute("""select eid,src,prior_key::text,new_key::text,payload::text
             from governance.nool_events where eid=any(%s) order by eid""",(ids,)):
            changes[src]=changes.get(src,0)+1
            if not initial:
                if b:
                    d.execute('delete from nool.bronze where src=%s and pk=%s::jsonb',(src,b))
                if a:
                    d.execute('insert into nool.bronze values(%s,%s::jsonb,%s::jsonb,%s)',(src,a,p,run))
            d.execute('insert into nool.applied values(%s,%s)',(eid,run))
    return changes

def replicate(o,d,run,checks):
    def record(rule,ok,count=None,warning=False):
        status='PASS' if ok else ('WARN' if warning else 'BLOCKED')
        checks.append(dict(rule=rule,status=status,count=count))
        if status=='BLOCKED':
            raise RuntimeError(rule)
    o.execute("set transaction isolation level repeatable read read only")
    o.execute("set local search_path=odoo_sim,factory")
    o.execute("set local timezone='UTC'")
    last=o.execute('select max(day) from sim_control.days').fetchone()[0]
    evaluate(o,o,last,record,'archive')
    sources=o.execute("""select src,keys,columns_spec=(select jsonb_agg(jsonb_build_array(attname,atttypid::int,atttypmod,attnotnull) order by attnum)
      from pg_attribute where attrelid=src::regclass and attnum>0 and not attisdropped)
      from governance.nool_sources order by src""").fetchall()
    record('source contracts',len(sources)==26 and all(r[2] for r in sources))
    record('capture active',o.execute("""select count(*) from pg_trigger t join governance.nool_sources s
      on s.src::regclass=t.tgrelid where tgname in ('nool_changes','nool_truncate') and tgenabled in ('A','O')""").fetchone()[0]==52)
    d.execute("""create table if not exists nool.bronze(src text,pk jsonb,payload jsonb not null,batch uuid,primary key(src,pk));
      create table if not exists nool.applied(eid bigint primary key,batch uuid);
      create table if not exists nool.lineage(batch uuid,src text,records bigint,events bigint,primary key(batch,src))""")
    initial=not d.execute("select exists(select from nool.runs where status in ('PASS','WARN'))").fetchone()[0]
    changes=replay(o,d,run,initial)
    event_count=sum(changes.values())
    for src,keys,_ in sources:
        key=','.join(f"'{k}',t.{k}" for k in keys)
        query=f"select '{src}' src,jsonb_build_object({key}) pk,to_jsonb(t) payload,'{run}'::uuid batch from {src} t"
        if initial:
            with o.cursor().copy(f'copy ({query}) to stdout') as inp,d.cursor().copy('copy nool.bronze from stdin') as out:
                for chunk in inp:
                    out.write(chunk)
        metric="select count(*),sum(hashtextextended(jsonb_build_array(pk,payload)::text,0)::numeric) from "
        expected=o.execute(metric+'('+query+') q').fetchone()
        actual=d.execute(metric+'nool.bronze where src=%s',(src,)).fetchone()
        record('mirror '+src,expected==actual)
        d.execute('insert into nool.lineage values(%s,%s,%s,%s)',(run,src,actual[0],changes.get(src,0)))
    d.execute("""create table if not exists nool.delivery_runs(
      bronze_run uuid primary key,airflow_run text,generation_run uuid,events integer,days_added integer)""")
    air=os.getenv('NOOL_AIRFLOW_RUN')
    if air:
        gen=o.execute("""select run,days_added,closed_through from governance.generation_runs
          where airflow_run=%s and status in ('PASS','WARN') order by finished desc limit 1""",(air,)).fetchone()
        record('generator handoff',gen and gen[2]==last)
        d.execute("insert into nool.delivery_runs values(%s,%s,%s,%s,%s)",(run,air,gen[0],event_count,gen[1]))
    state='WARN'  if any(c['status']=='WARN' for c in checks) else 'PASS'
    d.execute('insert into nool.runs values(%s,clock_timestamp(),%s,%s,%s,%s,%s)',(run,state,last,initial,event_count,Jsonb(checks)))
    print(run,state,'initial',initial,'events',event_count,'checks',len(checks))

def main():
    run=uuid.uuid4()
    checks=[]
    with connect('factory_dw') as d:
        d.autocommit=True
        d.execute("select pg_advisory_lock(20270102)")
        d.execute("""create table if not exists nool.runs(batch uuid primary key,finished timestamptz,status text,
          closed_through date,initial boolean,events bigint,checks jsonb)""")
        try:
            with d.transaction(),connect('odoo_sim') as o:
                replicate(o,d,run,checks)
        except Exception as exc:
            checks.append(dict(status='BLOCKED',error=type(exc).__name__))
            d.execute("insert into nool.runs(batch,finished,status,checks) values(%s,clock_timestamp(),'BLOCKED',%s)",(run,Jsonb(checks)))
            raise
if __name__=='__main__':
    main()

