from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPAWN = ROOT / "scripts" / "spawn.sh"
AUTOSPAWN = ROOT / "scripts" / "autospawn.sh"


def run(
    script: Path, *args: str, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(script), *args],
        env={**os.environ, **env},
        check=False,
        capture_output=True,
        text=True,
    )


def test_spawn_rejects_unknown_tool_without_side_effects(tmp_path: Path) -> None:
    result = run(
        SPAWN,
        "slug",
        "unknown",
        "model",
        "high",
        str(tmp_path),
        str(tmp_path / "task.md"),
        env={"ORCHESTRA_ROOT": str(tmp_path)},
    )
    assert result.returncode == 2
    assert "unsupported tool" in result.stderr
    assert not (tmp_path / "logs").exists()


@pytest.mark.parametrize(
    "worker", [None, "impl", "review", "release", "health", "stato"]
)
def test_spawn_preserves_metadata_with_fake_tmux(
    tmp_path: Path, worker: str | None
) -> None:
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    (fake_bin / "timeout").write_text('#!/bin/sh\nshift\nexec "$@"\n')
    (fake_bin / "tmux").write_text(
        "#!/bin/sh\n"
        'if [ "$1" = list-windows ]; then echo 7; exit 0; fi\n'
        'printf \'%s\\n\' "$*" >> "$TMUX_CAPTURE"\n'
    )
    for path in fake_bin.iterdir():
        path.chmod(0o755)
    task = tmp_path / "task with spaces.md"
    task.write_text("task")
    capture = tmp_path / "tmux.txt"
    options = ["--worker", worker] if worker else []
    result = run(
        SPAWN,
        *options,
        "safe-slug",
        "codex",
        "gpt-test",
        "high",
        str(tmp_path),
        str(task),
        env={
            "ORCHESTRA_ROOT": str(tmp_path),
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "TMUX_CAPTURE": str(capture),
        },
    )
    assert result.returncode == 0, result.stderr
    [row] = [
        json.loads(line)
        for line in (tmp_path / "logs" / "spawns.jsonl").read_text().splitlines()
    ]
    if worker:
        assert row.pop("worker") == worker
        report = Path(row.pop("worker_report"))
        handoff = Path(row.pop("handoff"))
        assert report.is_relative_to(tmp_path / "logs")
        assert handoff == report.with_name("handoff.md")
        assert report.parent.is_dir()
        assert not report.exists()
    assert row | {"start": row["start"]} == {
        "slug": "safe-slug",
        "tool": "codex",
        "model": "gpt-test",
        "effort": "high",
        "workdir": str(tmp_path),
        "task": str(task),
        "start": row["start"],
    }
    command = capture.read_text()
    assert "new-window" in command
    if worker:
        combined = report.with_name("task.md").read_text()
        assert combined.startswith(f"# Worker {worker}\n")
        assert combined.endswith("## Task\n\ntask")
        assert "lane_handoff.py" in command
    else:
        assert "lane_handoff.py" not in command


def test_spawn_rejects_unknown_worker_without_side_effects(tmp_path: Path) -> None:
    result = run(
        SPAWN,
        "--worker",
        "../invalid",
        "slug",
        "codex",
        "gpt-test",
        "high",
        str(tmp_path),
        "task.md",
        env={"ORCHESTRA_ROOT": str(tmp_path)},
    )
    assert result.returncode == 2
    assert "unsupported worker" in result.stderr
    assert not (tmp_path / "logs").exists()


@pytest.mark.parametrize("kind", ["absolute", "relative", "empty"])
def test_spawn_rejects_invalid_handoff_without_side_effects(
    tmp_path: Path, kind: str
) -> None:
    handoff = tmp_path / "handoff.md"
    handoff.write_text("old receipt")
    handoff_arg = {
        "absolute": str(handoff),
        "relative": handoff.name,
        "empty": "",
    }[kind]
    result = run(
        SPAWN,
        "--handoff",
        handoff_arg,
        "slug",
        "claude",
        "synthetic",
        "high",
        str(tmp_path),
        str(tmp_path / "task.md"),
        env={"ORCHESTRA_ROOT": str(tmp_path)},
    )
    assert result.returncode == 2
    assert "handoff path must" in result.stderr
    assert not (tmp_path / "logs").exists()


