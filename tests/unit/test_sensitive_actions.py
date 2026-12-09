from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "policies" / "azioni-sensibili.md"


def test_spawn_embeds_policy_for_positional_caller(tmp_path: Path) -> None:
    fake_tmux = tmp_path / "tmux"
    fake_tmux.write_text(
        "#!/bin/bash\n"
        'if [[ "$1" == list-windows ]]; then exit 0; fi\n'
        r'printf "%s" "${!#}"' + "\n"
    )
    fake_tmux.chmod(0o755)
    result = subprocess.run(
        [
            "bash",
            str(ROOT / "scripts" / "spawn.sh"),
            "demo",
            "claude",
            "test-model",
            "high",
            str(tmp_path),
            str(tmp_path / "task.md"),
        ],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "ORCHESTRA_ROOT": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    # Capture the prompt from the escaped command without running the harness.
    decoded = subprocess.run(
        [
            "bash",
            "-c",
            'claude() { printf "%s" "${!#}"; }; '
            + result.stdout.split("; ", 1)[1].split(" < /dev/null", 1)[0],
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert POLICY.read_text().rstrip() in decoded.stdout
    assert "Read the task file" in decoded.stdout


def test_pending_go_keeps_records_and_shows_policy_only_for_pending_go(
    tmp_path: Path,
) -> None:
    scratch = tmp_path / "scratch"
    acknowledgements = scratch / "acks"
    acknowledgements.mkdir(parents=True)
    inbox = scratch / "himalaia-message-delivery" / "messages"
    inbox.mkdir(parents=True)
    (inbox / "demo.md").touch()
    request = scratch / "demo-go-20260101.md"
    request.write_text("Synthetic request body")
    second_request = scratch / "other-go-20260101.md"
    second_request.touch()
    next_year_request = scratch / "future-go-20270101.md"
    next_year_request.touch()
    fake_policy = tmp_path / "policies" / POLICY.name
    fake_policy.parent.mkdir()
    fake_policy.write_text("Policy outside the checkout")
    args = ["bash", str(ROOT / "scripts" / "pending-go.sh")]
    env = {**os.environ, "ORCHESTRA_ROOT": str(tmp_path)}

    pending = subprocess.run(args, env=env, capture_output=True, text=True, check=True)
    assert pending.stdout.splitlines() == [
        f"PENDING GO: scratch/{request.name}",
        f"PENDING GO: scratch/{next_year_request.name}",
        f"PENDING GO: scratch/{second_request.name}",
        "UNACKED MESSAGE: scratch/himalaia-message-delivery/messages/demo.md",
    ]
    assert pending.stderr == POLICY.read_text()
    assert "Synthetic request body" not in pending.stdout + pending.stderr

    (acknowledgements / "receipt.md").write_text(
        f"{request.name}\n{next_year_request.name}\n"
    )
    (scratch / "other-central-receipt.md").touch()
    message_only = subprocess.run(
        args, env=env, capture_output=True, text=True, check=True
    )
    assert message_only.stdout.splitlines() == [
        "UNACKED MESSAGE: scratch/himalaia-message-delivery/messages/demo.md",
    ]
    assert message_only.stderr == ""
    (acknowledgements / "demo.json").touch()
    quiet = subprocess.run(args, env=env, capture_output=True, text=True, check=True)
    assert quiet.stdout == quiet.stderr == ""


@pytest.mark.parametrize(
    "missing",
    ["scratch/acks", "scratch/himalaia-message-delivery/messages"],
)
def test_pending_go_fails_closed_when_runtime_directory_is_missing(
    tmp_path: Path, missing: str
) -> None:
    (tmp_path / "scratch" / "acks").mkdir(parents=True)
    (tmp_path / "scratch" / "himalaia-message-delivery" / "messages").mkdir(
        parents=True
    )
    (tmp_path / missing).rmdir()

    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / "pending-go.sh")],
        env={**os.environ, "ORCHESTRA_ROOT": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "required runtime directory" in result.stderr
