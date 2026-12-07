"""Conservative Slack message-shortcut handler for renaming owned thread roots."""

from __future__ import annotations

import copy
import secrets
import threading
import time
from collections.abc import Callable, Sequence

from orchestra.slack_api import JsonObject
from orchestra.slack_rename_thread_context import (
    BotIdentity,
    ModalContext,
    Opening,
)
from orchestra.slack_rename_thread_context import (
    audit_value as _audit_value,
)
from orchestra.slack_rename_thread_context import (
    object_value as _object,
)
from orchestra.slack_rename_thread_context import (
    root_fingerprint as _root_fingerprint,
)
from orchestra.slack_rename_thread_context import (
    string_value as _string,
)
from orchestra.slack_rename_thread_ui import (
    MODAL_CALLBACK,
    OUTCOME_TEXT,
    SHORTCUT_CALLBACK,
    TITLE_ACTION,
    TITLE_BLOCK,
    TITLE_LIMIT,
    PreparedTitle,
    TitleError,
    legacy_initial_value,
    modal,
    prepare_title,
    replace_legacy_title,
)

MATTEO = "U0CAE3R24TV"

ApiCall = Callable[[str, str, JsonObject | None, bool], JsonObject]
AuditSink = Callable[[str], None]
Clock = Callable[[], float]
NonceFactory = Callable[[], str]
OpenFields = tuple[str, str | None, str | None, str | None, str | None]


def _assistant_initial_value(root: JsonObject) -> str:
    assistant = _object(root.get("assistant_app_thread")) or {}
    title = assistant.get("title")
    return title[:TITLE_LIMIT] if isinstance(title, str) else ""


