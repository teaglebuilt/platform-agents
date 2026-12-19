# MCP tool playbook

Tools bound to the workflow agent (`chart/templates/agent-template.yaml`). The n8n server is n8n's
own MCP server (`RemoteMCPServer n8n`): workflows are written as **Workflow SDK code**, validated as
code, then created from code; edits are atomic operation lists. Check each tool's input schema in
this session before calling it.

## Tools and when to use them

| Need | Tool | Notes |
| --- | --- | --- |
| SDK syntax | `get_sdk_reference` | Call with `{}` before writing any workflow code |
| Find node types | `search_nodes` | `{"queries": ["<service>"], "usage": "workflow"}`; returns node IDs and resource/operation/mode discriminators |
| Exact node parameters | `get_node_types` | `nodeIds: [{nodeId, resource?, operation?, mode?}]` from `search_nodes`; never guess parameter names |
| Dynamic dropdown values | `explore_node_resources` | May need a credential; do not return sensitive values |
| Patterns | `get_workflow_best_practices` | When the design is unclear (error handling, pagination, AI nodes) |
| Pre-save validation | `validate_workflow` | Validates SDK **code**; required before create or update |
| Node config check | `validate_node_config` | One node's parameters against its type |
| Find existing workflows | `search_workflows` | Match exact name/ID before creating to avoid duplicates |
| Read a workflow | `get_workflow_details` | Nodes, connections, trigger details, active state |
| Create | `create_workflow_from_code` | Validated code only; lands as an unpublished draft. Report `targetProject` |
| Edit | `update_workflow` | Atomic operations on nodes/connections; `setWorkflowSettings` for settings and the error workflow |
| Baseline / rollback | `get_workflow_history`, `get_workflow_version`, `restore_workflow_version` | Record the version before an edit; restore re-applies it as the draft |
| Safe test data | `prepare_test_pin_data` | Returns schemas for trigger, credentialed and HTTP Request nodes; you write sample data |
| Test | `test_workflow` | Runs with pin data: pinned nodes are simulated, logic and credential-free I/O nodes really run |
| Run for real | `execute_workflow` | **Approval required.** Returns an execution ID immediately, not a result |
| Execution results | `search_executions`, `get_execution` | `includeData: true` with `nodeNames` for node output; poll until a terminal status |
| Credentials | `list_credentials` | Metadata and IDs only |
| Publish | `publish_workflow`, `unpublish_workflow` | **Approval required.** Publishing makes the draft the active version |
| Homelab lookup | `k8s_get_resources`, `k8s_describe_resource` | Services, endpoints, deployments, ConfigMap non-secret keys |
| Cluster failures | `k8s_get_events`, `k8s_get_pod_logs` | Treat logs as sensitive; keep queries narrow |
| Research | `firecrawl_search`, `firecrawl_scrape` | External API docs only; never a substitute for n8n tools |

## Build order

```text
get_sdk_reference {}
search_nodes {"queries": ["webhook", "set"], "usage": "workflow"}
get_node_types {"nodeIds": [{"nodeId": "n8n-nodes-base.webhook"}, {"nodeId": "n8n-nodes-base.set"}]}
validate_workflow {code}            # fix and repeat until valid
create_workflow_from_code {code}    # record workflow ID and targetProject
get_workflow_details {id}           # read back: nodes, wiring, active=false
prepare_test_pin_data {id}
test_workflow {id, pinData}         # success case, then malformed input
get_execution {executionId, workflowId, includeData: true}
```

For an edit, replace the create step with `get_workflow_history` (record the current version),
then `update_workflow`, then read back with `get_workflow_details`.

## Side effects

- `test_workflow` pins triggers, credentialed nodes and HTTP Request nodes, so those do not reach
  real services. Logic nodes and credential-free I/O nodes (Execute Command, file read/write) do run.
  Inspect the graph for those before testing.
- `execute_workflow` and `publish_workflow` reach real systems. Never call them from a request to
  *build* a workflow; ask for approval first.

## kagent notes

- `RemoteMCPServer` bindings resolve in the AgentTemplate's namespace (`ai`) only.
- On the Claude harness the whole server tool set may be visible even when `mcp.tools` lists a
  subset; enforce high-risk restrictions with approval, not only with skill prose.
- If a tool you need is missing, name it and stop the dependent step (`BLOCKED`).
- Operators can list a server's tools with:

  ```sh
  kubectl get remotemcpserver n8n -n ai -o jsonpath='{range .status.discoveredTools[*]}{.name}{"\n"}{end}'
  ```
