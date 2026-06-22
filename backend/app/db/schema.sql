-- Authoritative primary store: one row per distinct search query and its all-time count.
CREATE TABLE IF NOT EXISTS searches (
    query TEXT PRIMARY KEY,
    count BIGINT NOT NULL DEFAULT 0
);

-- Left-anchored prefix lookups (`query LIKE 'ip%'`) are index-backed only when the
-- index uses text_pattern_ops (otherwise a non-C locale collation prevents its use).
CREATE INDEX IF NOT EXISTS idx_searches_query_prefix
    ON searches (query text_pattern_ops);

-- Helps ORDER BY count DESC scans for global top-N (trending fallback / warmup).
CREATE INDEX IF NOT EXISTS idx_searches_count_desc
    ON searches (count DESC);
