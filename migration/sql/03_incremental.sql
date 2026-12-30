-- A source can legitimately return to an earlier snapshot.
DROP INDEX IF EXISTS audit.uq_successful_ingestion;
CREATE TABLE IF NOT EXISTS audit.runs(
 run_id uuid primary key, started_at timestamptz default clock_timestamp(),
 finished_at timestamptz, status text not null check(status in ('RUNNING','FAILED','SUCCESS')),
 error_message text);
ALTER TABLE audit.ingestion_logs
 ADD COLUMN IF NOT EXISTS run_id uuid references audit.runs,
 ADD COLUMN IF NOT EXISTS inserted_count bigint default 0,
 ADD COLUMN IF NOT EXISTS updated_count bigint default 0,
 ADD COLUMN IF NOT EXISTS deleted_count bigint default 0,
 ADD COLUMN IF NOT EXISTS unchanged_count bigint default 0;
ALTER TABLE audit.ingestion_logs ALTER COLUMN file_hash DROP NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS one_per_run ON audit.ingestion_logs(run_id,dataset_name);
CREATE OR REPLACE VIEW audit.summary AS
 SELECT r.run_id,r.started_at,r.finished_at,r.status,count(l.batch_id) datasets,
 sum(source_row_count) source_rows,sum(loaded_row_count) written,
 sum(inserted_count) inserted,sum(updated_count) updated,sum(deleted_count) deleted,
 sum(unchanged_count) unchanged,r.error_message
 FROM audit.runs r LEFT JOIN audit.ingestion_logs l USING(run_id) GROUP BY r.run_id;
