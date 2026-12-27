#!/usr/bin/env bash
set -euo pipefail

destination="$1"
staging="$(mktemp -d)"
trap 'rm -rf -- "$staging"' EXIT

# A single artifact keeps the index and manifest from the same publication.
candidates="$(gh api "repos/${GITHUB_REPOSITORY}/actions/artifacts?name=site-collector-inputs&per_page=20" \
  --jq '.artifacts | sort_by(.created_at) | reverse | .[] | select(.expired == false and .workflow_run.head_branch == "main") | .workflow_run.id')"
restored=false
while IFS= read -r run_id; do
  [[ -n "$run_id" ]] || continue
  run="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${run_id}")"
  if ! jq -e '
    (.path | split("@")[0]) as $path
    | (.event == "push" or .event == "workflow_dispatch" or .event == "schedule")
    and ($path == ".github/workflows/deploy-frontend.yml" or $path == ".github/workflows/update-data-and-deploy-full.yml")
  ' <<< "$run" >/dev/null; then
    continue
  fi
  gh run download "$run_id" --name site-collector-inputs --dir "$staging"
  restored=true
  break
done <<< "$candidates"

if [[ "$restored" == false ]]; then
  # Bootstrap the collectors before the first Cloudflare publication has uploaded an artifact.
  legacy="https://cinacho23.github.io/edhrec-affinity/data/latest"
  curl --fail --silent --show-error --retry 2 --max-time 60 "$legacy/commanders/index.json" \
    --output "$staging/commander_index.json"
  curl --fail --silent --show-error --retry 2 --max-time 30 "$legacy/site_manifest.json" \
    --output "$staging/site_manifest.json"
fi

jq -e 'type == "array" and length > 0' "$staging/commander_index.json" >/dev/null
jq -e 'type == "object"' "$staging/site_manifest.json" >/dev/null
mkdir -p "$destination"
mv -- "$staging/commander_index.json" "$staging/site_manifest.json" "$destination/"
