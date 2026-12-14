CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS maintidoc_elements (
    point_id UUID PRIMARY KEY,
    document_id TEXT NOT NULL,
    version TEXT NOT NULL,
    page INTEGER NOT NULL CHECK (page > 0),
    element_id TEXT NOT NULL,
    element_type TEXT NOT NULL,
    family TEXT NOT NULL,
    equipment_id TEXT,
    access_groups TEXT[] NOT NULL CHECK (cardinality(access_groups) > 0),
    text_content TEXT NOT NULL DEFAULT '',
    object_key TEXT,
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_maintidoc_elements_doc
    ON maintidoc_elements(document_id, version, page);
CREATE INDEX IF NOT EXISTS idx_maintidoc_elements_groups
    ON maintidoc_elements USING GIN(access_groups);

CREATE TABLE IF NOT EXISTS maintidoc_element_vectors (
    point_id UUID PRIMARY KEY REFERENCES maintidoc_elements(point_id) ON DELETE CASCADE,
    text_embedding vector(1024) NOT NULL,
    visual_embedding vector(512) NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_maintidoc_vectors_text_hnsw
    ON maintidoc_element_vectors USING hnsw (text_embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_maintidoc_vectors_visual_hnsw
    ON maintidoc_element_vectors USING hnsw (visual_embedding vector_cosine_ops);
