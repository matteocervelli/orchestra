"""Slack title validation and modal presentation for thread renaming."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from orchestra.slack_api import JsonObject

SHORTCUT_CALLBACK: Final = "orchestra_rename_thread_v1"
MODAL_CALLBACK: Final = "orchestra_rename_thread_modal_v1"
TITLE_BLOCK: Final = "title"
TITLE_ACTION: Final = "value"
TITLE_LIMIT: Final = 80

_TITLE_LINE = re.compile(r"\A\*([^*\r\n]+)\*(\r\n|\n|\r|\Z)")
_SLACK_ENTITY = re.compile(r"&(amp|lt|gt);")
_FORMAT_CHARACTERS = frozenset("*_~`")
_ENTITY_VALUE = {"amp": "&", "lt": "<", "gt": ">"}

OUTCOME_TEXT: Final = {
    "renamed": "Thread rinominato.",
    "unchanged": "Il thread aveva già questo titolo.",
    "invalid_title": (
        "Titolo non valido: usa una sola riga semplice (massimo 80 caratteri)."
    ),
    "unsupported_legacy": "Questo thread non ha una riga titolo legacy supportata.",
    "concurrent_update": "Il thread è cambiato: riapri la scorciatoia e riprova.",
    "expired_modal": "La finestra è scaduta: riapri la scorciatoia.",
    "duplicate_submit": "Questa richiesta è già stata elaborata.",
    "unauthorized_actor": "Scorciatoia non autorizzata.",
    "wrong_workspace": "Workspace non autorizzato.",
    "not_root": "La scorciatoia funziona solo sulla radice del thread.",
    "unknown_author": "La radice non appartiene a un bot configurato.",
    "provenance_changed": (
        "La provenienza del thread è cambiata; nessun aggiornamento eseguito."
    ),
    "reused_modal": "Finestra non più valida: riapri la scorciatoia.",
    "external_context": "I contesti Slack esterni non sono supportati.",
    "invalid_coordinates": (
        "Contesto Slack incompleto; nessun aggiornamento eseguito."
    ),
    "slack_error": "Slack non ha completato l'operazione; nessun fallback eseguito.",
}


class TitleError(ValueError):
    """The submitted value is not a simple, bounded Slack title."""


@dataclass(frozen=True)
class PreparedTitle:
    plain: str
    mrkdwn: str


def prepare_title(raw: str) -> PreparedTitle:
    """Validate a plain one-line title and escape Slack link metacharacters."""
    title = raw.strip()
    if not title or len(title) > TITLE_LIMIT:
        raise TitleError("title must contain 1 to 80 characters")
    if any(character in title for character in "\r\n"):
        raise TitleError("title must stay on one line")
    if any(ord(character) < 32 or ord(character) == 127 for character in title):
        raise TitleError("title contains control characters")
    if _FORMAT_CHARACTERS.intersection(title):
        raise TitleError("title contains Slack formatting characters")
    escaped = title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return PreparedTitle(plain=title, mrkdwn=escaped)


def replace_legacy_title(text: str, mrkdwn_title: str) -> str:
    """Replace only an initial fully-bold line, preserving every following byte."""
    match = _TITLE_LINE.match(text)
    if match is None:
        raise TitleError("legacy root has no supported bold title line")
    return f"*{mrkdwn_title}*{text[match.start(2) :]}"


def legacy_initial_value(text: object) -> str | None:
    match = _TITLE_LINE.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    decoded = _SLACK_ENTITY.sub(
        lambda item: _ENTITY_VALUE[item.group(1)], match.group(1)
    )
    return decoded[:TITLE_LIMIT]


def modal(context: str, initial_value: str) -> JsonObject:
    element: JsonObject = {
        "type": "plain_text_input",
        "action_id": TITLE_ACTION,
        "max_length": TITLE_LIMIT,
    }
    if initial_value:
        element["initial_value"] = initial_value
    return {
        "type": "modal",
        "callback_id": MODAL_CALLBACK,
        "private_metadata": context,
        "title": {"type": "plain_text", "text": "Rinomina thread"},
        "submit": {"type": "plain_text", "text": "Rinomina"},
        "close": {"type": "plain_text", "text": "Annulla"},
        "blocks": [
            {
                "type": "input",
                "block_id": TITLE_BLOCK,
                "label": {"type": "plain_text", "text": "Titolo"},
                "element": element,
            }
        ],
    }
