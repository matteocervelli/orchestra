"""Hash-bound caller proposal tests with hand-written synthetic source only."""

from __future__ import annotations

import hashlib
import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
EXPORTER = ROOT / "scripts" / "export_project_control_slack.py"
SOURCE = b"""import slack_queue

def sweep_loop(stop):
    slack_queue.sweep()

def configure_buttons(listener):
    listener.record_choice = None

def serve():
    old = "unchanged outside setup"
    listener = load_listener()
    configure_buttons(listener)
    client = listener.create_client()
    listener.poll_dm()
    return old, client
"""
HOOK = (
    b"    from orchestra_project_control.slack_runtime import configure_service\n"
    b"    configure_service(listener, slack_queue, ROOT, log)\n"
)
CALLER_TARGET = Path("bin/orchestra_slack_service.py")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def load_exporter():
    return runpy.run_path(str(EXPORTER))


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_export_preserves_outside_bytes_and_supplies_rollback(
    tmp_path: Path, newline
) -> None:
    exporter = load_exporter()
    original = SOURCE.replace(b"\n", newline)
    source = tmp_path / "copied-source.py"
    source.write_bytes(original)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    runtime_file = runtime / "keep.txt"
    runtime_file.write_text("runtime sentinel")
    output = tmp_path / "review-bundle"

    exporter["export_bundle"](source, digest(original), output, runtime_root=runtime)
    proposed = (output / "proposed" / CALLER_TARGET).read_bytes()
    assert proposed.count(HOOK.replace(b"\n", newline)) == 1
    assert proposed.replace(HOOK.replace(b"\n", newline), b"") == original
    assert proposed.index(b"configure_service(listener") < proposed.index(
        b"create_client"
    )
    assert (
        source.read_bytes() == original
        and runtime_file.read_text() == "runtime sentinel"
    )
    assert (output / "rollback" / CALLER_TARGET).read_bytes() == original
    assert (output / "service.patch").is_file()

    files = json.loads((output / "manifest.json").read_text())["sha256"]
    for name, expected in files.items():
        assert digest((output / name).read_bytes()) == expected
    assert files[f"rollback/{CALLER_TARGET}"] == digest(original)
    for name in ("__init__.py", "slack_bridge.py", "nexus_port.py", "slack_runtime.py"):
        canonical = ROOT / "src" / "orchestra" / "project_control" / name
        exported = output / "proposed" / "bin" / "orchestra_project_control" / name
        assert exported.read_bytes() == canonical.read_bytes()


@pytest.mark.parametrize(
    "mutated",
    [
        SOURCE.replace(
            b"configure_buttons(listener)\n    client",
            b"custom_setup(listener)\n    client",
        ),
        SOURCE.replace(b"slack_queue.sweep()", b"subprocess.run(['sweep'])"),
        SOURCE.replace(b"listener.poll_dm()", b"listener.different_poll()"),
        SOURCE.replace(b"import slack_queue", b"import slack_queue as other"),
        SOURCE.replace(b"listener = load_listener()", b"listener = other_loader()"),
        SOURCE.replace(
            b"configure_buttons(listener)\n", b"configure_buttons(listener); print(1)\n"
        ),
    ],
)
def test_hash_match_alone_does_not_admit_unknown_caller(
    tmp_path: Path, mutated
) -> None:
    exporter = load_exporter()
    source = tmp_path / "copy.py"
    source.write_bytes(mutated)
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="unsupported"):
        exporter["export_bundle"](
            source, digest(mutated), output, runtime_root=tmp_path / "runtime"
        )
    assert not output.exists()


def test_hash_and_path_guards_run_before_write(tmp_path: Path) -> None:
    exporter = load_exporter()
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    runtime = tmp_path / "operational"
    runtime.mkdir()
    output = tmp_path / "bundle"
    with pytest.raises(ValueError, match="hash"):
        exporter["export_bundle"](source, "0" * 64, output, runtime_root=runtime)
    assert not output.exists()
    with pytest.raises(ValueError, match="outside"):
        exporter["export_bundle"](
            source, digest(SOURCE), runtime / "out", runtime_root=runtime
        )
    assert not (runtime / "out").exists()
    runtime_source = runtime / "caller.py"
    runtime_source.write_bytes(SOURCE)
    with pytest.raises(ValueError, match="outside"):
        exporter["export_bundle"](
            runtime_source, digest(SOURCE), output, runtime_root=runtime
        )
    output.mkdir()
    with pytest.raises(FileExistsError):
        exporter["export_bundle"](source, digest(SOURCE), output, runtime_root=runtime)
    assert not list(output.iterdir())
