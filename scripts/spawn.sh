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

slug=$1
tool=$2
model=$3
effort=$4
workdir=$5
task=$6
if [[ ! "$slug" =~ ^[a-zA-Z0-9]([a-zA-Z0-9_-]{0,126}[a-zA-Z0-9])?$ ]]; then
  echo "invalid slug" >&2
  exit 2
fi
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
orchestra_root=${ORCHESTRA_ROOT:-$repo_root}
orchestra_root=$(cd "$orchestra_root" && pwd)
if [[ $task != /* ]]; then
  task="$orchestra_root/$task"
fi
task=$(realpath -m -- "$task")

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
    cmd=(zsh -ic 'pidanger --model "$1" -p "$2"' pidanger "$model")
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
if [[ -e "$log.exit" || -L "$log.exit" ]]; then
  echo "existing evidence: $slug.exit" >&2
  exit 2
fi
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
  gate_command="${quoted_gate}--provider-exit \"\$2\" ${quoted_gate_tail}"
  # shellcheck disable=SC2016 # gate_rc is evaluated by the post-exit shell.
  printf -v gate_after_exit 'if [ -f %q ]; then %s >> %q 2>&1; gate_rc=$?; else printf "Handoff: ricevuta spawn assente\\n" >> %q; gate_rc=2; fi; printf "HANDOFF_GATE=%%s\\n" "$gate_rc" >> %q; ' \
    "$gate_ready" "$gate_command" "$log.err" "$log.err" "$log.err"
fi
manifest_inbox=${ORCHESTRA_H6_INBOX:-}
manifest_area=${ORCHESTRA_LANE_AREA:-}

if [[ -n "$gate_ready" ]]; then
  : > "$gate_ready"
fi

launch_config=$(mktemp "$orchestra_root/logs/.prepared-launch.XXXXXXXX")
python3 - "$launch_config" "$worker" "$worker_report" "$handoff" "$manifest_inbox" "$manifest_area" "$gate_after_exit" "${cmd[@]}" <<'PY'
import json
import os
import sys

path, worker, worker_report, handoff, manifest_inbox, manifest_area, post_exit, *command = sys.argv[1:]
metadata = {}
if worker:
    metadata.update(worker=worker, worker_report=worker_report)
if handoff:
    metadata["handoff"] = handoff
with open(path, "w", encoding="utf-8") as handle:
    json.dump(
        {
            "command": command,
            "metadata": metadata,
            "manifest_inbox": manifest_inbox,
            "manifest_area": manifest_area,
            "post_exit": post_exit,
        },
        handle,
    )
    handle.flush()
    os.fsync(handle.fileno())
PY
exec python3 "$repo_root/scripts/child-wrapper.py" launch-prepared "$orchestra_root" \
  "$slug" "$tool" "$model" "$effort" "$workdir" "$task" "$launch_config"
