"""Shared command and authorization contract for Atrium agent-channel actions."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol
from uuid import UUID

AUDIENCE = "orchestra"
ATRIUM = "atrium"
PILOT_NAME = "marketing"
CHANNEL_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}")
RECEIPT = re.compile(r"[a-f0-9]{32}")
EVENT_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
REVISION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}")
SHA256 = re.compile(r"[a-f0-9]{64}")


class Agent(StrEnum):
    CMO = "cmo"
    CFO = "cfo"
    DOCS = "docs"
    BRIDGE = "bridge"


class Mode(StrEnum):
    BIND_EXISTING = "bind-existing"
    CREATE_PRIVATE = "create-private"
    PROVISION_IDENTITY = "provision-identity"


class ChannelError(Exception):
    def __init__(self, status: int, code: str, receipt: str | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.receipt = receipt


def slack_id(value: object, prefixes: str) -> bool:
    return (
        isinstance(value, str)
        and re.fullmatch(rf"[{prefixes}][A-Z0-9]{{1,63}}", value) is not None
    )


@dataclass(frozen=True)
class AgentTarget:
    app_id: str
    bot_user_id: str
    existing_channel_id: str | None = None


@dataclass(frozen=True)
class Workspace:
    team_id: str
    tenant_id: UUID
    notify_app_id: str
    notify_user_id: str
    operator_subject: str
    operator_user_id: str
    agents: Mapping[Agent, AgentTarget]

    def __post_init__(self) -> None:
        targets = dict(self.agents)
        if set(targets) != set(Agent) or not targets[Agent.CMO].existing_channel_id:
            raise ValueError("all agent mappings and the CMO channel ID are required")
        app_ids = [self.notify_app_id, *(target.app_id for target in targets.values())]
        users = [
            self.notify_user_id,
            self.operator_user_id,
            *(target.bot_user_id for target in targets.values()),
        ]
        channels = [
            a.existing_channel_id for a in targets.values() if a.existing_channel_id
        ]
        if not _valid_workspace_mapping(self, app_ids, users, channels):
            raise ValueError("invalid or ambiguous trusted Slack mapping")
        object.__setattr__(self, "agents", MappingProxyType(targets))


def _valid_workspace_mapping(
    workspace: Workspace,
    app_ids: list[str],
    users: list[str],
    channels: list[str],
) -> bool:
    typed_ids = (
        (app_ids, "A"),
        (users, "UW"),
        (channels, "CG"),
    )
    return (
        slack_id(workspace.team_id, "T")
        and bool(workspace.operator_subject)
        and all(
            slack_id(value, prefix) for values, prefix in typed_ids for value in values
        )
        and all(len(set(values)) == len(values) for values, _ in typed_ids)
    )


@dataclass(frozen=True)
class Command:
    verb: str
    agent: Agent
    name: str = ""
    mode: Mode | None = None
    receipt: str = ""
    revision: str = ""

    @classmethod
    def parse(cls, verb: str, payload: object) -> Command:
        if isinstance(payload, dict) and isinstance(payload.get("agent"), str):
            command = _parse_command(cls, verb, payload)
            if command is not None:
                return command
        raise ChannelError(400, "invalid_request")

    @property
    def scope(self) -> str:
        if self.verb == "rollback":
            return "agent-channel.rollback"
        if self.mode == Mode.CREATE_PRIVATE:
            return "agent-channel.create-private"
        return "agent-channel.bind"


def _parse_command(
    command_type: type[Command], verb: str, payload: dict[object, object]
) -> Command | None:
    try:
        raw_agent = payload["agent"]
        if not isinstance(raw_agent, str):
            return None
        agent = Agent(raw_agent)
        if verb == "ensure":
            return _parse_ensure(command_type, agent, payload)
        if verb == "rollback":
            return _parse_rollback(command_type, agent, payload)
    except (KeyError, ValueError):
        pass
    return None


def _parse_ensure(
    command_type: type[Command], agent: Agent, payload: dict[object, object]
) -> Command | None:
    if payload.keys() == {"agent", "name", "mode"}:
        name, raw_mode = payload["name"], payload["mode"]
        if not isinstance(raw_mode, str):
            return None
        mode = Mode(raw_mode)
        if (
            mode != Mode.PROVISION_IDENTITY
            and isinstance(name, str)
            and CHANNEL_NAME.fullmatch(name)
        ):
            return command_type("ensure", agent, name, mode)
    if payload.keys() == {"agent", "mode", "revision"}:
        revision = payload["revision"]
        if (
            payload["mode"] == Mode.PROVISION_IDENTITY
            and isinstance(revision, str)
            and REVISION.fullmatch(revision)
        ):
            return command_type(
                "ensure", agent, mode=Mode.PROVISION_IDENTITY, revision=revision
            )
    return None


def _parse_rollback(
    command_type: type[Command], agent: Agent, payload: dict[object, object]
) -> Command | None:
    if payload.keys() == {"agent", "receipt"}:
        receipt = payload["receipt"]
        if isinstance(receipt, str) and RECEIPT.fullmatch(receipt):
            return command_type("rollback", agent, receipt=receipt)
    return None


@dataclass(frozen=True)
class Credentials:
    authorization: str = field(repr=False)
    action_proof: str = field(repr=False)


@dataclass(frozen=True)
class ApprovedCard:
    display_name: str
    icon_sha256: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.display_name, str)
            or not 1 <= len(self.display_name) <= 35
            or not self.display_name.isprintable()
            or self.display_name.strip() != self.display_name
            or not isinstance(self.icon_sha256, str)
            or not SHA256.fullmatch(self.icon_sha256)
        ):
            raise ValueError("invalid approved Slack card")


@dataclass(frozen=True)
class VerifiedClick:
    event_id: str
    actor_subject: str
    service_subject: str
    audience: str
    tenant_id: UUID
    workspace_id: str
    command: Command
    card: ApprovedCard | None = None


class TesseraVerifier(Protocol):
    def verify_service(
        self, token: str, *, audience: str, tenant_id: UUID, scope: str
    ) -> Mapping[str, object]:
        """Verify signature, issuer, expiry, registered service grant and context."""


class AtriumClickVerifier(Protocol):
    def verify_click(self, proof: str) -> VerifiedClick:
        """Authenticate the Atrium attestation and verify its expiry and click grant."""


def authorize(
    workspace: Workspace,
    tessera: TesseraVerifier,
    atrium: AtriumClickVerifier,
    command: Command,
    credentials: Credentials,
) -> VerifiedClick:
    bearer = _bearer(credentials.authorization)
    claims = _service_claims(workspace, tessera, command, bearer)
    _authorize_claims(workspace, command, claims)
    click = _verified_click(atrium, credentials.action_proof)
    if not _authorized_click(workspace, command, click):
        raise ChannelError(403, "forbidden")
    return click


def _bearer(authorization: str) -> str:
    scheme, _, bearer = authorization.partition(" ")
    if (
        scheme.lower() != "bearer"
        or not bearer
        or len(bearer.split()) != 1
        or bearer.strip() != bearer
    ):
        raise ChannelError(401, "invalid_credential")
    return bearer


def _service_claims(
    workspace: Workspace,
    tessera: TesseraVerifier,
    command: Command,
    bearer: str,
) -> Mapping[str, object]:
    try:
        return tessera.verify_service(
            bearer,
            audience=AUDIENCE,
            tenant_id=workspace.tenant_id,
            scope=command.scope,
        )
    except ValueError:
        raise ChannelError(401, "invalid_credential") from None


def _authorize_claims(
    workspace: Workspace, command: Command, claims: Mapping[str, object]
) -> None:
    scopes = claims.get("scope")
    if (
        claims.get("token_use") != "service"
        or claims.get("aud") != AUDIENCE
        or claims.get("sub") != ATRIUM
        or claims.get("client_id") != ATRIUM
        or claims.get("tenant_id") != str(workspace.tenant_id)
        or not isinstance(scopes, str)
        or command.scope not in scopes.split()
    ):
        raise ChannelError(403, "forbidden")


def _verified_click(atrium: AtriumClickVerifier, proof: str) -> VerifiedClick:
    if not proof:
        raise ChannelError(403, "forbidden")
    try:
        return atrium.verify_click(proof)
    except ValueError:
        raise ChannelError(403, "forbidden") from None


def _authorized_click(
    workspace: Workspace, command: Command, click: VerifiedClick
) -> bool:
    return not (
        click.actor_subject != workspace.operator_subject
        or click.service_subject != ATRIUM
        or click.audience != AUDIENCE
        or click.tenant_id != workspace.tenant_id
        or click.workspace_id != workspace.team_id
        or click.command != command
        or not EVENT_ID.fullmatch(click.event_id)
        or (command.mode == Mode.PROVISION_IDENTITY)
        != isinstance(click.card, ApprovedCard)
    )
