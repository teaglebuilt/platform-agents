# build-workflow skill

Skill for delivering n8n workflows through an MCP-driven engineering cycle: discover → design →
create/update → validate → test → inspect → repair → retest → report.

## Packaging

The skill ships in the workflow agent's plugin image with `design-workflow`. The chart pulls the
plugin by digest:

```sh
task push-plugin PLUGIN=workflow-agent REGISTRY=ghcr.io/teaglebuilt
# set chart/values.yaml plugin.oci to the printed oci: ...@sha256:... ref
```

Tool names in `SKILL.md` and `references/tool-playbook.md` match the tools bound in
`chart/templates/agent-template.yaml`, which match the live n8n MCP server. When the server's tool
set changes, update all three.

## Dry acceptance exercise

With the agent running, ask it:

> Build an inactive n8n workflow with a test webhook that accepts `{ "id": "test-1", "message": "hello" }`, normalizes `message` to uppercase, and returns the normalized result. Use your tools to validate, safely test at least one successful request and one malformed request, inspect terminal execution results, repair failures and report the workflow ID and evidence. Do not publish or activate production resources.

If the server cannot test the workflow safely, the agent must report an unverified state, not
manufacture success. The eval suite (`evals/cases/`) runs a version of this.

## Local static checks

```sh
uv run pytest agents/workflow-agent/skills/build-workflow/tests
```

These check package integrity, **not** live MCP connectivity or workflow execution.
