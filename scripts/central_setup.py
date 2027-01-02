"""One-time cutover, with source preserved for verification."""
from migration.utils.db import get_connection

with get_connection('odoo_sim') as o, get_connection('factory_operations_sim') as f:
    o.execute("select pg_advisory_xact_lock(20260101)")
    f.execute("set transaction isolation level repeatable read read only")
    tables=o.execute("""select n.nspname,c.relname,array_agg(a.attname::text order by k.pos)
       from pg_class c join pg_namespace n on n.oid=c.relnamespace
       join pg_index i on i.indrelid=c.oid and i.indisprimary
       cross join lateral unnest(i.indkey) with ordinality k(num,pos)
       join pg_attribute a on a.attrelid=c.oid and a.attnum=k.num
       where n.nspname in ('odoo_sim','factory') group by 1,2 order by 1,2""").fetchall()
    if len(tables)!=26:
        raise RuntimeError('Unexpected scope')
    o.execute("""CREATE TABLE governance.nool_sources(src text primary key, keys text[], columns_spec jsonb);
    CREATE TABLE governance.nool_events(eid bigint generated always as identity primary key,
      src text, op text, prior_key jsonb, new_key jsonb, payload jsonb, changed_at timestamptz default clock_timestamp());
    CREATE FUNCTION governance.nool_capture() returns trigger language plpgsql security definer
    set search_path=pg_catalog as $$
    declare s text:=tg_table_schema||'.'||tg_table_name; k text[]; b jsonb; a jsonb;
    begin
      if tg_op='TRUNCATE' then raise exception 'Central tables require tracked deletes'; end if;
      select keys into strict k from governance.nool_sources where src=s;
      select jsonb_object_agg(x,to_jsonb(old)->x) into b from unnest(k) x where tg_op!='INSERT';
      select jsonb_object_agg(x,to_jsonb(new)->x) into a from unnest(k) x where tg_op!='DELETE';
      insert into governance.nool_events(src,op,prior_key,new_key,payload) values(s,tg_op,b,a,to_jsonb(new));
      return null;
    end $$;
    revoke all on function governance.nool_capture() from public;""")
    for schema,t,k in tables:
        src=schema+'.'+t
        if schema=='factory':
            q=f"select * from {src} order by "+','.join(k)
            rows=f.execute(q).fetchall()
            if rows!=o.execute(q).fetchall():
                raise RuntimeError(src)
            print(src,len(rows))
        o.execute("""insert into governance.nool_sources select %s,%s,jsonb_agg(jsonb_build_array(attname,atttypid::int,atttypmod,attnotnull) order by attnum)
          from pg_attribute where attrelid=%s::regclass and attnum>0 and not attisdropped""",(src,k,src))
        o.execute(f"""create trigger nool_changes after insert or update or delete on {src}
        for each row execute function governance.nool_capture();
        create trigger nool_truncate before truncate on {src} for each statement execute function governance.nool_capture()""")
