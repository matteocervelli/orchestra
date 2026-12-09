#!/usr/bin/env bash
# List recent GO files without an ACK or receipt. Stdout is the legacy record stream.
# Source extraction only: this repository does not install or activate this script.
set -o pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd) || exit 1
cd "${ORCHESTRA_ROOT:-$repo_root}" || exit 1

for required_dir in scratch/acks scratch/himalaia-message-delivery/messages; do
  if [[ ! -d "$required_dir" ]]; then
    echo "required runtime directory is missing: $required_dir" >&2
    exit 1
  fi
done

find scratch -maxdepth 1 -name '*-go-*.md' -mtime -2 -printf '%f\n' | sort | {
  policy_shown=
  while read -r f; do
    p="${f%-go-*}"
    grep -rqs -- "$f" scratch/acks scratch/*-central-*.md && continue
    ls scratch/"$p"-central-*.md >/dev/null 2>&1 && continue
    if [[ -z "$policy_shown" ]]; then
      cat -- "$repo_root/policies/azioni-sensibili.md" >&2 || exit 1
      policy_shown=1
    fi
    echo "PENDING GO: scratch/$f"
  done
} || exit 1

# Messages delivered to scratch/himalaia-message-delivery/messages in the last 2 days without an ACK.
find scratch/himalaia-message-delivery/messages -maxdepth 1 -name '*.md' -mtime -2 -printf '%f\n' | sort | while read -r m; do
  [ -e "scratch/acks/${m%.md}.json" ] || echo "UNACKED MESSAGE: scratch/himalaia-message-delivery/messages/$m"
done || exit 1
