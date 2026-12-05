ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS workspace_id TEXT NOT NULL DEFAULT 'default';

CREATE INDEX IF NOT EXISTS documents_workspace_status_idx
    ON documents(workspace_id, status);
