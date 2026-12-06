import json
from pathlib import Path

import pytest

from orchestra.orchestra_permissions import PolicyDenied, RoleScopes


def scope(directory: Path, **overrides: object) -> RoleScopes:
    data = {
        "responsible": "PM Demo",
        "repositories": ["example/demo"],
        "custody_refs": ["op://demo/service/credential"],
        "slack_channels": ["C01234567"],
    }
    (directory / "pm-demo.scope.json").write_text(json.dumps(data | overrides))
    return RoleScopes(directory)


def test_scopes_are_exact_and_only_return_a_custody_reference(tmp_path: Path) -> None:
    scopes = scope(tmp_path)
    role = scopes.load("pm-demo")
    assert role.repositories == {"example/demo"}
    assert role.custody_refs == {"op://demo/service/credential"}
    assert role.slack_channels == {"C01234567"}
    assert scopes.alert_text(
        "pm-demo", "C01234567", "Guasto", repository="example/demo"
    ) == ("Azione: PM Demo\nGuasto")
    with pytest.raises(PolicyDenied):
        scopes.alert_text("pm-demo", "C01234567", "Guasto", repository="other/demo")


def test_unauthorized_channel_cannot_reach_sender(tmp_path: Path) -> None:
    scopes = scope(tmp_path)
    sent = []
    with pytest.raises(PolicyDenied, match="Slack channel"):
        sent.append(scopes.alert_text("pm-demo", "D01234567", "Guasto"))
    assert sent == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"custody_refs": ["synthetic-value"]},
        {"authorization": "synthetic-value"},
        {"responsible": "PM Demo\n<@U01234567>"},
        {"repositories": ["example/*"]},
        {"slack_channels": ["#general"]},
    ],
)
def test_invalid_scope_is_denied(tmp_path: Path, overrides: dict[str, object]) -> None:
    with pytest.raises(PolicyDenied):
        scope(tmp_path, **overrides).load("pm-demo")


@pytest.mark.parametrize("role", ["missing", "../pm-demo"])
def test_missing_or_invalid_role_is_denied(tmp_path: Path, role: str) -> None:
    with pytest.raises(PolicyDenied):
        scope(tmp_path).load(role)
