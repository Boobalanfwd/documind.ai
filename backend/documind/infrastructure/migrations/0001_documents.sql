CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY,
    owner_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    media_type TEXT NOT NULL,
    byte_size BIGINT NOT NULL CHECK (byte_size > 0),
    sha256 CHAR(64) NOT NULL,
    object_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('UPLOADED','QUEUED','EXTRACTING','CHUNKING','EMBEDDING','INDEXING','INDEXED','FAILED','DELETING')),
    generation INTEGER NOT NULL DEFAULT 1,
    progress SMALLINT NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    error_code TEXT,
    parser_name TEXT,
    chunk_count INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(owner_id, sha256)
);
CREATE INDEX IF NOT EXISTS documents_owner_status_idx ON documents(owner_id, status);
CREATE TABLE IF NOT EXISTS ingestion_outbox (
    id BIGSERIAL PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(id),
    generation INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    dispatched_at TIMESTAMPTZ,
    UNIQUE(document_id, generation)
);
