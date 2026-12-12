#!/usr/bin/env bash
# Validate a minted expert file (chart/experts/<name>.md). Exits non-zero on any error, with a one-line reason on stderr.
# Usage: validate-agent.sh /path/to/agent.md

set -euo pipefail

file="${1:-}"
if [[ -z "$file" ]]; then
  echo "validate-agent: usage: $0 <agent-file.md>" >&2
  exit 2
fi
if [[ ! -f "$file" ]]; then
  echo "validate-agent: file not found: $file" >&2
  exit 2
fi

# Extract frontmatter (between first two --- lines)
frontmatter=$(awk '/^---$/{c++; next} c==1{print} c==2{exit}' "$file")
if [[ -z "$frontmatter" ]]; then
  echo "validate-agent: missing or empty frontmatter in $file" >&2
  exit 1
fi

# Required keys
for key in name description domains origin; do
  if ! grep -q "^${key}:" <<< "$frontmatter"; then
    echo "validate-agent: missing required frontmatter key '$key' in $file" >&2
    exit 1
  fi
done

# Name must match filename
name=$(grep -E '^name:' <<< "$frontmatter" | head -1 | sed -E 's/^name:[[:space:]]*//; s/[[:space:]]*$//')
basename_noext=$(basename "$file" .md)
if [[ "$name" != "$basename_noext" ]]; then
  echo "validate-agent: name '$name' does not match filename '$basename_noext.md'" >&2
  exit 1
fi

# Name must be kebab-case
if ! [[ "$name" =~ ^[a-z][a-z0-9-]*$ ]]; then
  echo "validate-agent: name '$name' is not kebab-case" >&2
  exit 1
fi

# Description must be non-trivial (>=80 chars; rejects placeholder one-liners)
desc=$(grep -E '^description:' <<< "$frontmatter" | head -1 | sed -E 's/^description:[[:space:]]*//; s/[[:space:]]*$//')
if (( ${#desc} < 80 )); then
  echo "validate-agent: description too short (${#desc} chars, need >=80) in $file" >&2
  exit 1
fi

# Reject unfilled template placeholders
if grep -qE '\{\{[A-Z_]+\}\}' "$file"; then
  echo "validate-agent: unfilled template placeholders ({{...}}) present in $file" >&2
  exit 1
fi

# Body must contain at least these sections
for section in "## Background" "## Decision frameworks" "## Output contract" "## Anti-patterns"; do
  if ! grep -qF "$section" "$file"; then
    echo "validate-agent: missing required section '$section' in $file" >&2
    exit 1
  fi
done

echo "validate-agent: OK $file"
