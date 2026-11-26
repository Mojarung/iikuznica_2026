CREATE TABLE IF NOT EXISTS knowledge_versions (
    version text PRIMARY KEY,
    extractor text NOT NULL,
    expected_pages integer NOT NULL CHECK (expected_pages > 0),
    active boolean NOT NULL DEFAULT false,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    indexed_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS knowledge_one_active
    ON knowledge_versions (active) WHERE active;
ALTER TABLE knowledge_versions ADD COLUMN IF NOT EXISTS requested_at timestamptz NOT NULL DEFAULT clock_timestamp();

CREATE TABLE IF NOT EXISTS knowledge_documents (
    version text NOT NULL REFERENCES knowledge_versions (version),
    manual_id text NOT NULL,
    sha256 text NOT NULL,
    expected_pages integer NOT NULL CHECK (expected_pages > 0),
    indexed_pages integer NOT NULL DEFAULT 0,
    PRIMARY KEY (version, manual_id)
);

CREATE TABLE IF NOT EXISTS knowledge_pages (
    version text NOT NULL,
    manual_id text NOT NULL,
    pdf_page integer NOT NULL CHECK (pdf_page > 0),
    status text NOT NULL CHECK (status IN ('indexed', 'excluded')),
    reason text,
    fragment_count integer NOT NULL CHECK (fragment_count >= 0),
    PRIMARY KEY (version, manual_id, pdf_page),
    FOREIGN KEY (version, manual_id) REFERENCES knowledge_documents (version, manual_id)
);
