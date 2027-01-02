"""Integration smoke tests. Run with python -m scripts.test_silver_rollback."""
from uuid import uuid4
from scripts.silver import connect,quality,transform,spec

def test_silver():
    with connect('factory_dw') as d, d.transaction(force_rollback=True):
        d.execute('select pg_advisory_xact_lock(20270102)')
        d.execute('set local search_path=pg_catalog,silver')
        bronze=d.execute("select batch from nool.runs order by finished desc limit 1").fetchone()[0]
        src='factory.production'
        def check(rule,ok,n=None,warn=False):
            if not ok and not warn:
                raise ValueError(rule)
        key,good=d.execute("select source_key,good from silver.production order by id limit 1").fetchone()
        from psycopg.types.json import Jsonb
        key=Jsonb(key)
        try:
            with d.transaction():
                d.execute("""update nool.bronze set payload=jsonb_set(payload,'{good}','-1')
                             where src=%s and pk=%s""",(src,key))
                run=uuid4()
                transform(d,src,spec[src],run,bronze,check)
                assert d.execute('select good from production where source_key=%s',(key,)).fetchone()==(-1,)
                quality(d,run,check)
                raise AssertionError('Invalid production published')
        except ValueError as exc:
            assert str(exc)=='production yield',str(exc)
        assert d.execute('select good from production where source_key=%s',(key,)).fetchone()==(good,)
        assert not d.execute('select from silver.changes where run=%s',(run,)).fetchone()
        print('Invalid yield blocked and prior version restored')
        src='odoo_sim.res_partner'
        run=uuid4()
        d.execute("""delete from nool.bronze where src=%s and pk=(select pk from nool.bronze where src=%s order by pk limit 1)""",(src,src))
        d.execute('update nool.lineage set records=records-1 where src=%s and batch=%s',(src,bronze))
        transform(d,src,spec[src],run,bronze,check)
        assert d.execute("select count(*) from silver.changes where run=%s and action='DELETE'",(run,)).fetchone()==(1,)
        print('Deletion captured. Rolling back all test changes.')

if __name__=='__main__':
    test_silver()