class RenameThreadHandler:
    """Handle the two interactive payloads after the Socket Mode ACK."""

    def __init__(
        self,
        *,
        api_call: ApiCall,
        expected_workspace: str,
        identities: Sequence[BotIdentity],
        audit: AuditSink,
        actor: str = MATTEO,
        ingress_app: str = "notify",
        ttl_seconds: float = 600.0,
        now: Clock = time.monotonic,
        nonce: NonceFactory = lambda: secrets.token_urlsafe(18),
    ) -> None:
        if not expected_workspace or not identities:
            raise ValueError("workspace and at least one bot identity are required")
        by_user = {identity.user_id: identity for identity in identities}
        if len(by_user) != len(identities):
            raise ValueError("bot user identities must be unique")
        self._api_call = api_call
        self._workspace = expected_workspace
        self._identities = by_user
        self._audit_sink = audit
        self._actor = actor
        self._ingress_app = ingress_app
        self._ttl_seconds = ttl_seconds
        self._now = now
        self._nonce = nonce
        self._contexts: dict[str, ModalContext] = {}
        self._lock = threading.RLock()

    @staticmethod
    def matches(payload: JsonObject) -> bool:
        """Match callbacks without constructing a configured handler."""
        payload_type = payload.get("type")
        if (
            payload_type == "message_action"
            and payload.get("callback_id") == SHORTCUT_CALLBACK
        ):
            return True
        view = _object(payload.get("view"))
        return bool(
            payload_type == "view_submission"
            and view is not None
            and view.get("callback_id") == MODAL_CALLBACK
        )

    def handle(self, payload: JsonObject) -> bool:
        """Return whether the payload belongs to this shortcut or modal."""
        if not self.matches(payload):
            return False
        if payload.get("type") == "message_action":
            self._open(payload)
            return True
        view = _object(payload.get("view"))
        if view is not None:
            self._submit(payload, view)
            return True
        return False

    def _open(self, payload: JsonObject) -> None:
        correlation = self._nonce()
        opening = self._opening(payload, correlation)
        if opening is None:
            return
        view_id = self._exchange_trigger(payload, opening)
        if view_id is None:
            return
        admitted = self._admit_root(opening)
        if admitted is None:
            return
        root, identity = admitted
        self._store_context(opening, root, identity, view_id)

    def _opening(self, payload: JsonObject, correlation: str) -> Opening | None:
        workspace = _string(payload.get("team"), "id")
        actor = _string(payload.get("user"), "id")
        actor_team = _string(payload.get("user"), "team_id")
        channel = _string(payload.get("channel"), "id")
        message = _object(payload.get("message")) or {}
        timestamp = _string(message, "ts")
        identity = self._identities.get(_string(message, "user") or "")
        fields = (correlation, workspace, actor, channel, timestamp)
        if not self._authorized_opening(payload, actor_team, fields):
            return None
        if channel is None or timestamp is None:
            self._reject(*fields, outcome="invalid_coordinates")
            return None
        if message.get("thread_ts") not in (None, timestamp):
            self._reject(*fields, outcome="not_root")
            return None
        if identity is None:
            self._reject(*fields, outcome="unknown_author")
            return None
        initial = self._initial_value(message, identity)
        if initial is None:
            self._reject(*fields, outcome="unsupported_legacy", app=identity.app)
            return None
        return Opening(
            correlation,
            self._workspace,
            self._actor,
            channel,
            timestamp,
            identity,
            initial,
        )

    def _authorized_opening(
        self, payload: JsonObject, actor_team: str | None, fields: OpenFields
    ) -> bool:
        _, workspace, actor, _, _ = fields
        if workspace != self._workspace or actor_team not in (None, self._workspace):
            self._reject(*fields, outcome="wrong_workspace", notify=False)
            return False
        if actor != self._actor:
            self._reject(*fields, outcome="unauthorized_actor")
            return False
        if payload.get("is_ext_shared_channel") is True:
            self._reject(*fields, outcome="external_context")
            return False
        return True

    def _admit_root(self, opening: Opening) -> tuple[JsonObject, BotIdentity] | None:
        fields = (
            opening.correlation,
            opening.workspace,
            opening.actor,
            opening.channel,
            opening.timestamp,
        )
        if not self._internal_context(
            opening.identity.app, opening.channel, opening.actor
        ):
            self._reject(*fields, outcome="external_context", app=opening.identity.app)
            return None
        root = self._read_root(opening.identity.app, opening.channel, opening.timestamp)
        if root is None:
            self._reject(*fields, outcome="slack_error", app=opening.identity.app)
            return None
        identity = self._identity(root)
        if identity != opening.identity:
            self._reject(*fields, outcome="unknown_author", app=opening.identity.app)
            return None
        if not self._valid_root(root, opening.timestamp):
            self._reject(*fields, outcome="not_root", app=opening.identity.app)
            return None
        initial = self._initial_value(root, identity)
        if initial is None:
            self._reject(
                *fields, outcome="unsupported_legacy", app=opening.identity.app
            )
            return None
        return root, identity

    def _exchange_trigger(self, payload: JsonObject, opening: Opening) -> str | None:
        response = self._call(
            self._ingress_app,
            "views.open",
            {
                "trigger_id": payload.get("trigger_id"),
                "view": modal(opening.correlation, opening.initial_value),
            },
        )
        view_id = _string(response.get("view"), "id") if response is not None else None
        if response is None or response.get("ok") is not True or view_id is None:
            self._reject(
                opening.correlation,
                opening.workspace,
                opening.actor,
                opening.channel,
                opening.timestamp,
                outcome="slack_error",
                app=opening.identity.app,
            )
            return None
        return view_id

    def _store_context(
        self,
        opening: Opening,
        root: JsonObject,
        identity: BotIdentity,
        view_id: str,
    ) -> None:
        with self._lock:
            self._cleanup_contexts()
            self._contexts[opening.correlation] = ModalContext(
                correlation=opening.correlation,
                workspace=opening.workspace,
                actor=opening.actor,
                channel=opening.channel,
                timestamp=opening.timestamp,
                identity=identity,
                fingerprint=_root_fingerprint(root),
                opened_at=self._now(),
                view_id=view_id,
            )
        self._audit(
            opening.correlation,
            opening.actor,
            opening.workspace,
            opening.channel,
            opening.timestamp,
            "modal_opened",
        )

    def _submit(self, payload: JsonObject, view: JsonObject) -> None:
        metadata = _string(view, "private_metadata")
        context = self._contexts.get(metadata or "")
        if context is None:
            self._audit(self._nonce(), None, None, None, None, "unknown_modal")
            return
        with self._lock:
            self._submit_locked(payload, view, context)

    def _submit_locked(
        self, payload: JsonObject, view: JsonObject, context: ModalContext
    ) -> None:
        workspace = _string(payload.get("team"), "id")
        actor = _string(payload.get("user"), "id")
        actor_team = _string(payload.get("user"), "team_id")
        if workspace != self._workspace or actor_team not in (None, self._workspace):
            self._finish(context, actor, "wrong_workspace", notify=False)
            return
        if actor != self._actor or actor != context.actor:
            self._finish(context, actor, "unauthorized_actor")
            return
        if _string(view, "id") != context.view_id:
            self._finish(context, actor, "reused_modal")
            return
        if context.consumed:
            self._finish(context, actor, "duplicate_submit")
            return
        if self._now() - context.opened_at > self._ttl_seconds:
            context.consumed = True
            self._finish(context, actor, "expired_modal")
            return
        context.consumed = True
        raw_title = self._submitted_title(view)
        try:
            title = prepare_title(raw_title)
        except TitleError:
            self._finish(context, actor, "invalid_title")
            return
        self._apply(context, title)

    def _apply(self, context: ModalContext, title: PreparedTitle) -> None:
        if not self._internal_context(
            context.identity.app, context.channel, context.actor
        ):
            self._finish(context, context.actor, "external_context")
            return
        root = self._read_root(context.identity.app, context.channel, context.timestamp)
        if root is None:
            self._finish(context, context.actor, "slack_error")
            return
        if self._identity(root) != context.identity or not self._valid_root(
            root, context.timestamp
        ):
            self._finish(context, context.actor, "provenance_changed")
            return
        if _root_fingerprint(root) != context.fingerprint:
            self._finish(context, context.actor, "concurrent_update")
            return
        if root.get("subtype") == "assistant_app_thread":
            self._rename_assistant(context, title)
        else:
            self._rename_legacy(context, root, title)

    def _rename_assistant(self, context: ModalContext, title: PreparedTitle) -> None:
        response = self._call(
            context.identity.app,
            "assistant.threads.setTitle",
            {
                "channel_id": context.channel,
                "thread_ts": context.timestamp,
                "title": title.plain,
            },
        )
        outcome = (
            "renamed" if response and response.get("ok") is True else "slack_error"
        )
        self._finish(context, context.actor, outcome)

    def _rename_legacy(
        self, context: ModalContext, root: JsonObject, title: PreparedTitle
    ) -> None:
        text = root.get("text")
        if not isinstance(text, str):
            self._finish(context, context.actor, "unsupported_legacy")
            return
        try:
            updated = replace_legacy_title(text, title.mrkdwn)
        except TitleError:
            self._finish(context, context.actor, "unsupported_legacy")
            return
        if updated == text:
            self._finish(context, context.actor, "unchanged")
            return
        arguments: JsonObject = {
            "channel": context.channel,
            "ts": context.timestamp,
            "text": updated,
        }
        for key in ("blocks", "attachments"):
            if key in root:
                arguments[key] = copy.deepcopy(root[key])
        response = self._call(context.identity.app, "chat.update", arguments)
        outcome = (
            "renamed" if response and response.get("ok") is True else "slack_error"
        )
        self._finish(context, context.actor, outcome)

    def _internal_context(self, app: str, channel: str, actor: str) -> bool:
        response = self._call(
            app, "conversations.info", {"channel": channel}, form=True
        )
        conversation = (
            _object(response.get("channel")) if response is not None else None
        )
        if response is None or response.get("ok") is not True or conversation is None:
            return False
        if conversation.get("is_im") is True:
            return (
                conversation.get("user") == actor
                and conversation.get("is_org_shared") is False
            )
        return conversation.get("is_ext_shared") is False

    def _read_root(self, app: str, channel: str, timestamp: str) -> JsonObject | None:
        response = self._call(
            app,
            "conversations.replies",
            {"channel": channel, "ts": timestamp, "limit": 1},
            form=True,
        )
        messages = response.get("messages") if response is not None else None
        if (
            response is None
            or response.get("ok") is not True
            or not isinstance(messages, list)
        ):
            return None
        root = messages[0] if len(messages) == 1 else None
        return root if isinstance(root, dict) else None

    def _identity(self, root: JsonObject) -> BotIdentity | None:
        identity = self._identities.get(_string(root, "user") or "")
        if identity is None:
            return None
        if identity.app_id is not None and root.get("app_id") != identity.app_id:
            return None
        if identity.bot_id is not None and root.get("bot_id") != identity.bot_id:
            return None
        return identity

    @staticmethod
    def _valid_root(root: JsonObject, timestamp: str) -> bool:
        return root.get("ts") == timestamp and root.get("thread_ts") in (
            None,
            timestamp,
        )

    @staticmethod
    def _initial_value(root: JsonObject, identity: BotIdentity) -> str | None:
        if root.get("subtype") == "assistant_app_thread":
            return _assistant_initial_value(root) if identity.assistant else None
        return legacy_initial_value(root.get("text"))

    @staticmethod
    def _submitted_title(view: JsonObject) -> str:
        state = _object(view.get("state")) or {}
        values = _object(state.get("values")) or {}
        block = _object(values.get(TITLE_BLOCK)) or {}
        action = _object(block.get(TITLE_ACTION)) or {}
        value = action.get("value")
        return value if isinstance(value, str) else ""

    def _call(
        self,
        app: str,
        method: str,
        arguments: JsonObject,
        *,
        form: bool = False,
    ) -> JsonObject | None:
        try:
            return self._api_call(app, method, arguments, form)
        except Exception:  # Audit is deliberately data-free.
            return None

    def _reject(
        self,
        correlation: str,
        workspace: str | None,
        actor: str | None,
        channel: str | None,
        timestamp: str | None,
        *,
        outcome: str,
        notify: bool = True,
        app: str | None = None,
    ) -> None:
        if notify and actor is not None and channel is not None:
            self._ephemeral(app or self._ingress_app, channel, actor, outcome)
        self._audit(correlation, actor, workspace, channel, timestamp, outcome)

    def _finish(
        self,
        context: ModalContext,
        actor: str | None,
        outcome: str,
        *,
        notify: bool = True,
    ) -> None:
        if notify and actor is not None:
            self._ephemeral(context.identity.app, context.channel, actor, outcome)
        self._audit(
            context.correlation,
            actor,
            context.workspace,
            context.channel,
            context.timestamp,
            outcome,
        )

    def _ephemeral(self, app: str, channel: str, actor: str, outcome: str) -> None:
        text = OUTCOME_TEXT.get(outcome, "Operazione non eseguita.")
        self._call(
            app,
            "chat.postEphemeral",
            {"channel": channel, "user": actor, "text": text},
        )

    def _cleanup_contexts(self) -> None:
        cutoff = self._now() - (self._ttl_seconds * 2)
        stale = [
            key for key, context in self._contexts.items() if context.opened_at < cutoff
        ]
        for key in stale:
            del self._contexts[key]

    def _audit(
        self,
        correlation: str,
        actor: str | None,
        workspace: str | None,
        channel: str | None,
        timestamp: str | None,
        outcome: str,
    ) -> None:
        self._audit_sink(
            "rename_thread "
            f"correlation={_audit_value(correlation)} "
            f"actor={_audit_value(actor)} "
            f"workspace={_audit_value(workspace)} "
            f"channel={_audit_value(channel)} "
            f"ts={_audit_value(timestamp)} "
            f"outcome={_audit_value(outcome)}"
        )


def route_interaction_after_ack(
    payload: JsonObject,
    handler_factory: Callable[[], RenameThreadHandler],
    fallback: Callable[[JsonObject], None],
) -> None:
    """Route one already-acknowledged interactive payload without eager config."""
    if RenameThreadHandler.matches(payload):
        handler_factory().handle(payload)
    else:
        fallback(payload)
