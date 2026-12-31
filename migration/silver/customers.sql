-- One row per source and customer. Keep invalidated keys for historical joins.
CREATE TABLE IF NOT EXISTS silver.customers (
    source_system text NOT NULL,
    customer_id text NOT NULL CHECK (btrim(customer_id) <> ''),
    customer_name text NOT NULL,
    customer_type text NOT NULL,
    raw_city text,
    city text,
    city_source text NOT NULL CHECK (city_source IN ('NOOL','EXCEL','PENDING')),
    city_update_record_id bigint REFERENCES bronze.customer_updates(_record_id),
    quality_status text NOT NULL CHECK (quality_status IN ('READY','REVIEW')),
    review_reasons jsonb NOT NULL,
    bronze_record_id bigint NOT NULL REFERENCES bronze.customers(_record_id),
    bronze_batch_id uuid NOT NULL REFERENCES audit.ingestion_logs(batch_id),
    dq_run_id uuid NOT NULL REFERENCES audit.dq_runs(id),
    is_active boolean NOT NULL DEFAULT true,
    changed_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    PRIMARY KEY (source_system, customer_id),
    CHECK ((quality_status = 'REVIEW') = (city IS NULL)),
    CHECK ((city_source = 'EXCEL') = (city_update_record_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS audit.customer_publications (
    publication_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dq_run_id uuid NOT NULL REFERENCES audit.dq_runs(id),
    published_at timestamptz DEFAULT clock_timestamp(),
    source_rows bigint NOT NULL, ready bigint NOT NULL, review bigint NOT NULL,
    excluded bigint NOT NULL, inserted bigint NOT NULL, updated bigint NOT NULL,
    deactivated bigint NOT NULL, unchanged bigint NOT NULL,
    CHECK (source_rows = ready + review + excluded),
    CHECK (ready + review = inserted + updated + unchanged)
);

CREATE TEMP TABLE customer_input ON COMMIT DROP AS
SELECT c._record_id, c._batch_id, c.city AS raw_city,
       coalesce(d.changes->>'customer_id', c.customer_id) AS customer_id,
       coalesce(d.changes->>'customer_name', c.customer_name) AS customer_name,
       coalesce(d.changes->>'customer_type', c.customer_type) AS customer_type,
       CASE WHEN d.decision = 'READY' THEN coalesce(d.changes->>'city', c.city) END AS city,
       (d.changes->>'update_record_id')::bigint AS update_id,
       d.run_id, d.decision, d.reasons,
       (d.decision = 'READY' OR
        (d.decision = 'REVIEW' AND d.reasons <> '[]'::jsonb
          AND d.reasons <@ '["UNMAPPED:city","CITY_UNRESOLVED"]'::jsonb)) AS eligible
FROM bronze.customers_current c
LEFT JOIN audit.dq_current d
  ON d.dataset = 'customers' AND d.record_id = c._record_id AND d.batch_id = c._batch_id;

-- Abort before publication if the quality snapshot is incomplete or inconsistent.
DO $$
DECLARE
    expected bigint;
BEGIN
    SELECT l.source_row_count INTO STRICT expected
    FROM audit.ingestion_logs l JOIN audit.dq_runs q ON q.bronze_run = l.run_id
    WHERE q.id = (SELECT run_id FROM customer_input LIMIT 1)
      AND l.dataset_name = 'customers' AND l.status = 'SUCCESS';

    IF expected = 0 OR expected <> (SELECT count(*) FROM customer_input)
       OR EXISTS (SELECT FROM customer_input WHERE decision IS NULL)
       OR expected <> (SELECT count(*) FROM audit.dq_current WHERE dataset = 'customers') THEN
        RAISE EXCEPTION 'Incomplete Bronze or customer quality snapshot';
    END IF;
    IF EXISTS (
        SELECT FROM customer_input c
        WHERE c.eligible AND c.update_id IS NOT NULL AND NOT EXISTS (
            SELECT FROM bronze.customer_updates_current u
            JOIN audit.dq_current d ON d.dataset = 'customer_updates'
              AND d.record_id = u._record_id AND d.batch_id = u._batch_id
            WHERE u._record_id = c.update_id AND d.run_id = c.run_id
              AND d.decision = 'READY'
              AND coalesce(d.changes->>'customer_id',u.customer_id) = c.customer_id
              AND coalesce(d.changes->>'city',u.city) = c.city
        )
    ) THEN
        RAISE EXCEPTION 'Unverified Excel update';
    END IF;
END $$;

CREATE TEMP TABLE customer_delta ON COMMIT DROP AS
SELECT c.*,
       CASE WHEN c.city IS NULL THEN 'PENDING'
            WHEN c.update_id IS NOT NULL THEN 'EXCEL' ELSE 'NOOL' END AS city_source,
       CASE WHEN s.customer_id IS NULL THEN 'INSERT'
            WHEN NOT s.is_active OR
                 (s.bronze_record_id,s.customer_name,s.customer_type,s.city,
                  s.city_update_record_id,s.quality_status,s.review_reasons)
                 IS DISTINCT FROM
                 (c._record_id,c.customer_name,c.customer_type,c.city,
                  c.update_id,c.decision,c.reasons) THEN 'UPDATE'
            ELSE 'SAME' END AS action
FROM customer_input c LEFT JOIN silver.customers s
  ON s.source_system='NOOL' AND s.customer_id=c.customer_id
WHERE c.eligible;

ALTER TABLE customer_delta ADD PRIMARY KEY (customer_id);

INSERT INTO silver.customers
    (source_system,customer_id,customer_name,customer_type,raw_city,city,city_source,
     city_update_record_id,quality_status,review_reasons,bronze_record_id,bronze_batch_id,dq_run_id)
SELECT 'NOOL',customer_id,customer_name,customer_type,raw_city,city,city_source,
       update_id,decision,reasons,_record_id,_batch_id,run_id
FROM customer_delta WHERE action <> 'SAME'
ON CONFLICT (source_system,customer_id) DO UPDATE SET
    customer_name=excluded.customer_name, customer_type=excluded.customer_type,
    raw_city=excluded.raw_city, city=excluded.city, city_source=excluded.city_source,
    city_update_record_id=excluded.city_update_record_id,
    quality_status=excluded.quality_status, review_reasons=excluded.review_reasons,
    bronze_record_id=excluded.bronze_record_id, bronze_batch_id=excluded.bronze_batch_id,
    dq_run_id=excluded.dq_run_id, is_active=true, changed_at=transaction_timestamp();

WITH retired AS (
    UPDATE silver.customers s SET is_active=false, changed_at=transaction_timestamp(),
        dq_run_id=(SELECT run_id FROM customer_input LIMIT 1)
    WHERE source_system='NOOL' AND is_active AND NOT EXISTS
        (SELECT FROM customer_delta c WHERE c.customer_id=s.customer_id)
    RETURNING customer_id
)
INSERT INTO audit.customer_publications
    (dq_run_id,source_rows,ready,review,excluded,inserted,updated,deactivated,unchanged)
SELECT (SELECT run_id FROM customer_input LIMIT 1), (SELECT count(*) FROM customer_input),
       count(*) FILTER (WHERE decision='READY'), count(*) FILTER (WHERE decision='REVIEW'),
       (SELECT count(*) FROM customer_input WHERE NOT eligible),
       count(*) FILTER (WHERE action='INSERT'), count(*) FILTER (WHERE action='UPDATE'),
       (SELECT count(*) FROM retired), count(*) FILTER (WHERE action='SAME')
FROM customer_delta;
