{{/* Digest-pinned plugin ref; refuses to render a tag or an empty ref. */}}
{{- define "workflow.pluginOci" -}}
{{- $oci := required "plugin.oci is required (task push-plugin PLUGIN=workflow-agent)" .Values.plugin.oci -}}
{{- if not (contains "@sha256:" $oci) -}}
{{- fail "plugin.oci must be a digest-pinned ref" -}}
{{- end -}}
{{- $oci -}}
{{- end -}}
