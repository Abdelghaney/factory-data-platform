CREATE TABLE IF NOT EXISTS mapping.aliases (
    domain text NOT NULL, alias text NOT NULL, canonical text NOT NULL,
    state text NOT NULL CHECK (state IN ('ACTIVE','PENDING','BLOCKED')),
    PRIMARY KEY (domain,alias)
);
CREATE TABLE IF NOT EXISTS audit.dq_runs (
    id uuid PRIMARY KEY, bronze_run uuid NOT NULL REFERENCES audit.runs,
    started_at timestamptz DEFAULT clock_timestamp(), finished_at timestamptz,
    status text NOT NULL CHECK(status IN ('RUNNING','SUCCESS','FAILED')),
    rules_version text NOT NULL, mapping_snapshot jsonb, error_message text
);
CREATE TABLE IF NOT EXISTS audit.dq_decisions (
    run_id uuid REFERENCES audit.dq_runs, dataset text, record_id bigint,
    batch_id uuid NOT NULL REFERENCES audit.ingestion_logs,
    decision text NOT NULL CHECK(decision IN ('READY','REVIEW','REJECT','DUPLICATE','OVERLAP')),
    reasons jsonb NOT NULL, changes jsonb NOT NULL,
    PRIMARY KEY(run_id,dataset,record_id)
);
CREATE OR REPLACE VIEW audit.dq_summary AS
 SELECT run_id,dataset,count(*) AS source_rows,
 count(*) FILTER (WHERE decision='READY') ready,
 count(*) FILTER (WHERE decision='REVIEW') review,
 count(*) FILTER (WHERE decision='REJECT') rejected,
 count(*) FILTER (WHERE decision='DUPLICATE') duplicates,
 count(*) FILTER (WHERE decision='OVERLAP') overlap_count
 FROM audit.dq_decisions GROUP BY run_id,dataset;
CREATE OR REPLACE VIEW audit.dq_current AS
 SELECT d.* FROM audit.dq_decisions d
 WHERE d.run_id=(SELECT id FROM audit.dq_runs
 WHERE status='SUCCESS' AND bronze_run=(SELECT run_id FROM audit.runs
 WHERE status='SUCCESS' ORDER BY finished_at DESC LIMIT 1)
 ORDER BY finished_at DESC LIMIT 1);
CREATE OR REPLACE VIEW quarantine.dq_rejected AS
 SELECT * FROM audit.dq_current WHERE decision='REJECT';
CREATE OR REPLACE VIEW reconciliation.dq_review AS
 SELECT * FROM audit.dq_current WHERE decision IN ('REVIEW','OVERLAP','DUPLICATE');
CREATE TABLE IF NOT EXISTS mapping.city_suggestions (
    run_id uuid REFERENCES audit.dq_runs, alias text, example text NOT NULL,
    affected int NOT NULL, candidate text, similarity numeric(6,5),
    alternative text, alternative_similarity numeric(6,5),
    PRIMARY KEY(run_id,alias)
);

CREATE OR REPLACE VIEW mapping.customer_preview AS
 SELECT c.customer_id, c.city AS original_city,
 CASE WHEN d.reasons ? 'UNMAPPED:city' THEN NULL
      ELSE coalesce(d.changes->>'city',c.city) END AS mapped_city,
 s.candidate,s.similarity,s.alternative,s.alternative_similarity,
 s.alias,d.decision,d.reasons,d.run_id
 FROM audit.dq_current d
 JOIN bronze.customers_current c ON c._record_id=d.record_id
 LEFT JOIN mapping.city_suggestions s ON s.run_id=d.run_id AND s.example=c.city
 WHERE d.dataset='customers';
