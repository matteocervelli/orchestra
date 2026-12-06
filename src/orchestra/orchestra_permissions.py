"""Role scopes for the Orchestra runtime permission and alert adapters."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

ROLE = r"[a-z][a-z0-9-]{0,62}"
REPOSITORY = r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*"
OP_REFERENCE = r"op://[A-Za-z0-9_. -]+(?:/[A-Za-z0-9_. -]+){2,3}"
CHANNEL = r"[CGD][A-Z0-9]{8,}"
RESPONSIBLE = r"[A-Za-z][A-Za-z0-9 .'-]{0,63}"
FIELDS = {"responsible", "repositories", "custody_refs", "slack_channels"}


class PolicyDenied(ValueError):
    """The role scope could not authorize the requested operation."""


@dataclass(frozen=True)
class RoleScope:
    responsible: str
    repositories: frozenset[str]
    custody_refs: frozenset[str]
    slack_channels: frozenset[str]


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise PolicyDenied("Duplicate role scope field")
    return result


def _entries(value: object, pattern: str, field: str) -> frozenset[str]:
    if not isinstance(value, list):
        raise PolicyDenied(f"Invalid role scope field: {field}")
    entries = set()
    for entry in value:
        if not isinstance(entry, str) or not re.fullmatch(pattern, entry):
            raise PolicyDenied(f"Invalid role scope field: {field}")
        entries.add(entry)
    return frozenset(entries)


@dataclass(frozen=True)
class RoleScopes:
    directory: Path

    def load(self, role: str) -> RoleScope:
        if not re.fullmatch(ROLE, role):
            raise PolicyDenied("Invalid role")
        try:
            path = self.directory / f"{role}.scope.json"
            data = json.loads(
                path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields
            )
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise PolicyDenied("Role scope unavailable or malformed") from None
        if not isinstance(data, dict) or data.keys() != FIELDS:
            raise PolicyDenied("Unexpected role scope fields")
        responsible = data["responsible"]
        if not isinstance(responsible, str) or not re.fullmatch(
            RESPONSIBLE, responsible
        ):
            raise PolicyDenied("Invalid role scope field: responsible")
        return RoleScope(
            responsible,
            _entries(data["repositories"], REPOSITORY, "repositories"),
            _entries(data["custody_refs"], OP_REFERENCE, "custody_refs"),
            _entries(data["slack_channels"], CHANNEL, "slack_channels"),
        )

    def alert_text(
        self, role: str, channel: str, text: str, *, repository: str | None = None
    ) -> str:
        scope = self.load(role)
        if channel not in scope.slack_channels:
            raise PolicyDenied("Slack channel outside role scope")
        if repository is not None and repository not in scope.repositories:
            raise PolicyDenied("Repository outside role scope")
        return f"Azione: {scope.responsible}\n{text}"
