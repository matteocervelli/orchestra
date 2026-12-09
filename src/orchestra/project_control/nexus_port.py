"""Lazy connector to the Nexus project-control public helpers and Atrium reads."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from .slack_bridge import (
    ITEM_TYPE,
    MAX_PAGE,
    PROJECT,
    ROLE,
    SOURCE_ID,
    BridgeError,
    Row,
    WorkItemPage,
)

if TYPE_CHECKING:
    from .slack_runtime import RuntimeConfig


class ReadResponse(Protocol):
    def raise_for_status(self) -> object: ...
    def json(self) -> object: ...


class ServiceClient(Protocol):
    def get(self, path: str, *, params: Mapping[str, str | int]) -> ReadResponse:
        del path, params
        raise NotImplementedError


class NexusAPI(Protocol):
    def ControlBinding(
        _self, *, channel: str, thread_ts: str, user: str, project: str
    ) -> object:
        del channel, thread_ts, user, project
        raise NotImplementedError

    def ControlConfig(
        _self,
        *,
        binding: object,
        executable: Path,
        collector_config: Path,
        command_revision: str,
        config_sha256: str,
        enabled: bool,
    ) -> object:
        del (
            binding,
            executable,
            collector_config,
            command_revision,
            config_sha256,
            enabled,
        )
        raise NotImplementedError

    def enqueue_control(
        _self, _client: ServiceClient, _event: Row, _trusted_config: object
    ) -> Row: ...

    def read_control_result(
        _self, _client: ServiceClient, _item_id: str, _trusted_config: object
    ) -> Row: ...


@dataclass(frozen=True, slots=True)
class NexusPorts:
    enqueue: Callable[[Row], Row]
    scan: Callable[[int], WorkItemPage]
    read: Callable[[str], Row]


def _scan(client: ServiceClient, limit: int) -> WorkItemPage:
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
        raise ValueError("invalid project control scan limit")
    response = client.get(
        "/api/work_items", params={"agent_role": ROLE, "limit": limit}
    )
    response.raise_for_status()
    rows = _scan_rows(response.json(), limit)
    return WorkItemPage(
        tuple(_control_rows(rows)),
        incomplete=len(rows) == limit,
    )


def _scan_rows(value: object, limit: int) -> list[dict[str, object]]:
    if (
        not isinstance(value, list)
        or len(value) > limit
        or any(not isinstance(row, dict) for row in value)
    ):
        raise BridgeError("invalid project control scan response")
    return cast(list[dict[str, object]], value)


def _control_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    return [
        row
        for row in rows
        if row.get("source_id") == SOURCE_ID
        and row.get("type") == ITEM_TYPE
        and row.get("agent_role") == ROLE
    ]


def connect(client: ServiceClient, config: RuntimeConfig) -> NexusPorts:
    """Use the caller's authenticated client and Nexus's fixed intake contract."""
    module = cast(NexusAPI, import_module("nexus.project_control"))
    binding = config.binding
    trusted = module.ControlConfig(
        binding=module.ControlBinding(
            channel=binding.channel,
            thread_ts=binding.thread_ts,
            user=binding.user,
            project=PROJECT,
        ),
        executable=config.executable,
        collector_config=config.collector_config,
        command_revision=binding.command_revision,
        config_sha256=binding.config_sha256,
        enabled=binding.enabled,
    )

    def enqueue(event: Row) -> Row:
        return module.enqueue_control(client, event, trusted)

    def scan(limit: int) -> WorkItemPage:
        return _scan(client, limit)

    def read(item_id: str) -> Row:
        return module.read_control_result(client, item_id, trusted)

    return NexusPorts(enqueue, scan, read)
