-- ingest_event wrote agentevals passes without a verifier or evidence, which the
-- feedback CHECK forbids, so every passing run was rejected (HTTP 422). Record
-- agentevals as the verifier and the score file's hash as the evidence.

BEGIN;

CREATE OR REPLACE FUNCTION agent_learning.ingest_event(e JSONB)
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
  -- The score file is the evidence: a pass without one still violates the
  -- feedback CHECK and is rejected.
  INSERT INTO agent_learning.feedback (
    feedback_id, run_id, source, category, severity, verdict, verifier, evidence_uri, explanation
  ) VALUES (
    gen_random_uuid(), (e ->> 'run_id')::uuid, 'agentevals', 'trace_score',
    CASE WHEN e #>> '{evaluation,status}' = 'passed' THEN 'info' ELSE 'medium' END,
    CASE e #>> '{evaluation,status}' WHEN 'passed' THEN 'passed' WHEN 'failed' THEN 'failed' ELSE 'unknown' END,
    'agentevals', 'sha256:' || (e #>> '{artifacts,score_sha256}'),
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
