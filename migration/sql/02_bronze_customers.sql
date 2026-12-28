CREATE TABLE IF NOT EXISTS bronze.customers (

    _record_id BIGINT
        GENERATED ALWAYS AS IDENTITY
        PRIMARY KEY,

    customer_id TEXT,

    customer_name TEXT,

    customer_type TEXT,

    city TEXT,

    _batch_id UUID NOT NULL,

    _source_file TEXT NOT NULL,

    _source_sheet TEXT NOT NULL,

    _source_row INTEGER NOT NULL,

    _ingested_at TIMESTAMPTZ
        NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_customers_batch
        FOREIGN KEY (_batch_id)
        REFERENCES audit.ingestion_logs(batch_id),

    CONSTRAINT uq_customers_source_row
        UNIQUE (
            _batch_id,
            _source_sheet,
            _source_row
        )
);