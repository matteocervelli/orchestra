"""Durable operation receipts and bindings, protected by a workspace lock."""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Self
from uuid import uuid4

from orchestra.agent_channel_contract import Agent, ChannelError, Mode, slack_id


@dataclass
class Operation:
    receipt: str
    agent: Agent
    name: str
    mode: Mode
    policy: list[str]
    previous_channel_id: str | None
    channel_id: str | None = None
    created: bool = False
    invited: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    pending: str = ""
    pending_user: str = ""
    undoing: bool = False
    state: str = "open"
    revision: str = ""
    workspace_id: str = ""
    display_name: str = ""
    icon_sha256: str = ""
    app_id: str = ""
    bot_id: str = ""
    bot_user_id: str = ""
    notify_bot_id: str = ""
    identity_steps: list[str] = field(default_factory=list)
    identity_undone: list[str] = field(default_factory=list)

    @classmethod
    def start(
        cls,
        agent: Agent,
        name: str,
        mode: Mode,
        policy: list[str],
        previous: str | None,
    ) -> Self:
        return cls(uuid4().hex, agent, name, mode, policy, previous)


class ChannelJournal:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    @contextmanager
    def session(self, workspace: str) -> Iterator[JournalSession]:
        if not slack_id(workspace, "T"):
            raise ValueError("invalid workspace ID")
        # A host-owned private directory is required. Lock across agents to prevent
        # two receipts from acquiring the same Slack channel.
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory = self.directory.lstat()
        if directory.st_uid != os.geteuid() or directory.st_mode & 0o077:
            raise PermissionError("journal requires a private host-owned directory")
        with (self.directory / f"{workspace}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with closing(
                sqlite3.connect(self.directory / f"{workspace}.sqlite3")
            ) as db:
                db.execute("PRAGMA synchronous=FULL")
                yield JournalSession(db)


class JournalSession:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS operations (
                receipt TEXT PRIMARY KEY, agent TEXT NOT NULL, state TEXT NOT NULL,
                channel_id TEXT, name TEXT NOT NULL, payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clicks (
                event_id TEXT PRIMARY KEY, verb TEXT NOT NULL, receipt TEXT NOT NULL
            );
            """
        )

    def _operation(self, query: str, value: str) -> Operation | None:
        row = self.db.execute(query, (value,)).fetchone()
        return Operation(**json.loads(row[0])) if row else None

    def get(self, receipt: str) -> Operation | None:
        return self._operation(
            "SELECT payload FROM operations WHERE receipt = ?", receipt
        )

    def latest(self, agent: Agent) -> Operation | None:
        return self._operation(
            "SELECT payload FROM operations WHERE agent = ? AND state != 'rolled_back' "
            "ORDER BY rowid DESC LIMIT 1",
            agent,
        )

    def binding(self, agent: Agent) -> str | None:
        latest = self.latest(agent)
        if latest is not None and latest.state == "reverting":
            return None
        row = self.db.execute(
            "SELECT channel_id FROM operations WHERE agent = ? AND state = 'committed' "
            "ORDER BY rowid DESC LIMIT 1",
            (agent,),
        ).fetchone()
        return str(row[0]) if row and row[0] is not None else None

    def pending_identity_jobs(self) -> list[tuple[str, str]]:
        return [
            (receipt, "rollback" if state == "reverting" else "ensure")
            for receipt, state in self.db.execute(
                "SELECT receipt, state FROM operations "
                "WHERE state IN ('open', 'reverting') "
                "AND json_extract(payload, '$.mode') = ?",
                (Mode.PROVISION_IDENTITY,),
            )
        ]

    def identity_known(self, op: Operation) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM operations WHERE receipt != ? "
                "AND (json_extract(payload, '$.app_id') = ? "
                "OR json_extract(payload, '$.bot_id') = ? "
                "OR json_extract(payload, '$.bot_user_id') = ?) LIMIT 1",
                (
                    op.receipt,
                    op.app_id or None,
                    op.bot_id or None,
                    op.bot_user_id or None,
                ),
            ).fetchone()
            is not None
        )

    def reserved(self, op: Operation) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM operations WHERE agent != ? AND state != 'rolled_back' "
                "AND (name = ? OR channel_id = ?) LIMIT 1",
                (op.agent, op.name, op.channel_id),
            ).fetchone()
            is not None
        )

    def previously_known(self, op: Operation) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM operations "
                "WHERE receipt != ? AND channel_id = ? LIMIT 1",
                (op.receipt, op.channel_id),
            ).fetchone()
            is not None
        )

    def clicked(self, event_id: str, verb: str) -> Operation | None:
        row = self.db.execute(
            "SELECT verb, receipt FROM clicks WHERE event_id = ?", (event_id,)
        ).fetchone()
        if row is None:
            return None
        operation = self.get(row[1])
        if row[0] != verb or operation is None:
            raise ChannelError(409, "receipt_conflict")
        return operation

    def remember(self, op: Operation, event_id: str, verb: str) -> None:
        with self.db:
            self._write(op)
            self.db.execute(
                "INSERT INTO clicks VALUES (?, ?, ?)", (event_id, verb, op.receipt)
            )

    def save(self, op: Operation) -> None:
        with self.db:
            self._write(op)

    def _write(self, op: Operation) -> None:
        self.db.execute(
            """
            INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(receipt) DO UPDATE SET state = excluded.state,
                channel_id = excluded.channel_id, payload = excluded.payload
            """,
            (
                op.receipt,
                op.agent,
                op.state,
                op.channel_id,
                op.name,
                json.dumps(asdict(op)),
            ),
        )
