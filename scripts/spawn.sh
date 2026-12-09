#!/usr/bin/env bash
# usage: spawn.sh [--worker <impl|review|release|health|stato>] [--handoff <path>] <slug> <claude|codex|pi> <model> <effort> <workdir> <task-file>
# Source extraction only: this repository does not install or activate the launcher.
set -euo pipefail

worker=
handoff=
handoff_supplied=
while [[ $# -ge 2 ]]; do
  case ${1:-} in
    --worker)
      worker=$2
      shift 2
      case "$worker" in
        impl|review|release|health|stato) ;;
        *) echo "unsupported worker: $worker" >&2; exit 2 ;;
      esac
      ;;
    --handoff)
      handoff=$2
      handoff_supplied=1
      shift 2
      ;;
    *) break ;;
  esac
done

if [[ $# -ne 6 ]]; then
  echo "usage: spawn.sh [--worker <impl|review|release|health|stato>] [--handoff <path>] <slug> <claude|codex|pi> <model> <effort> <workdir> <task-file>" >&2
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

if [[ -n "$handoff_supplied" ]]; then
  if [[ -z "$handoff" ]]; then
    echo "handoff path must not be empty" >&2
    exit 2
  fi
  handoff_candidate=$handoff
  if [[ $handoff_candidate != /* ]]; then
    handoff_candidate="$workdir/$handoff_candidate"
  fi
  if ! handoff_parent=$(cd -P -- "$(dirname -- "$handoff_candidate")" && pwd); then
    echo "handoff parent must exist: $handoff_candidate" >&2
    exit 2
  fi
  handoff="$handoff_parent/$(basename -- "$handoff_candidate")"
  if [[ -e "$handoff" || -L "$handoff" ]]; then
    echo "handoff path must be fresh: $handoff" >&2
    exit 2
  fi
fi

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
policy=$(cat -- "$repo_root/policies/azioni-sensibili.md")
worker_report=
gate_ready=
if [[ -n "$worker" && ( ! -f "$task" || ! -r "$task" ) ]]; then
  echo "unreadable worker task: $task" >&2
  exit 2
fi
mkdir -p "$orchestra_root/logs"
if [[ -n "$worker" ]]; then
  orchestra_root=$(cd "$orchestra_root" && pwd)
  worker_dir=$(mktemp -d "$orchestra_root/logs/worker.XXXXXXXX")
  worker_report="$worker_dir/report.json"
  handoff=${handoff:-$worker_dir/handoff.md}
  gate_ready="$worker_dir/spawn-receipt"
  {
    cat -- "$repo_root/scripts/workers/$worker.md"
    printf '\n## Task\n\n'
    cat -- "$task"
  } > "$worker_dir/task.md"
  prompt="Read the combined worker template and task file $worker_dir/task.md in order and do the task. You are a non-interactive child: never wait for input. Write a JSON report to $worker_report and a handoff to $handoff. Set worker to $worker. For status completed, include nonempty strings verification (command run), result (observed outcome), and evidence (reference). For status blocked, include nonempty strings reason and next_step. The handoff must contain # Handoff followed by the nonempty sections Stato, SHA, Prossimo passo, Blocchi and Da non ripetere in that order. Only attest checks actually performed."
elif [[ -n "$handoff" ]]; then
  gate_dir=$(mktemp -d "$orchestra_root/logs/gate.XXXXXXXX")
  gate_ready="$gate_dir/spawn-receipt"
  prompt="$prompt Write the H3 handoff receipt to $handoff with # Handoff followed by the nonempty sections Stato, SHA, Prossimo passo, Blocchi and Da non ripetere in that order."
fi
cmd+=("$prompt"$'\n\n'"$policy")
log="$orchestra_root/logs/$slug"
gate_after_exit=
if [[ -n "$handoff" ]]; then
  exit_hook=${ORCHESTRA_EXIT_HOOK:-$orchestra_root/bin/cleanup_hooks.py}
  gate_args=(
    python3 -B "$repo_root/scripts/lane_handoff.py" record-exit
    --hook "$exit_hook" --root "$orchestra_root" --handoff "$handoff"
  )
  if [[ -n "$worker" ]]; then
    gate_args+=(--worker "$worker" --worker-report "$worker_report")
  fi
  printf -v quoted_gate '%q ' "${gate_args[@]}"
  printf -v quoted_gate_tail '%q ' "$slug" "$workdir" "$task"
  gate_command="${quoted_gate}--provider-exit \"\$rc\" ${quoted_gate_tail}"
  # shellcheck disable=SC2016 # gate_rc is evaluated by the child tmux shell.
  printf -v gate_after_exit 'gate_wait=0; while [ ! -f %q ] && [ "$gate_wait" -lt 100 ]; do sleep 0.05; gate_wait=$((gate_wait + 1)); done; if [ -f %q ]; then %s >> %q 2>&1; gate_rc=$?; else printf "Handoff: ricevuta spawn assente\\n" >> %q; gate_rc=2; fi; printf "HANDOFF_GATE=%%s\\n" "$gate_rc" >> %q; ' \
    "$gate_ready" "$gate_ready" "$gate_command" "$log.err" "$log.err" "$log.err"
fi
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
  "start=\$(date +%s); rm -f -- $receipt_path || exit 1; $quoted_command < /dev/null > $(printf '%q' "$stdout") 2> $(printf '%q' "$log.err"); rc=\$?; wall=\$(( \$(date +%s)-start )); if tmp=\$(mktemp -- $receipt_tmp); then if printf 'EXIT=%s\\n' \"\$rc\" > \"\$tmp\"; then mv -fT -- \"\$tmp\" $receipt_path; fi; rm -f -- \"\$tmp\"; fi; if printf 'wall=%s\\nEXIT=%s\\n' \"\$wall\" \"\$rc\" >> $(printf '%q' "$log.err"); then $manifest_after_exit fi; ${gate_after_exit}tmux kill-pane -t \$TMUX_PANE"

python3 - "$log" "$slug" "$tool" "$model" "$effort" "$workdir" "$task" "$worker" "$worker_report" "$handoff" <<'PY'
import json
import sys
import time

log, slug, tool, model, effort, workdir, task, worker, worker_report, handoff = sys.argv[1:]
row = {
    "slug": slug,
    "tool": tool,
    "model": model,
    "effort": effort,
    "workdir": workdir,
    "task": task,
    "start": int(time.time()),
}
if worker:
    row.update(worker=worker, worker_report=worker_report)
if handoff:
    row["handoff"] = handoff
with open(f"{log.rsplit('/', 1)[0]}/spawns.jsonl", "a", encoding="utf-8") as handle:
    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
PY

if [[ -n "$gate_ready" ]]; then
  : > "$gate_ready"
fi

watch="$orchestra_root/scripts/watch.sh"
if [[ -x "$watch" ]]; then
  timeout 30 tmux split-window -d -v -l 85% -t "orchestra:$index" "$watch $slug 60" || \
    echo "watch pane failed for $slug (child still running)" >&2
fi

echo "spawned orchestra:$slug ($tool $model $effort) in $workdir"
