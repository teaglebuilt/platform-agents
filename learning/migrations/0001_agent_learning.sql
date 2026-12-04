-- agent_learning: application-owned records for the improvement loop.
-- Source: homelab/.ai/stories/improvement-loop.md §5, aligned with
-- learning/contracts/event.schema.json (schema_version 1).
--
-- Applied by CI/GitOps under a dedicated role, never by agent-issued SQL.
-- Separate from the agentevals run-history schema.

BEGIN;

CREATE SCHEMA IF NOT EXISTS agent_learning;

-- Idempotency: one row per event_id, inserted in the same transaction as the
-- execution it describes. A replayed event_id is a no-op.
CREATE TABLE agent_learning.ingested_events (
  event_id     UUID PRIMARY KEY,
  event_type   TEXT NOT NULL,
  run_id       UUID NOT NULL,
  received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  payload      JSONB NOT NULL
);

CREATE TABLE agent_learning.executions (
  run_id              UUID PRIMARY KEY,
  agent               TEXT NOT NULL,
  namespace           TEXT NOT NULL,
  repository          TEXT NOT NULL,
  -- A2A, OTel and our run_id are distinct; store each explicitly.
  task_id             TEXT,
  context_id          TEXT,
  trace_id            TEXT CHECK (trace_id ~ '^[0-9a-f]{32}$'),
  agent_revision_kind TEXT NOT NULL CHECK (agent_revision_kind IN ('source_git', 'oci_digest')),
  agent_revision      TEXT NOT NULL,
  agent_revision_dirty BOOLEAN NOT NULL DEFAULT false,
  model               TEXT,
  eval_suite          TEXT NOT NULL,
  eval_case           TEXT NOT NULL,
  eval_set_sha256     TEXT NOT NULL CHECK (eval_set_sha256 ~ '^[0-9a-f]{64}$'),
  task_state          TEXT CHECK (task_state IN
    ('TASK_STATE_COMPLETED', 'TASK_STATE_FAILED', 'TASK_STATE_CANCELED', 'TASK_STATE_REJECTED')),
  failed_stage        TEXT CHECK (failed_stage IN ('invoke', 'export', 'score', 'assert')),
  evaluation_status   TEXT NOT NULL CHECK (evaluation_status IN ('passed', 'failed', 'error', 'missing')),
  evaluation_metrics  JSONB NOT NULL DEFAULT '[]'::jsonb,
  started_at          TIMESTAMPTZ NOT NULL,
  finished_at         TIMESTAMPTZ NOT NULL,
  trace_sha256        TEXT,
  score_sha256        TEXT,
  artifact_uri        TEXT,
  UNIQUE (agent, context_id)
);

CREATE INDEX executions_agent_finished_idx
  ON agent_learning.executions (agent, finished_at DESC);
CREATE INDEX executions_unresolved_idx
  ON agent_learning.executions (agent, eval_suite)
  WHERE evaluation_status <> 'passed' OR failed_stage IS NOT NULL;

-- Independent verdicts about a run. Multiple sources may judge the same run;
-- an agent's own report is never a source.
CREATE TABLE agent_learning.feedback (
  feedback_id  UUID PRIMARY KEY,
  run_id       UUID NOT NULL REFERENCES agent_learning.executions (run_id),
  source       TEXT NOT NULL CHECK (source IN
    ('outcome_verifier', 'human', 'agentevals', 'monitoring')),
  category     TEXT NOT NULL,
  severity     TEXT NOT NULL CHECK (severity IN ('info', 'low', 'medium', 'high', 'critical')),
  verdict      TEXT NOT NULL CHECK (verdict IN ('passed', 'failed', 'unknown')),
  verifier     TEXT,
  evidence_uri TEXT,
  explanation  TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  -- A pass must name its verifier and carry evidence.
  CHECK (verdict <> 'passed' OR (verifier IS NOT NULL AND evidence_uri IS NOT NULL))
);

CREATE INDEX feedback_run_idx ON agent_learning.feedback (run_id);

