-- 2026-12-07: when a session's scan_log row was last written (its final status). created_at keeps the first
-- write, so a session that went stale and then succeeded on a retry showed only the stale attempt's time.
-- scripts/workflow_health.py reads it for the deadline warning (18:00 UTC the day after the session).
-- Rows written before this migration stay NULL; the check falls back to created_at. Idempotent.
ALTER TABLE scan_log ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;
