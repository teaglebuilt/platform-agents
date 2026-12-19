{{/* Labels applied to every resource in this chart. */}}
{{- define "innovation.labels" -}}
app.kubernetes.io/part-of: homelab
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{/* Builtin preamble. kagent's delimiters are emitted literally. */}}
{{- define "innovation.preamble" -}}
{{ `{{include "builtin/safety-guardrails"}}` }}
{{ `{{include "builtin/tool-usage-best-practices"}}` }}
{{ `{{include "builtin/skills-usage"}}` }}
{{- end -}}

{{/* Digest-pinned plugin ref; refuses to render a tag or an empty ref. */}}
{{- define "innovation.pluginOci" -}}
{{- $oci := required "plugin.oci is required (task push-plugin PLUGIN=innovation-agent)" .Values.plugin.oci -}}
{{- if not (contains "@sha256:" $oci) -}}
{{- fail "plugin.oci must be a digest-pinned ref" -}}
{{- end -}}
{{- $oci -}}
{{- end -}}

{{/*
Expert registry: chart/experts/*.md (minted, rendered here as AgentTemplates)
plus .Values.externalExperts (AgentTemplates owned by other releases).
Each expert file is frontmatter (name, description, domains, aliases, origin)
followed by the system prompt body. Returns a YAML list.
*/}}
{{- define "innovation.experts" -}}
{{- $experts := list -}}
{{- range $path, $_ := .Files.Glob "experts/*.md" -}}
{{- $parts := regexSplit "(?m)^---[ \t]*$" ($.Files.Get $path) 3 -}}
{{- if ne (len $parts) 3 -}}
{{- fail (printf "%s: missing frontmatter" $path) -}}
{{- end -}}
{{- $meta := fromYaml (index $parts 1) -}}
{{- if ne (printf "experts/%s.md" $meta.name) $path -}}
{{- fail (printf "%s: name %q must match the filename" $path $meta.name) -}}
{{- end -}}
{{- $experts = append $experts (merge (dict "templateName" (printf "%s-expert" $meta.name) "body" (trim (index $parts 2)) "minted" true) $meta) -}}
{{- end -}}
{{- range .Values.externalExperts -}}
{{- $experts = append $experts (merge (dict "minted" false) .) -}}
{{- end -}}
{{- toYaml $experts -}}
{{- end -}}

{{/* Research tools every domain expert gets (the local WebSearch/WebFetch set). */}}
{{- define "innovation.expertTools" -}}
tools:
  - mcp:
      server:
        kind: RemoteMCPServer
        name: {{ .Values.mcp.firecrawl }}
      tools:
        - firecrawl_search
        - firecrawl_scrape
  - mcp:
      server:
        kind: RemoteMCPServer
        name: {{ .Values.mcp.kb }}
      tools:
        - kb_search
        - kb_get_document
  - mcp:
      server:
        kind: RemoteMCPServer
        name: {{ .Values.mcp.context7 }}
      tools:
        - resolve-library-id
        - query-docs
{{- end -}}

{{/*
Subagents are ADK sub-agents: the orchestrator hands over with transfer_to_agent
and the run ends with whoever last spoke. Each subagent must hand back.
*/}}
{{- define "innovation.handBack" -}}
## Handing back

You were reached by a transfer from the orchestrator, your parent agent. When
your output is complete, call `transfer_to_agent` with your parent agent's name
so it can continue. Never answer the user directly and never end the turn
without handing back.
{{- end -}}
