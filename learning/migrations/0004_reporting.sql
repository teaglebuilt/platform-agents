-- Reporting: experiment trials on executions, read-only views for Grafana and
-- notebooks, and the agent_learning_reader role that reads them.
--
-- "Did the agent improve?" is answered only by experiment_comparison: a
-- baseline and a candidate arm run against the same eval set, several trials
-- per case. revision_pass_rates is for watching trends, not for that claim.

BEGIN;

-- Which experiment arm and trial a run belongs to. No foreign key to
-- experiments: an operator can run an A/B before workflow D records the row.
ALTER TABLE agent_learning.executions
  ADD COLUMN experiment_id  UUID,
  ADD COLUMN experiment_arm TEXT CHECK (experiment_arm IN ('baseline', 'candidate')),
  ADD COLUMN trial          INTEGER CHECK (trial >= 1),
  ADD CONSTRAINT executions_experiment_complete CHECK (
    (experiment_id IS NULL) = (experiment_arm IS NULL)
    AND (experiment_id IS NULL) = (trial IS NULL)
  );

CREATE INDEX executions_experiment_idx
  ON agent_learning.executions (experiment_id, experiment_arm)
  WHERE experiment_id IS NOT NULL;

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
    trace_sha256, score_sha256, experiment_id, experiment_arm, trial
  ) VALUES (
    (e ->> 'run_id')::uuid, e ->> 'agent', e ->> 'namespace', e ->> 'repository',
    e ->> 'task_id', e ->> 'context_id', e ->> 'trace_id',
    e #>> '{agent_revision,kind}', e #>> '{agent_revision,value}',
    COALESCE((e #>> '{agent_revision,dirty}')::boolean, false), e ->> 'model',
    e ->> 'eval_suite', e ->> 'eval_case', e ->> 'eval_set_sha256',
    e ->> 'task_state', e ->> 'failed_stage',
    e #>> '{evaluation,status}', COALESCE(e #> '{evaluation,metrics}', '[]'::jsonb),
    (e ->> 'started_at')::timestamptz, (e ->> 'finished_at')::timestamptz,
    e #>> '{artifacts,trace_sha256}', e #>> '{artifacts,score_sha256}',
    (e #>> '{experiment,id}')::uuid, e #>> '{experiment,arm}', (e #>> '{experiment,trial}')::int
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

-- Runs that say something about the agent. invoke/export/score failures are
-- harness or infrastructure problems: counted separately, never as agent fails.
CREATE VIEW agent_learning.scored_executions AS
SELECT e.*, e.evaluation_status = 'passed' AS passed
FROM agent_learning.executions e
WHERE e.evaluation_status IN ('passed', 'failed')
  AND (e.failed_stage IS NULL OR e.failed_stage = 'assert');

-- Trend view, one row per revision × model × eval set. pass_at_1 weights every
-- case equally; pass_hat_k is the share of cases that passed every trial.
CREATE VIEW agent_learning.revision_pass_rates AS
WITH per_case AS (
  SELECT agent, agent_revision, agent_revision_dirty, model, eval_set_sha256, eval_case,
         count(*) AS trials,
         count(*) FILTER (WHERE passed) AS passes,
         min(finished_at) AS first_run,
         max(finished_at) AS last_run
  FROM agent_learning.scored_executions
  GROUP BY 1, 2, 3, 4, 5, 6
)
SELECT agent, agent_revision, agent_revision_dirty, model, eval_set_sha256,
       count(*)                              AS cases,
       sum(trials)::int                      AS trials,
       min(trials)::int                      AS min_trials_per_case,
       avg(passes::float8 / trials)          AS pass_at_1,
       avg((passes = trials)::int::float8)   AS pass_hat_k,
       min(first_run)                        AS first_run,
       max(last_run)                         AS last_run
FROM per_case
GROUP BY 1, 2, 3, 4, 5;

-- One row per experiment arm. The Wilson interval treats trials as
-- independent, which repeated trials of one case are not, so read it as a
-- lower bound on the uncertainty. The validity columns must be 1/1/0 for the
-- comparison to mean anything.
CREATE VIEW agent_learning.experiment_arms AS
WITH arm_runs AS (
  SELECT e.experiment_id, e.experiment_arm, e.eval_case, e.agent, e.agent_revision,
         e.agent_revision_dirty, e.model, e.eval_set_sha256,
         s.run_id IS NOT NULL AS scored, coalesce(s.passed, false) AS passed
  FROM agent_learning.executions e
  LEFT JOIN agent_learning.scored_executions s USING (run_id)
  WHERE e.experiment_id IS NOT NULL
),
per_case AS (
  SELECT experiment_id, experiment_arm, eval_case,
         count(*) FILTER (WHERE scored) AS trials,
         count(*) FILTER (WHERE passed) AS passes
  FROM arm_runs
  GROUP BY 1, 2, 3
),
totals AS (
  SELECT experiment_id, experiment_arm,
         count(*) FILTER (WHERE trials > 0)                       AS cases,
         sum(trials)::int                                         AS trials,
         sum(passes)::int                                         AS passes,
         min(trials) FILTER (WHERE trials > 0)::int               AS min_trials_per_case,
         avg(passes::float8 / trials) FILTER (WHERE trials > 0)   AS pass_at_1,
         avg((passes = trials)::int::float8) FILTER (WHERE trials > 0) AS pass_hat_k
  FROM per_case
  GROUP BY 1, 2
),
validity AS (
  SELECT experiment_id, experiment_arm,
         min(agent)                                     AS agent,
         count(DISTINCT agent_revision)                 AS revisions,
         count(DISTINCT eval_set_sha256)                AS eval_sets,
         min(eval_set_sha256)                           AS eval_set_sha256,
         count(DISTINCT model)                          AS models,
         min(model)                                     AS model,
         min(agent_revision)                            AS agent_revision,
         count(*) FILTER (WHERE agent_revision_dirty)   AS dirty_runs,
         count(*) FILTER (WHERE NOT scored)             AS harness_failures
  FROM arm_runs
  GROUP BY 1, 2
),
wilson AS (
  SELECT t.*, 1.96::float8 AS z, nullif(t.trials, 0)::float8 AS n,
         t.passes::float8 / nullif(t.trials, 0) AS p
  FROM totals t
)
SELECT w.experiment_id, w.experiment_arm, v.agent, v.agent_revision, v.model, v.eval_set_sha256,
       w.cases, w.trials, w.min_trials_per_case, w.passes, w.pass_at_1, w.pass_hat_k,
       (w.p + w.z^2 / (2 * w.n)) / (1 + w.z^2 / w.n)
         - w.z * sqrt(w.p * (1 - w.p) / w.n + w.z^2 / (4 * w.n^2)) / (1 + w.z^2 / w.n)
         AS pass_rate_low,
       (w.p + w.z^2 / (2 * w.n)) / (1 + w.z^2 / w.n)
         + w.z * sqrt(w.p * (1 - w.p) / w.n + w.z^2 / (4 * w.n^2)) / (1 + w.z^2 / w.n)
         AS pass_rate_high,
       v.revisions, v.eval_sets, v.models, v.dirty_runs, v.harness_failures
FROM wilson w
JOIN validity v USING (experiment_id, experiment_arm);

-- Baseline vs candidate. 'improved' needs non-overlapping 95% intervals, the
-- same eval set, model and cases on both sides, one clean revision per arm and
-- at least 3 trials per case: deliberately conservative.
CREATE VIEW agent_learning.experiment_comparison AS
SELECT b.experiment_id, b.agent,
       b.agent_revision AS baseline_revision,
       c.agent_revision AS candidate_revision,
       b.eval_set_sha256, b.model,
       b.cases, b.trials AS baseline_trials, c.trials AS candidate_trials,
       b.pass_at_1 AS baseline_pass_at_1, c.pass_at_1 AS candidate_pass_at_1,
       c.pass_at_1 - b.pass_at_1 AS pass_at_1_delta,
       b.pass_hat_k AS baseline_pass_hat_k, c.pass_hat_k AS candidate_pass_hat_k,
       c.pass_hat_k - b.pass_hat_k AS pass_hat_k_delta,
       b.pass_rate_low AS baseline_low, b.pass_rate_high AS baseline_high,
       c.pass_rate_low AS candidate_low, c.pass_rate_high AS candidate_high,
       b.harness_failures + c.harness_failures AS harness_failures,
       CASE
         WHEN b.revisions <> 1 OR c.revisions <> 1
           OR b.eval_sets <> 1 OR c.eval_sets <> 1
           OR b.eval_set_sha256 <> c.eval_set_sha256
           OR b.models <> 1 OR c.models <> 1 OR b.model <> c.model
           OR b.agent <> c.agent
           OR b.agent_revision = c.agent_revision
           OR b.dirty_runs + c.dirty_runs > 0
           OR b.cases <> c.cases
           THEN 'invalid'
         WHEN least(b.min_trials_per_case, c.min_trials_per_case) < 3 THEN 'insufficient_trials'
         WHEN c.pass_rate_low > b.pass_rate_high THEN 'improved'
         WHEN c.pass_rate_high < b.pass_rate_low THEN 'regressed'
         ELSE 'inconclusive'
       END AS verdict
FROM agent_learning.experiment_arms b
JOIN agent_learning.experiment_arms c
  ON c.experiment_id = b.experiment_id AND c.experiment_arm = 'candidate'
WHERE b.experiment_arm = 'baseline';

-- Grafana / notebook login: SELECT on records and views, nothing else.
-- webhook_keys and ingested_events (raw payloads) stay owner-only.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_learning_reader') THEN
    GRANT USAGE ON SCHEMA agent_learning TO agent_learning_reader;
    GRANT SELECT ON
      agent_learning.executions,
      agent_learning.feedback,
      agent_learning.proposals,
      agent_learning.proposal_transitions,
      agent_learning.experiments,
      agent_learning.control,
      agent_learning.scored_executions,
      agent_learning.revision_pass_rates,
      agent_learning.experiment_arms,
      agent_learning.experiment_comparison
    TO agent_learning_reader;
  END IF;
END;
$$;

COMMIT;
