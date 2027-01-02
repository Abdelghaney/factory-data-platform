"""Run manually from repo root with PYTHONPATH=. No committed test rows."""
from migration.utils.db import get_connection
from scripts.central_cdc import replay,connect
from uuid import uuid4

def test_capture():
    with get_connection('odoo_sim') as o,connect('factory_dw') as d:
        try:
            o.execute("""create table factory.nool_probe(id int primary key, qty int);
            insert into governance.nool_sources values('factory.nool_probe',array['id'],null);
            create trigger probe after insert or update or delete on factory.nool_probe
            for each row execute function governance.nool_capture()""")
            for statement,expected in [
                ('insert into factory.nool_probe values(1,5)',[(1,5)]),
                ('update factory.nool_probe set id=2,qty=6',[(2,6)]),
                ('delete from factory.nool_probe',[])]:
                o.execute(statement)
                events=replay(o,d,uuid4(),False)
                assert events.get('factory.nool_probe')==1
                assert d.execute("""select (pk->>'id')::int,(payload->>'qty')::int
                    from nool.bronze where src='factory.nool_probe'""").fetchall()==expected
                assert not replay(o,d,uuid4(),False)
            print('Insert, PK update, delete and retry passed')
        finally:
            d.rollback()
            o.rollback()
if __name__=='__main__':
    test_capture()
