"""Notify-only Slack operations using the existing Slack transport."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import NoReturn

from orchestra.agent_channel_contract import ChannelError, Workspace, slack_id
from orchestra.slack_api import (
    CredentialUnavailable,
    JsonObject,
    call,
)

SlackCall = Callable[[str, str, JsonObject, bool], JsonObject]
READ_METHODS = {"auth.test", "conversations.info", "conversations.members"}
# Slack documents partial success for fatal_error and internal_error. Unknown
# write replies stay ambiguous, including errors added by the provider later.
DEFINITE_REFUSALS = {
    "already_archived",
    "already_in_channel",
    "cant_invite_self",
    "channel_not_found",
    "invalid_arguments",
    "invalid_auth",
    "missing_scope",
    "name_taken",
    "no_permission",
    "not_authed",
    "not_in_channel",
    "not_allowed_token_type",
    "user_not_found",
}


@dataclass(frozen=True)
class Conversation:
    channel_id: str
    name: str
    private: bool
    archived: bool
    creator: object


class SlackRefusal(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code

    def as_channel_error(self, receipt: str) -> ChannelError:
        if self.code == "credential_unavailable":
            return ChannelError(503, "slack_unavailable", receipt)
        return ChannelError(502, "slack_rejected", receipt)


class NotifySlack:
    def __init__(self, request: SlackCall = call) -> None:
        self._request = request

    def _call(self, method: str, args: JsonObject) -> JsonObject:
        read = method in READ_METHODS
        response = self._request_result(method, args, read)
        if response.get("ok") is True:
            return response
        self._raise_response_error(response, read)

    def _request_result(self, method: str, args: JsonObject, read: bool) -> JsonObject:
        try:
            return self._request("notify", method, args, read)
        except CredentialUnavailable:
            if not read:
                raise SlackRefusal("credential_unavailable") from None
            raise ChannelError(503, "slack_unavailable") from None
        except Exception:
            # A transport exception can carry credentials, and cannot prove that
            # Slack did not receive a write. Preserve only the classified outcome.
            raise ChannelError(
                503, "slack_unavailable" if read else "effect_uncertain"
            ) from None

    @staticmethod
    def _raise_response_error(response: JsonObject, read: bool) -> NoReturn:
        code = response.get("error")
        if (
            response.get("ok") is False
            and isinstance(code, str)
            and (read or code in DEFINITE_REFUSALS)
        ):
            raise SlackRefusal(code)
        raise ChannelError(503, "slack_unavailable" if read else "effect_uncertain")

    def verify_identity(self, workspace: Workspace) -> str:
        response = self._call("auth.test", {})
        bot_id = response.get("bot_id")
        if (
            response.get("team_id") != workspace.team_id
            or response.get("user_id") != workspace.notify_user_id
            or not isinstance(bot_id, str)
            or not slack_id(bot_id, "B")
        ):
            raise ChannelError(409, "workspace_conflict")
        return bot_id

    def conversation(self, workspace: Workspace, channel_id: str) -> Conversation:
        try:
            response = self._call("conversations.info", {"channel": channel_id})
        except SlackRefusal as exc:
            if exc.code == "channel_not_found":
                raise ChannelError(409, "channel_conflict") from None
            raise
        channel = response.get("channel")
        if not isinstance(channel, dict) or not self._valid_conversation(
            channel, workspace, channel_id
        ):
            raise ChannelError(409, "channel_conflict")
        return Conversation(
            channel_id,
            channel["name"],
            channel["is_private"],
            channel["is_archived"],
            channel.get("creator"),
        )

    @staticmethod
    def _valid_conversation(
        channel: JsonObject, workspace: Workspace, channel_id: str
    ) -> bool:
        shared = (
            "is_ext_shared",
            "is_pending_ext_shared",
            "is_shared",
            "is_org_shared",
        )
        return (
            channel.get("id") == channel_id
            and channel.get("context_team_id") == workspace.team_id
            and isinstance(channel.get("name"), str)
            and type(channel.get("is_private")) is bool
            and type(channel.get("is_archived")) is bool
            and all(channel.get(key) is False for key in shared)
            and all(channel.get(key) is not True for key in ("is_im", "is_mpim"))
        )

    def _member_pages(self, channel_id: str) -> Iterator[list[object]]:
        cursor = ""
        seen = {cursor}
        for _ in range(1000):
            response = self._call(
                "conversations.members",
                {"channel": channel_id, "limit": 200, "cursor": cursor},
            )
            members = response.get("members")
            metadata = response.get("response_metadata", {})
            if not isinstance(members, list) or not isinstance(metadata, dict):
                break
            yield members
            next_cursor = metadata.get("next_cursor", "")
            if next_cursor == "":
                return
            if not isinstance(next_cursor, str) or next_cursor in seen:
                break
            seen.add(next_cursor)
            cursor = next_cursor
        raise ChannelError(503, "slack_unavailable")

    def members(self, channel_id: str) -> set[str]:
        members = set()
        for page in self._member_pages(channel_id):
            for member in page:
                if not isinstance(member, str) or not slack_id(member, "UW"):
                    raise ChannelError(503, "slack_unavailable")
                members.add(member)
        return members

    def create(self, name: str) -> str:
        response = self._call(
            "conversations.create", {"name": name, "is_private": True}
        )
        channel = response.get("channel")
        channel_id = channel.get("id") if isinstance(channel, dict) else None
        if not isinstance(channel_id, str) or not slack_id(channel_id, "CG"):
            raise ChannelError(503, "effect_uncertain")
        return channel_id

    def invite(self, channel_id: str, user: str) -> None:
        self._call("conversations.invite", {"channel": channel_id, "users": user})

    def kick(self, channel_id: str, user: str) -> None:
        self._call("conversations.kick", {"channel": channel_id, "user": user})

    def archive(self, channel_id: str) -> None:
        self._call("conversations.archive", {"channel": channel_id})
