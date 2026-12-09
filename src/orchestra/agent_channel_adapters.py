"""Unmounted HTTP and MCP handlers and a thin stdin/stdout CLI adapter."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TextIO

from orchestra.agent_channel_contract import ChannelError, Credentials
from orchestra.agent_channel_service import AgentChannelService
from orchestra.slack_api import JsonObject

API_PATH = "/v1/agent-channels"
ACTIONS = ("ensure", "rollback")
MAX_REQUEST = 16_384


@dataclass(frozen=True)
class Response:
    status: int
    body: JsonObject

    @classmethod
    def error(cls, status: int, code: str, receipt: str | None = None) -> Response:
        return cls(status, {"error": code, **({"receipt": receipt} if receipt else {})})


def _unique_pairs(pairs: list[tuple[str, object]]) -> JsonObject:
    result: JsonObject = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


class AgentChannelAdapters:
    def __init__(self, service: AgentChannelService | None = None) -> None:
        self.service = service

    def invoke(self, verb: str, args: object, credentials: Credentials) -> Response:
        if self.service is None:
            return Response.error(503, "disabled")
        try:
            result = self.service.execute(verb, args, credentials)
            status = 202 if result.get("status") in ("queued", "reverting") else 200
            return Response(status, result)
        except ChannelError as exc:
            return Response.error(exc.status, exc.code, exc.receipt)

    def api(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes
    ) -> Response:
        """Return an HTTP status and JSON body for the host's route."""
        verb = path.removeprefix(f"{API_PATH}/")
        if path != f"{API_PATH}/{verb}" or verb not in ACTIONS:
            return Response.error(404, "route_not_found")
        if method != "POST":
            return Response.error(405, "method_not_allowed")
        if self.service is None:
            return Response.error(503, "disabled")
        normalized = _authentication_headers(headers)
        if normalized is None:
            return Response.error(400, "invalid_request")
        credentials = Credentials(
            normalized.get("authorization", ""),
            normalized.get("x-atrium-action-proof", ""),
        )
        if len(body) > MAX_REQUEST:
            return Response.error(413, "request_too_large")
        try:
            args: object = json.loads(body, object_pairs_hook=_unique_pairs)
        except (ValueError, RecursionError):
            return Response.error(400, "invalid_request")
        return self.invoke(verb, args, credentials)

    def mcp(self, tool: str, args: object, credentials: Credentials) -> Response:
        """Run a tool using request metadata supplied by the MCP host."""
        verb = tool.removeprefix("agent_channel_")
        if tool != f"agent_channel_{verb}" or verb not in ACTIONS:
            return Response.error(404, "tool_not_found")
        return self.invoke(verb, args, credentials)


def _authentication_headers(headers: Mapping[str, str]) -> dict[str, str] | None:
    normalized: dict[str, str] = {}
    for raw_name, value in headers.items():
        name = raw_name.lower()
        if name not in {"authorization", "x-atrium-action-proof"}:
            continue
        if name in normalized or "," in value:
            return None
        normalized[name] = value
    return normalized


def cli(
    argv: Sequence[str],
    stdin: TextIO,
    stdout: TextIO,
    adapters: AgentChannelAdapters | None = None,
) -> int:
    if len(argv) != 1 or argv[0] not in ACTIONS:
        response = Response.error(400, "invalid_request")
    elif adapters is None or adapters.service is None:
        response = Response.error(503, "disabled")
    else:
        response = _cli_request(argv[0], stdin, adapters)
    print(json.dumps(response.body), file=stdout)
    return 0 if 200 <= response.status < 300 else 1


def _cli_request(verb: str, stdin: TextIO, adapters: AgentChannelAdapters) -> Response:
    raw = stdin.read(MAX_REQUEST + 1)
    if len(raw.encode()) > MAX_REQUEST:
        return Response.error(413, "request_too_large")
    try:
        envelope: object = json.loads(raw, object_pairs_hook=_unique_pairs)
    except (ValueError, RecursionError):
        return Response.error(400, "invalid_request")
    if (
        not isinstance(envelope, dict)
        or envelope.keys() != {"authorization", "action_proof", "arguments"}
        or not isinstance(envelope["authorization"], str)
        or not isinstance(envelope["action_proof"], str)
    ):
        return Response.error(400, "invalid_request")
    credentials = Credentials(envelope["authorization"], envelope["action_proof"])
    return adapters.invoke(verb, envelope["arguments"], credentials)
