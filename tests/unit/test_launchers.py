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


def test_spawn_preserves_metadata_with_fake_tmux(tmp_path: Path) -> None:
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
    result = run(
        SPAWN,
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
    assert row | {"start": row["start"]} == {
        "slug": "safe-slug",
        "tool": "codex",
        "model": "gpt-test",
        "effort": "high",
        "workdir": str(tmp_path),
        "task": str(task),
        "start": row["start"],
    }
    assert "new-window" in capture.read_text()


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
