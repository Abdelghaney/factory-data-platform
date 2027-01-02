from datetime import timedelta
from pathlib import Path
import pendulum
from airflow import DAG
from airflow.operators.bash import BashOperator

root=Path(__file__).resolve().parents[1]
with DAG('nool_odoo_cdc',start_date=pendulum.datetime(2027,1,2,3,15,tz='Africa/Cairo'),
         schedule='15 3 * * *',catchup=False,max_active_runs=1,tags=['NOOL','governance']) as dag:
    def task(name,module):
        return BashOperator(task_id=name,cwd=str(root),
            bash_command='.venv/bin/python -m scripts.'+module,
            env={'NOOL_AIRFLOW_RUN':'{{ run_id }}'},append_env=True,do_xcom_push=False,
            retries=1,retry_delay=timedelta(minutes=2),execution_timeout=timedelta(minutes=30))
    generate=task('generate_odoo','generate_operations')
    bronze=task('check_capture_and_reconcile','central_cdc')
    silver=task('publish_silver','silver')
    gold=task('publish_gold','gold')
    verify=task('verify_delivery','verify_delivery')
    generate >> bronze >> silver >> gold >> verify

