{{/* Agent, AgentTemplate and EgressPolicy name. */}}
{{- define "software-engineer.name" -}}
{{- .Values.agent.name | default .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "software-engineer.labels" -}}
app.kubernetes.io/name: {{ include "software-engineer.name" . }}
app.kubernetes.io/part-of: homelab
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{/*
  Harness the Agent runs on. custom renders templates/harness.yaml; claude and
  kagent reference the kagent chart's built-in <type>-default Harness.
*/}}
{{- define "software-engineer.harnessName" -}}
{{- $type := .Values.harness.type -}}
{{- if not (has $type (list "custom" "claude" "kagent")) -}}
{{- fail (printf "harness.type must be custom, claude or kagent (got %q)" $type) -}}
{{- end -}}
{{- if eq $type "custom" -}}
{{- .Values.harness.name | default (printf "%s-harness" (include "software-engineer.name" .)) -}}
{{- else -}}
{{- printf "%s-default" $type -}}
{{- end -}}
{{- end -}}

{{/*
  Private repos get a dedicated RemoteMCPServer (templates/github-organization.yaml)
  authenticated with the organization PAT. Public repos reuse the shared
  cluster server.
*/}}
{{- define "software-engineer.githubServer" -}}
{{- if .Values.github.private -}}
{{- .Values.github.mcp.name | default (printf "%s-github-mcp" (include "software-engineer.name" .)) -}}
{{- else -}}
{{- .Values.github.sharedServer -}}
{{- end -}}
{{- end -}}

{{/* Secret key holding the GitHub PAT for MCP, egress and git. */}}
{{- define "software-engineer.githubSecretKey" -}}
{{- if .Values.github.secret.key -}}
{{- .Values.github.secret.key -}}
{{- else if .Values.github.private -}}
GITHUB_PAT_ORGANIZATION
{{- else -}}
GITHUB_PERSONAL_ACCESS_TOKEN
{{- end -}}
{{- end -}}
