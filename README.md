# Platform Agents

Shared agents across the platform and reusable agent factories and tools.

## Workspace

This repo is a [uv](https://docs.astral.sh/uv/) monorepo. Python packages live under `packages/`.

```sh
uv sync                 # install workspace + lockfile
uv sync --frozen        # CI / Docker (exact lockfile versions)
uv run pytest           # run tests
```

## Agents

| Name | Path | Description |
| --- | --- | --- |
| SRE Agent | [`agents/sre-agent/`](./agents/sre-agent/README.md) | Homelab SRE team (kagent): root lead plus specialist subagents for k8s, observability, and Cilium |
| Research Agent | [`agents/research-agent/`](./agents/research-agent/README.md) | Research agent |
| Architect | [`agents/solutions-architect/`](./agents/solutions-architect/README.md) | Architecture agent |
| Innovation Agent | [`agents/innovation-agent/`](./agents/innovation-agent/README.md) | Innovation agent |
| Workflow Agent | [`agents/workflow-agent/`](./agents/workflow-agent/README.md) | workflow agent for n8n |
| Software Engineer Agent | [`agents/software-engineer/`](./agents/software-engineer/README.md) | general software engineering agent |
| Computer Control | [`agents/computer-control/`](./agents/computer-control/README.md) | desktop agent |

## Plugins

| Plugin | Path | Description |
| --- | --- | --- |
| software-factory | [`plugins/software-factory/`](./plugins/software-factory/README.md) | for repeatable software team generation |

## Packages

| Package | Path | Description |
| --- | --- | --- |
| valuator | [`packages/valuator/`](./packages/valuator/) | Shared valuation utilities |
