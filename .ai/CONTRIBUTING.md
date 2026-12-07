# CONTRIBUTING.md

## Workspace

This repo is a [uv](https://docs.astral.sh/uv/) monorepo. Python packages live under `packages/`.

```sh
uv sync                 # install workspace + lockfile
uv sync --frozen        # CI / Docker (exact lockfile versions)
uv run pytest           # run tests
```

## Tooling Requirements

1. [Helm]()
2. [AgentLSP](https://www.agent-lsp.com/)
3. [AgentEvals]()
4. [Agent Package Manager](https://microsoft.github.io/apm/)
