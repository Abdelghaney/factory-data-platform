CREATE TABLE IF NOT EXISTS audit.ingestion_logs (

    batch_id UUID PRIMARY KEY,

    dataset_name TEXT NOT NULL,

    source_file TEXT NOT NULL,

    file_hash CHAR(64) NOT NULL,

    source_row_count BIGINT,

    loaded_row_count BIGINT DEFAULT 0,

    status VARCHAR(20) NOT NULL,

    started_at TIMESTAMPTZ
        NOT NULL DEFAULT CURRENT_TIMESTAMP,

    finished_at TIMESTAMPTZ,

    error_message TEXT,

    CONSTRAINT valid_ingestion_status
        CHECK (
            status IN (
                'RUNNING',
                'SUCCESS',
                'FAILED'
            )
        )
);


CREATE UNIQUE INDEX IF NOT EXISTS
    uq_successful_ingestion
ON audit.ingestion_logs (
    dataset_name,
    file_hash
)
WHERE status = 'SUCCESS';