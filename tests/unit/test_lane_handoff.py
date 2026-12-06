import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/lane_handoff.py"
HANDOFF = """# Handoff

## Stato
Test sintetico pronto.

## SHA
d34db33fd34db33fd34db33fd34db33fd34db33f

## Prossimo passo
Rileggere la modifica.

## Blocchi
Nessuno.

## Da non ripetere
La verifica locale è passata.
"""


def run_handoff(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *(str(arg) for arg in args)],
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (None, "assente"),
        (HANDOFF.replace("Nessuno.", ""), "Blocchi"),
        (HANDOFF.replace("d34db33f" * 5, "abcd123"), "SHA"),
        (HANDOFF.replace("## Blocchi", "## Prossimo passo"), "Blocchi"),
        (HANDOFF, ""),
    ],
)
def test_record_exit_handoff_gate(
    tmp_path: Path, content: str | None, expected: str
) -> None:
    hook = tmp_path / "cleanup_hooks.py"
    hook.write_text("import sys\nprint(' '.join(sys.argv[1:]))\n")
    handoff = tmp_path / "handoff.md"
    if content is not None:
        handoff.write_text(content)

    result = run_handoff(
        "record-exit",
        "--hook",
        hook,
        "--root",
        tmp_path,
        "--handoff",
        handoff,
        "demo",
        tmp_path,
        "task.md",
    )

    if expected:
        assert result.returncode == 2
        assert expected in result.stderr
        assert result.stdout == ""
    else:
        assert result.returncode == 0
        assert (
            result.stdout.strip()
            == f"--root {tmp_path} record-exit -- demo {tmp_path} task.md"
        )


def test_legacy_exit_preserves_original_status(tmp_path: Path) -> None:
    hook = tmp_path / "cleanup_hooks.py"
    hook.write_text("raise SystemExit(7)\n")

    result = run_handoff("record-exit", "--hook", hook, "demo", tmp_path, "task.md")

    assert result.returncode == 7


def test_completed_worker_requires_explicit_provider_success(tmp_path: Path) -> None:
    hook = tmp_path / "cleanup_hooks.py"
    marker = tmp_path / "called"
    hook.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    handoff = tmp_path / "handoff.md"
    handoff.write_text(HANDOFF)
    report = tmp_path / "report.json"
    report.write_text(
        json.dumps(
            {
                "worker": "impl",
                "status": "completed",
                "verification": "fixture",
                "result": "passed",
                "evidence": "fixture output",
            }
        )
    )

    result = run_handoff(
        "record-exit",
        "--hook",
        hook,
        "--handoff",
        handoff,
        "--worker",
        "impl",
        "--worker-report",
        report,
        "demo",
        tmp_path,
        "task.md",
    )

    assert result.returncode == 2
    assert "provider fallito" in result.stderr
    assert not marker.exists()


def test_resume_returns_original_text_only_if_valid(tmp_path: Path) -> None:
    handoff = tmp_path / "handoff.md"
    assert run_handoff("resume", handoff).returncode == 2
    handoff.write_text(HANDOFF)
    result = run_handoff("resume", handoff)
    assert result.returncode == 0
    assert result.stdout == HANDOFF


@pytest.mark.skipif(
    "ORCHESTRA_H3_TEST_HOOK" not in os.environ,
    reason="set ORCHESTRA_H3_TEST_HOOK to the operational hook source",
)
def test_operational_hook_with_synthetic_root(tmp_path: Path) -> None:
    hook = Path(os.environ["ORCHESTRA_H3_TEST_HOOK"]).resolve()
    workdir = tmp_path / "work"
    subprocess.run(["git", "init", "-q", str(workdir)], check=True)
    task = tmp_path / "task.md"
    task.write_text("Synthetic only\n")
    handoff = tmp_path / "handoff.md"
    ledger = tmp_path / "logs/spawns.jsonl"
    base = ("record-exit", "--hook", hook, "--root", tmp_path)

    for content, status in (
        (None, 2),
        (HANDOFF.replace("Nessuno.", ""), 2),
        (HANDOFF, 0),
    ):
        if content is not None:
            handoff.write_text(content)
        result = run_handoff(*base, "--handoff", handoff, "synthetic-h3", workdir, task)
        assert result.returncode == status, result.stderr
        assert ledger.exists() == (status == 0)

    result = run_handoff(*base, "synthetic-legacy", workdir, task)
    assert result.returncode == 0, result.stderr
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert [(row["event"], row["slug"]) for row in rows] == [
        ("exit", "synthetic-h3"),
        ("exit", "synthetic-legacy"),
    ]
