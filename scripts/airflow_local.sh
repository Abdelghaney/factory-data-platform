#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
umask 077
export AIRFLOW_HOME="$PWD/.airflow-local"
export AIRFLOW__CORE__DAGS_FOLDER="$PWD/dags" AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__EXECUTOR=SequentialExecutor
exec .venv-airflow/bin/airflow "$@"
