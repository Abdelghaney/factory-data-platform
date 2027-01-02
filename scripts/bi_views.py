from scripts.gold_model import models
from pathlib import Path
views={}
for t,(_,_,cols,_,_) in models.items():
    selected=[c for c in cols if c not in ('usage_key','balance_key')]
    views[t]='select '+','.join(selected)+',gold_run::text as release_id from gold.'+t
views['kpis']="select run::text release_id,closed_through,metric,value,unit,steward,status from gold.kpis"
views['quality']="""with r as (select distinct run from gold.kpis),
  u as (select 'Gold' as stage,g.run::text batch,g.checks from r join gold.audit g using(run)
  union all select 'Silver',s.run::text,s.checks from r join gold.audit g using(run) join silver.audit s on s.run=g.silver_run
  union all select 'Bronze',b.batch::text,b.checks from r join gold.audit g using(run) join silver.audit s on s.run=g.silver_run join nool.runs b on b.batch=s.bronze_run)
  select stage,batch,coalesce(c->>'rule','control') as rule,c->>'status' as status from u cross join lateral jsonb_array_elements(u.checks) c"""
views['issues']="""select e.rule,e.steward,count(*) as affected from silver.exceptions e
join gold.audit g on e.run=g.silver_run where g.run=(select run from gold.kpis limit 1) group by 1,2"""
views['release']="""select g.run::text release_id,s.run::text silver_id,b.batch::text bronze_id,
 b.closed_through,g.finished at time zone 'Africa/Cairo' as published_cairo,g.status,g.revision
 from gold.audit g join silver.audit s on g.silver_run=s.run join nool.runs b on s.bronze_run=b.batch
 where g.run=(select run from gold.kpis limit 1)"""
views['catalog']="""select c.metric,c.steward,c.unit,c.formula,c.revision from gold.kpi_catalog c
where c.revision=(select revision from marts.nool_release)"""
if __name__=='__main__':
    print('begin; grant usage on schema marts to nool_pipeline;')
    for name,q in views.items():
        print(f'create or replace view marts.nool_{name} as {q}; revoke all on marts.nool_{name} from public; grant select on marts.nool_{name} to bi_user,nool_pipeline;')
    print('commit;')

