from __future__ import annotations

import json
import os
import subprocess
from io import StringIO
from pathlib import Path

import pytest

from orchestra.child_lifecycle import run_adapter_hooks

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
    "slug", ["../escape", "-option", "a/b", "é", "a" * 129, "_first", "last-", "last_"]
)
def test_spawn_rejects_invalid_slug_before_effects(tmp_path: Path, slug: str) -> None:
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    for name in (
        "tmux",
        "timeout",
        "prlimit",
        "claude",
        "codex",
        "pi",
        "zsh",
        "realpath",
        "dirname",
    ):
        path = fake_bin / name
        path.write_text("#!/bin/sh\necho forbidden-command >&2\nexit 99\n")
        path.chmod(0o755)
    result = run(
        SPAWN,
        slug,
        "claude",
        "model",
        "high",
        str(tmp_path),
        "task.md",
        env={
            "ORCHESTRA_ROOT": str(tmp_path),
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
        },
    )
    assert result.returncode == 2
    assert "forbidden-command" not in result.stderr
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
        'printf \'%s\\n\' "$*" >> "$TMUX_CAPTURE"\n'
        'if [ "$1" = -S ]; then shift 2; fi\n'
        'if [ "$1" = list-windows ]; then exit 99; fi\n'
        'if [ "$1" = new-window ]; then '
        "printf '@17|%%29|123|456|/tmp/synthetic.sock\\n'; fi\n"
    )
    for name in ("prlimit", "claude", "codex", "pi", "zsh", "systemctl"):
        (fake_bin / name).write_text("#!/bin/sh\necho forbidden-command >&2\nexit 99\n")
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
    request = json.loads(
        (tmp_path / "logs" / "safe-slug.launch" / "request.json").read_text()
    )
    provider_command = " ".join(request["command"])
    post_exit = request["adapter"]["post_exit"]
    assert "new-window" in command
    if worker:
        combined = report.with_name("task.md").read_text()
        assert combined.startswith(f"# Worker {worker}\n")
        assert combined.endswith("## Task\n\ntask")
        assert "lane_handoff.py" not in provider_command
        assert "lane_handoff.py" in post_exit
    else:
        assert "lane_handoff.py" not in provider_command
        assert post_exit == ""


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
        "#!/bin/sh\n"
        'if [ "$1" = -S ]; then shift 2; fi\n'
        'if [ "$1" = new-window ]; then '
        "printf '@17|%%29|123|456|/tmp/synthetic.sock\\n'; fi\n"
    )
    (fake_bin / "claude").write_text(
        "#!/bin/sh\nprintf '%s\\n' '{\"type\":\"result\"}'\nexit 17\n"
    )
    for path in fake_bin.iterdir():
        path.chmod(0o755)
    inbox = tmp_path / "h6-inbox"
    logs = tmp_path / "logs"
    logs.mkdir()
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
    if not record_manifest:
        assert result.returncode == 2
        assert "existing evidence" in result.stderr
        assert old_capture.read_text() == "previous capture"
        assert not inbox.exists()
        return
    assert result.returncode == 0, result.stderr
    request = json.loads((logs / "same-slug.launch" / "request.json").read_text())
    assert "lane_manifest.py" not in " ".join(request["command"])
    assert request["adapter"]["manifest"]["area"] == "infra"
    assert (logs / "same-slug.jsonl").is_symlink()
    errors = StringIO()
    run_adapter_hooks(logs / "same-slug.launch", request["adapter"], 3, 17, errors)
    [receipt] = inbox.glob("*.json")
    manifest = json.loads(receipt.read_text())
    assert manifest["duration_seconds"] == 3
    assert manifest["exit_code"] == 17
    assert manifest["capture"]["path"] == str((logs / "same-slug.jsonl").resolve())
    assert errors.getvalue() == ""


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
        "#!/bin/sh\n"
        'if [ "$1" = -S ]; then shift 2; fi\n'
        'if [ "$1" = new-window ]; then '
        "printf '@17|%%29|123|456|/tmp/synthetic.sock\\n'; fi\n"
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
    request = json.loads(
        (tmp_path / "logs/synthetic-gate.launch/request.json").read_text()
    )
    command = " ".join(request["command"])
    post_exit = request["adapter"]["post_exit"]
    assert "lane_handoff.py record-exit" not in command
    assert "lane_handoff.py record-exit" in post_exit
    assert "HANDOFF_GATE=" in post_exit
    assert request["worker"] == "impl"
    provider = subprocess.run(
        request["command"],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "ORCHESTRA_ROOT": str(tmp_path),
            "READY": "1" if ready else "0",
            "PROVIDER_EXIT": str(provider_exit),
        },
        check=False,
    )
    assert provider.returncode == provider_exit
    error_log = tmp_path / "logs/synthetic-gate.err"
    error_log.write_text(f"wall=1\nEXIT={provider_exit}\n")
    with error_log.open("a") as errors:
        run_adapter_hooks(
            tmp_path / "logs/synthetic-gate.launch",
            request["adapter"],
            1,
            provider_exit,
            errors,
        )
    assert error_log.read_text().splitlines()[-1] == f"HANDOFF_GATE={gate_status}"
    report = json.loads(Path(request["worker_report"]).read_text()) if ready else {}
    assert report.get("status", "invalid") == closure
    exits_path = tmp_path / "logs/gate-exits.jsonl"
    actual_exits = (
        [json.loads(row)["slug"] for row in exits_path.read_text().splitlines()]
        if exits_path.exists()
        else []
    )
    assert actual_exits == exit_rows


def test_spawn_resolves_relative_task_for_prompt_metadata_and_hook(
    tmp_path: Path,
) -> None:
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    (fake_bin / "tmux").write_text(
        "#!/bin/sh\n"
        'if [ "$1" = new-window ]; then '
        "printf '@17|%%29|123|456|/tmp/synthetic.sock\\n'; fi\n"
    )
    (fake_bin / "claude").write_text("#!/bin/sh\nexit 0\n")
    for path in fake_bin.iterdir():
        path.chmod(0o755)
    task = tmp_path / "relative-task.md"
    task.write_text("task")

    result = run(
        SPAWN,
        "--handoff",
        "handoff.md",
        "relative-task",
        "claude",
        "exact-model",
        "high",
        str(tmp_path),
        task.name,
        env={
            "ORCHESTRA_ROOT": str(tmp_path),
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
        },
    )

    assert result.returncode == 0, result.stderr
    request = json.loads(
        (tmp_path / "logs/relative-task.launch/request.json").read_text()
    )
    absolute = str(task)
    assert request["task"] == absolute
    assert absolute in request["command"][-1]
    assert absolute in request["adapter"]["post_exit"]