CREATE TABLE agent_learning.proposals (
  proposal_id        UUID PRIMARY KEY,
  agent              TEXT NOT NULL,
  category           TEXT NOT NULL,
  hypothesis         TEXT NOT NULL,
  source_runs        JSONB NOT NULL DEFAULT '[]'::jsonb,
  state              TEXT NOT NULL CHECK (state IN
    ('triaged', 'proposed', 'evaluating', 'needs_review',
     'approved', 'rejected', 'deployed', 'reverted')),
  github_pr_url      TEXT,
  base_revision      TEXT,
  candidate_revision TEXT,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Append-only audit of proposal state changes.
CREATE TABLE agent_learning.proposal_transitions (
  proposal_id UUID NOT NULL REFERENCES agent_learning.proposals (proposal_id),
  from_state  TEXT,
  to_state    TEXT NOT NULL,
  actor       TEXT NOT NULL,
  reason      TEXT,
  at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX proposal_transitions_idx
  ON agent_learning.proposal_transitions (proposal_id, at);

CREATE TABLE agent_learning.experiments (
  experiment_id        UUID PRIMARY KEY,
  proposal_id          UUID NOT NULL REFERENCES agent_learning.proposals (proposal_id),
  baseline_revision    TEXT NOT NULL,
  candidate_revision   TEXT NOT NULL,
  eval_set_sha256      TEXT NOT NULL CHECK (eval_set_sha256 ~ '^[0-9a-f]{64}$'),
  trials_per_case      INTEGER NOT NULL DEFAULT 3 CHECK (trials_per_case >= 1),
  baseline_result_uri  TEXT,
  candidate_result_uri TEXT,
  outcome              TEXT NOT NULL CHECK (outcome IN
    ('queued', 'passed', 'failed', 'inconclusive')),
  report_uri           TEXT,
  created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Global pause for propose/observe (story §15). Evals keep running when paused.
CREATE TABLE agent_learning.control (
  id         BOOLEAN PRIMARY KEY DEFAULT true CHECK (id),
  paused     BOOLEAN NOT NULL DEFAULT false,
  reason     TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO agent_learning.control (id) VALUES (true);

-- Ingest one schema_version 1 event idempotently. Returns false for a replay.
-- n8n workflow A calls this instead of writing tables directly.
CREATE FUNCTION agent_learning.ingest_event(e JSONB)
RETURNS BOOLEAN
LANGUAGE plpgsql
AS $$
BEGIN
  IF (e ->> 'schema_version')::int IS DISTINCT FROM 1
     OR e ->> 'event_type' IS DISTINCT FROM 'agent.execution.completed' THEN
    RAISE EXCEPTION 'unsupported event: schema_version=%, event_type=%',
      e ->> 'schema_version', e ->> 'event_type';
  END IF;

  INSERT INTO agent_learning.ingested_events (event_id, event_type, run_id, payload)
  VALUES ((e ->> 'event_id')::uuid, e ->> 'event_type', (e ->> 'run_id')::uuid, e)
  ON CONFLICT (event_id) DO NOTHING;
  IF NOT FOUND THEN
    RETURN false;
  END IF;

  INSERT INTO agent_learning.executions (
    run_id, agent, namespace, repository, task_id, context_id, trace_id,
    agent_revision_kind, agent_revision, agent_revision_dirty, model,
    eval_suite, eval_case, eval_set_sha256, task_state, failed_stage,
    evaluation_status, evaluation_metrics, started_at, finished_at,
    trace_sha256, score_sha256
  ) VALUES (
    (e ->> 'run_id')::uuid, e ->> 'agent', e ->> 'namespace', e ->> 'repository',
    e ->> 'task_id', e ->> 'context_id', e ->> 'trace_id',
    e #>> '{agent_revision,kind}', e #>> '{agent_revision,value}',
    COALESCE((e #>> '{agent_revision,dirty}')::boolean, false), e ->> 'model',
    e ->> 'eval_suite', e ->> 'eval_case', e ->> 'eval_set_sha256',
    e ->> 'task_state', e ->> 'failed_stage',
    e #>> '{evaluation,status}', COALESCE(e #> '{evaluation,metrics}', '[]'::jsonb),
    (e ->> 'started_at')::timestamptz, (e ->> 'finished_at')::timestamptz,
    e #>> '{artifacts,trace_sha256}', e #>> '{artifacts,score_sha256}'
  );

  -- Record the agentevals verdict as feedback; independent verification is
  -- stored only when a verifier actually produced it.
  INSERT INTO agent_learning.feedback (feedback_id, run_id, source, category, severity, verdict, explanation)
  VALUES (
    gen_random_uuid(), (e ->> 'run_id')::uuid, 'agentevals', 'trace_score',
    CASE WHEN e #>> '{evaluation,status}' = 'passed' THEN 'info' ELSE 'medium' END,
    CASE e #>> '{evaluation,status}' WHEN 'passed' THEN 'passed' WHEN 'failed' THEN 'failed' ELSE 'unknown' END,
    'evaluation.status=' || (e #>> '{evaluation,status}')
      || COALESCE(', failed_stage=' || (e ->> 'failed_stage'), '')
  );

  IF e #>> '{verification,status}' <> 'unknown' THEN
    INSERT INTO agent_learning.feedback (
      feedback_id, run_id, source, category, severity, verdict, verifier, evidence_uri
    ) VALUES (
      gen_random_uuid(), (e ->> 'run_id')::uuid, 'outcome_verifier', 'outcome',
      CASE WHEN e #>> '{verification,status}' = 'passed' THEN 'info' ELSE 'medium' END,
      e #>> '{verification,status}', e #>> '{verification,verifier}', e #>> '{verification,evidence_uri}'
    );
  END IF;

  RETURN true;
END;
$$;

COMMIT;