def test_autospawn_one_cycle_consumes_queue_and_tracks_child(tmp_path: Path) -> None:
    (tmp_path / "scratch").mkdir()
    (tmp_path / "logs").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scratch" / "running.txt").write_text("")
    (tmp_path / "scratch" / "spawn-cap").write_text("2\n")
    (tmp_path / "scratch" / "spawn-queue.txt").write_text(
        "child codex gpt-test high /tmp task.md\n"
    )
    (tmp_path / "scripts" / "spawn.sh").write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" > "$ORCHESTRA_ROOT/spawn.args"\n'
    )
    (tmp_path / "scripts" / "spawn.sh").chmod(0o755)

    result = run(
        AUTOSPAWN,
        env={
            "ORCHESTRA_ROOT": str(tmp_path),
            "ORCHESTRA_ONCE": "1",
            "ORCHESTRA_POLL_SECONDS": "0",
        },
    )
    assert result.returncode == 0, result.stderr
    assert (
        (tmp_path / "spawn.args")
        .read_text()
        .strip()
        .endswith(f"/tmp {tmp_path}/task.md")
    )
    assert (tmp_path / "scratch" / "running.txt").read_text().split() == ["child"]
    assert (tmp_path / "scratch" / "spawn-queue.txt").read_text() == ""


@pytest.mark.parametrize("record_manifest", [True, False])
def test_spawn_h6_keeps_lane_exit_and_capture(
    tmp_path: Path, record_manifest: bool
) -> None:
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    (fake_bin / "timeout").write_text('#!/bin/sh\nshift\nexec "$@"\n')
    (fake_bin / "tmux").write_text(
        '#!/bin/bash\ncase "$1" in\n'
        "list-windows) echo 7 ;;\n"
        'new-window) TMUX_PANE=fake bash -c "${!#}"; wait ;;\n'
        "kill-pane) : ;;\n"
        "esac\n"
    )
    (fake_bin / "claude").write_text(
        "#!/bin/sh\nprintf '%s\\n' '{\"type\":\"result\"}'\nexit 17\n"
    )
    for path in fake_bin.iterdir():
        path.chmod(0o755)
    inbox = tmp_path / "h6-inbox"
    logs = tmp_path / "logs"
    logs.mkdir()
    receipt = logs / "same-slug.exit"
    receipt.write_text("EXIT=0\n")
    if not record_manifest:
        old_capture = logs / "previous.jsonl"
        old_capture.write_text("previous capture")
        (logs / "same-slug.jsonl").symlink_to(old_capture)
    result = run(
        SPAWN,
        "same-slug",
        "claude",
        "synthetic",
        "high",
        str(tmp_path),
        str(tmp_path / "task.md"),
        env={
            "ORCHESTRA_ROOT": str(tmp_path),
            "ORCHESTRA_LANE_AREA": "infra" if record_manifest else "../invalid",
            "ORCHESTRA_H6_INBOX": str(inbox),
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
        },
    )
    assert result.returncode == 0, result.stderr
    assert "EXIT=17" in (tmp_path / "logs/same-slug.err").read_text()
    assert receipt.read_text() == "EXIT=17\n"
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert (
        tmp_path / "logs/same-slug.jsonl"
    ).read_text().strip() == '{"type":"result"}'
    if not record_manifest:
        assert old_capture.read_text() == "previous capture"
        assert not inbox.exists()
        return
    for _ in range(100):
        records = list(inbox.glob("*.json"))
        if records:
            break
        time.sleep(0.02)
    assert len(records) == 1
    record = json.loads(records[0].read_text())
    assert record["provider"] == "claude"
    assert record["area"] == "infra"
    assert record["exit_code"] == 17
    assert record["run_key"] == records[0].stem


