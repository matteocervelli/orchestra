#!/usr/bin/env bash
# usage: spawn.sh <slug> <claude|codex|pi> <model> <effort> <workdir> <task-file>
# Source extraction only: this repository does not install or activate the launcher.
set -euo pipefail

if [[ $# -ne 6 ]]; then
  echo "usage: spawn.sh <slug> <claude|codex|pi> <model> <effort> <workdir> <task-file>" >&2
  exit 2
fi

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
orchestra_root=${ORCHESTRA_ROOT:-$repo_root}
slug=$1
tool=$2
model=$3
effort=$4
workdir=$5
task=$6

case "$tool" in
  codex)
    cmd=(zsh -c 'source ~/.config/shell/functions.sh && codexdanger "$@"' codexdanger exec --json -m "$model" -c "model_reasoning_effort=\"$effort\"" -C "$workdir")
    ;;
  pi)
    # shellcheck disable=SC2016 # $1 is evaluated by the child zsh process.
    cmd=(zsh -ic 'pidanger -p "$1"' pidanger)
    ;;
  claude)
    cmd=(claude -p --output-format stream-json --verbose --model "$model" --effort "$effort" --dangerously-skip-permissions)
    ;;
  *)
    echo "unsupported tool: $tool" >&2
    exit 2
    ;;
esac

prompt="Read the task file $task and do it. You are a non-interactive child of the orchestrator (away mode): never wait for input; if blocked, say so in your final report."
cmd+=("$prompt")
mkdir -p "$orchestra_root/logs"
log="$orchestra_root/logs/$slug"
stdout="$log.jsonl"
manifest_script="$repo_root/scripts/lane_manifest.py"
manifest_inbox=${ORCHESTRA_H6_INBOX:-}
manifest_area=${ORCHESTRA_LANE_AREA:-}
manifest_after_exit=":;"
if [[ -n $manifest_inbox && -n $manifest_area ]] &&
  allocation=$(python3 -B "$manifest_script" begin "$orchestra_root/logs" "$stdout" "$manifest_area" "$tool") &&
  read -r run_key run_device run_inode <<<"$allocation"; then
  stdout="$orchestra_root/logs/.h6-captures/$run_key/stdout.jsonl"
  printf -v manifest_command '%q ' nohup python3 -B "$manifest_script" finish "$orchestra_root/logs" "$manifest_inbox" "$run_key" "$manifest_area" "$tool" "$run_device" "$run_inode"
  manifest_after_exit="(${manifest_command} \"\$wall\" \"\$rc\" </dev/null >/dev/null 2>&1 &);"
elif [[ -L $stdout ]]; then
  # A previous observed run can still own the target of the log alias.
  if stdout=$(mktemp "$orchestra_root/logs/.stdout.XXXXXX"); then
    mv -fT -- "$stdout" "$log.jsonl" && stdout="$log.jsonl"
  else
    stdout="$log.unattested.$$.jsonl"
  fi
fi
printf -v receipt_path '%q' "$log.exit"
printf -v receipt_tmp '%q' "$log.exit.XXXXXX"
printf -v quoted_command '%q ' "${cmd[@]}"

last_index=$(timeout 30 tmux list-windows -t orchestra -F '#{window_index}' | sort -n | tail -1)
index=$(( ${last_index:-0} + 1 ))
timeout 30 tmux new-window -d -t "orchestra:$index" -n "$slug" -c "$workdir" \
  "start=\$(date +%s); rm -f -- $receipt_path || exit 1; $quoted_command < /dev/null > $(printf '%q' "$stdout") 2> $(printf '%q' "$log.err"); rc=\$?; wall=\$(( \$(date +%s)-start )); if tmp=\$(mktemp -- $receipt_tmp); then if printf 'EXIT=%s\\n' \"\$rc\" > \"\$tmp\"; then mv -fT -- \"\$tmp\" $receipt_path; fi; rm -f -- \"\$tmp\"; fi; if printf 'wall=%s\\nEXIT=%s\\n' \"\$wall\" \"\$rc\" >> $(printf '%q' "$log.err"); then $manifest_after_exit fi; tmux kill-pane -t \$TMUX_PANE"

watch="$orchestra_root/scripts/watch.sh"
if [[ -x "$watch" ]]; then
  timeout 30 tmux split-window -d -v -l 85% -t "orchestra:$index" "$watch $slug 60" || \
    echo "watch pane failed for $slug (child still running)" >&2
fi

python3 - "$log" "$slug" "$tool" "$model" "$effort" "$workdir" "$task" <<'PY'
import json
import sys
import time

log, slug, tool, model, effort, workdir, task = sys.argv[1:]
row = {
    "slug": slug,
    "tool": tool,
    "model": model,
    "effort": effort,
    "workdir": workdir,
    "task": task,
    "start": int(time.time()),
}
with open(f"{log.rsplit('/', 1)[0]}/spawns.jsonl", "a", encoding="utf-8") as handle:
    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
PY

echo "spawned orchestra:$slug ($tool $model $effort) in $workdir"
