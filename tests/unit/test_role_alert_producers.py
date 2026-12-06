from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from orchestra.orchestra_permissions import PolicyDenied

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/h5-producers"
PATCH = ROOT / "deploy/adapters/h5-role-alerts.patch"


def load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_scope(root: Path, role: str, channels: list[str]) -> None:
    directory = root / "scratch/ruoli"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{role}.scope.json").write_text(
        json.dumps(
            {
                "responsible": role.upper(),
                "repositories": ["example/demo"],
                "custody_refs": ["op://demo/service/credential"],
                "slack_channels": channels,
            }
        )
    )


def test_patched_producers_send_only_to_allowed_channels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = tmp_path / "runtime"
    shutil.copytree(FIXTURE, fixture)
    for source in fixture.rglob("*.source"):
        source.rename(source.with_suffix(""))
    subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=fixture, check=True)
    subprocess.run(["git", "apply", str(PATCH)], cwd=fixture, check=True)
    monkeypatch.syspath_prepend(str(fixture / "bin"))

    permissions = load("h5_permissions", fixture / "bin/orchestra_permissions.py")
    sentinel = load("h5_sentinel", fixture / "bin/orchestra_auth_sentinel.py")
    bulletin_module = load("h5_bulletin", fixture / "bin/updates_bulletin.py")
    sent: list[dict[str, str]] = []

    write_scope(fixture, "matteo", ["D01234567"])
    write_scope(fixture, "cto", ["C01234567"])
    permissions.publish_permission(sent.append, "fixture", "preview")
    permissions.publish_reminder(
        lambda _method, payload: sent.append({"channel": permissions.DM, **payload}),
        {"ts": "1.0"},
    )
    sentinel.publish(
        lambda text: sent.append({"channel": sentinel.DM, "text": text}),
        "Auth scaduta",
        {},
        1,
    )
    bulletin = bulletin_module.Bulletin(
        "C01234567", lambda _method, payload: sent.append(payload) or {"ok": True}
    )
    bulletin.publish([{"repository": "example/demo"}])
    bulletin.publish_failure("C01234567")

    assert [message["channel"] for message in sent] == [
        "D01234567",
        "D01234567",
        "D01234567",
        "C01234567",
        "C01234567",
    ]
    assert all(message["text"].startswith("Azione: ") for message in sent)

    write_scope(fixture, "matteo", [])
    write_scope(fixture, "cto", [])
    sent.clear()
    with pytest.raises(PolicyDenied):
        permissions.publish_permission(sent.append, "fixture", "preview")
    with pytest.raises(PolicyDenied):
        permissions.publish_reminder(
            lambda _method, payload: sent.append(
                {"channel": permissions.DM, **payload}
            ),
            {"ts": "1.0"},
        )
    with pytest.raises(PolicyDenied):
        sentinel.publish(
            lambda text: sent.append({"channel": sentinel.DM, "text": text}),
            "Auth scaduta",
            {},
            1,
        )
    with pytest.raises(PolicyDenied):
        bulletin.publish([{"repository": "example/demo"}])
    with pytest.raises(PolicyDenied):
        bulletin.publish_failure("C01234567")
    assert sent == []

    sys.modules.pop("updates_format", None)
