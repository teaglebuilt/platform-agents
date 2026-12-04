-- Signed ingestion: n8n passes the raw webhook body and headers; Postgres checks
-- the HMAC and freshness, so the webhook secret never lives in n8n.
--
-- Roles (created outside migrations, e.g. CNPG managed roles):
--   agent_learning         owner; applies migrations; sets webhook keys
--   agent_learning_ingest  n8n login; may only EXECUTE ingest_signed

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Owner-only. Two active keys allow rotation without dropped events.
CREATE TABLE agent_learning.webhook_keys (
  key_id     TEXT PRIMARY KEY,
  secret     TEXT NOT NULL CHECK (length(secret) >= 32),
  active     BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
REVOKE ALL ON agent_learning.webhook_keys FROM PUBLIC;

CREATE FUNCTION agent_learning.set_webhook_key(p_key_id TEXT, p_secret TEXT)
RETURNS VOID
LANGUAGE sql
SET search_path = pg_catalog, agent_learning
AS $$
  INSERT INTO agent_learning.webhook_keys (key_id, secret, active)
  VALUES (p_key_id, p_secret, true)
  ON CONFLICT (key_id) DO UPDATE SET secret = EXCLUDED.secret, active = true, created_at = now();
$$;

-- Returns 'inserted', 'duplicate', or raises (bad signature, stale, invalid).
-- body must be the exact bytes that were signed: "<ts>.<body>".
CREATE FUNCTION agent_learning.ingest_signed(
  p_body TEXT,
  p_timestamp TEXT,
  p_signature TEXT,
  p_max_skew_seconds INTEGER DEFAULT 300
)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, agent_learning
AS $$
DECLARE
  ts BIGINT;
  provided TEXT := lower(regexp_replace(coalesce(p_signature, ''), '^sha256=', ''));
  matched BOOLEAN;
BEGIN
  IF p_timestamp !~ '^[0-9]{1,12}$' THEN
    RAISE EXCEPTION 'invalid timestamp' USING ERRCODE = '22023';
  END IF;
  ts := p_timestamp::bigint;
  IF abs(extract(epoch FROM now())::bigint - ts) > p_max_skew_seconds THEN
    RAISE EXCEPTION 'stale timestamp' USING ERRCODE = '22023';
  END IF;

  SELECT EXISTS (
    SELECT 1 FROM agent_learning.webhook_keys k
    WHERE k.active
      AND encode(hmac(p_timestamp || '.' || p_body, k.secret, 'sha256'), 'hex') = provided
  ) INTO matched;
  IF NOT matched THEN
    RAISE EXCEPTION 'bad signature' USING ERRCODE = '28000';
  END IF;

  IF agent_learning.ingest_event(p_body::jsonb) THEN
    RETURN 'inserted';
  END IF;
  RETURN 'duplicate';
END;
$$;

-- Only the signed path is callable by the ingest role.
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA agent_learning FROM PUBLIC;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_learning_ingest') THEN
    GRANT USAGE ON SCHEMA agent_learning TO agent_learning_ingest;
    GRANT EXECUTE ON FUNCTION agent_learning.ingest_signed(TEXT, TEXT, TEXT, INTEGER)
      TO agent_learning_ingest;
  END IF;
END;
$$;

COMMIT;