@pytest.mark.parametrize(
    (
        "ready",
        "provider_exit",
        "watch_delay",
        "closure",
        "gate_status",
        "exit_rows",
    ),
    [
        (False, 0, "0", "invalid", "2", []),
        (True, 17, "0", "completed", "2", []),
        (True, 0, "5.2", "completed", "0", ["synthetic-gate"]),
    ],
)
def test_typed_lane_exit_requires_worker_criteria_and_handoff(
    tmp_path: Path,
    ready: bool,
    provider_exit: int,
    watch_delay: str,
    closure: str,
    gate_status: str,
    exit_rows: list[str],
) -> None:
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    (fake_bin / "timeout").write_text('#!/bin/sh\nshift\nexec "$@"\n')
    (fake_bin / "tmux").write_text(
        '#!/bin/bash\ncase "$1" in\n'
        "list-windows) echo 7 ;;\n"
        'new-window) TMUX_PANE=fake bash -c "${!#}" & ;;\n'
        'split-window) sleep "$WATCH_DELAY" ;;\n'
        "kill-pane) : ;;\n"
        "esac\n"
    )
    (fake_bin / "claude").write_text(
        "#!/bin/bash\n"
        'if [[ "$READY" == 1 ]]; then\n'
        '  for task in "$ORCHESTRA_ROOT"/logs/worker.*/task.md; do\n'
        '    printf \'%s\' \'{"worker":"impl","status":"completed",'
        '"verification":"fixture check","result":"passed",'
        '"evidence":"fixture output"}\' > "${task%/*}/report.json"\n'
        "    cat > \"${task%/*}/handoff.md\" <<'EOF'\n"
        "# Handoff\n\n## Stato\nTerminata.\n\n## SHA\nN/A\n\n"
        "## Prossimo passo\nVerificare la ricevuta.\n\n"
        "## Blocchi\nNessuno.\n\n"
        "## Da non ripetere\nFixture completata.\nEOF\n"
        "  done\n"
        "fi\n"
        'exit "$PROVIDER_EXIT"\n'
    )
    for path in fake_bin.iterdir():
        path.chmod(0o755)
    task = tmp_path / "fixture.md"
    task.write_text("synthetic task")
    runtime_bin = tmp_path / "bin"
    runtime_bin.mkdir()
    runtime_scripts = tmp_path / "scripts"
    runtime_scripts.mkdir()
    watcher = runtime_scripts / "watch.sh"
    watcher.write_text("#!/bin/sh\nexit 0\n")
    watcher.chmod(0o755)
    (runtime_bin / "cleanup_hooks.py").write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "root = Path(sys.argv[sys.argv.index('--root') + 1])\n"
        "slug = sys.argv[sys.argv.index('--') + 1]\n"
        "lines = (root / 'logs/spawns.jsonl').read_text().splitlines()\n"
        "spawns = [json.loads(line) for line in lines]\n"
        "if not any(row.get('slug') == slug for row in spawns):\n"
        "    raise SystemExit(9)\n"
        "receipt = (root / 'logs' / f'{slug}.err').read_text().splitlines()\n"
        "if len(receipt) < 2 or not receipt[-2].startswith('wall='):\n"
        "    raise SystemExit(10)\n"
        "if not receipt[-1].startswith('EXIT='):\n"
        "    raise SystemExit(10)\n"
        "with (root / 'logs' / 'gate-exits.jsonl').open('a') as stream:\n"
        "    stream.write(json.dumps({'event': 'exit', 'slug': slug}) + '\\n')\n"
    )
    result = run(
        SPAWN,
        "--worker",
        "impl",
        "synthetic-gate",
        "claude",
        "fixture-model",
        "high",
        str(tmp_path),
        str(task),
        env={
            "ORCHESTRA_ROOT": str(tmp_path),
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "READY": "1" if ready else "0",
            "PROVIDER_EXIT": str(provider_exit),
            "WATCH_DELAY": watch_delay,
        },
    )
    assert result.returncode == 0, result.stderr
    for _ in range(600):
        if (tmp_path / "logs" / "synthetic-gate.err").exists() and any(
            line.startswith("HANDOFF_GATE=")
            for line in (tmp_path / "logs" / "synthetic-gate.err")
            .read_text()
            .splitlines()
        ):
            break
        time.sleep(0.01)
    receipt = (tmp_path / "logs" / "synthetic-gate.err").read_text().splitlines()
    assert f"WORKER_CLOSURE={closure}" in receipt
    assert f"HANDOFF_GATE={gate_status}" in receipt
    exit_index = receipt.index(f"EXIT={provider_exit}")
    assert receipt[exit_index - 1] == "wall=0"
    assert receipt.index(f"HANDOFF_GATE={gate_status}") > exit_index
    ledger = tmp_path / "logs" / "gate-exits.jsonl"
    rows = (
        []
        if not ledger.exists()
        else [json.loads(line) for line in ledger.read_text().splitlines()]
    )
    assert [row["slug"] for row in rows] == exit_rows
