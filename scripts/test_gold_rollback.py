"""Validate the publication gate inside a rollback-only warehouse transaction."""
from scripts.gold import connect,validate

def test_gate():
    with connect('factory_dw') as d,d.transaction(force_rollback=True):
        d.execute("select pg_advisory_xact_lock(20270102)")
        d.execute("set local search_path=pg_catalog,gold")
        run=d.execute('select run from gold.kpis limit 1').fetchone()[0]
        before=d.execute('select sum(net_egp) from fact_sales').fetchone()
        def check(name,ok):
            if not ok:
                raise ValueError(name)
        try:
            with d.transaction():
                d.execute('update fact_sales set net_egp=net_egp+1 where line_key=(select min(line_key) from fact_sales)')
                validate(d,run,check)
                raise AssertionError('Failed to detect invoice mismatch')
        except ValueError as exc:
            assert str(exc)=='invoiced net by order',str(exc)
        assert d.execute('select sum(net_egp) from fact_sales').fetchone()==before
        print('Mismatch blocked and sales restored',before)
if __name__=='__main__':
    test_gate()

