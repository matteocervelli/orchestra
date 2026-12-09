"""Ensure and compensate a Slack agent binding after a verified Atrium click."""

from __future__ import annotations

import sqlite3
from dataclasses import replace

from orchestra.agent_channel_contract import (
    PILOT_NAME,
    Agent,
    ApprovedCard,
    AtriumClickVerifier,
    ChannelError,
    Command,
    Credentials,
    Mode,
    TesseraVerifier,
    VerifiedClick,
    Workspace,
    authorize,
)
from orchestra.agent_channel_identity import (
    IdentityJob,
    IdentityQueue,
    IdentityWorkflow,
    identity_receipt,
    identity_result,
)
from orchestra.agent_channel_journal import ChannelJournal, JournalSession, Operation
from orchestra.agent_channel_slack import Conversation, NotifySlack, SlackRefusal
from orchestra.slack_api import JsonObject


class AgentChannelService:
    def __init__(
        self,
        workspace: Workspace,
        tessera: TesseraVerifier,
        atrium: AtriumClickVerifier,
        slack: NotifySlack,
        journal: ChannelJournal,
        *,
        identity: IdentityWorkflow | None = None,
        queue: IdentityQueue | None = None,
    ) -> None:
        self.workspace = workspace
        self.tessera = tessera
        self.atrium = atrium
        self.slack = slack
        self.journal = journal
        self.identity = identity
        self.queue = queue

    def execute(
        self, verb: str, payload: object, credentials: Credentials
    ) -> JsonObject:
        command = Command.parse(verb, payload)
        if command.mode == Mode.PROVISION_IDENTITY:
            self._identity_workflow()
        try:
            click = authorize(
                self.workspace, self.tessera, self.atrium, command, credentials
            )
        except (OSError, RuntimeError):
            raise ChannelError(503, "authorization_unavailable") from None
        try:
            with self.journal.session(self.workspace.team_id) as journal:
                op = self._admit_click(journal, click)
        except (OSError, sqlite3.Error):
            raise ChannelError(503, "journal_unavailable") from None
        if isinstance(op, Operation):
            if (op.state, verb) in {("open", "ensure"), ("reverting", "rollback")}:
                self._enqueue(op.receipt, verb)
            return identity_result(op)
        return op

    def _admit_click(
        self, journal: JournalSession, click: VerifiedClick
    ) -> Operation | JsonObject:
        command = click.command
        if command.mode == Mode.PROVISION_IDENTITY:
            return self._admit_identity(journal, click)
        if command.verb == "rollback":
            op = journal.get(command.receipt)
            if op is not None and op.mode == Mode.PROVISION_IDENTITY:
                return self._admit_identity_rollback(journal, click, op)
            return self._rollback(journal, command, click.event_id)
        if command.agent == Agent.CMO and (
            self.identity is not None or self.queue is not None
        ):
            raise ChannelError(409, "identity_revision_required")
        return self._ensure(journal, command, click.event_id)

    def _identity_workflow(self) -> IdentityWorkflow:
        if self.identity is None or self.queue is None:
            raise ChannelError(503, "disabled")
        return self.identity

    def _admit_identity(
        self, journal: JournalSession, click: VerifiedClick
    ) -> Operation:
        cmd = click.command
        workflow = self._identity_workflow()
        card = click.card
        if card is None:
            raise ChannelError(403, "forbidden")
        receipt = identity_receipt(self.workspace, cmd.agent, cmd.revision)
        replay = journal.clicked(click.event_id, cmd.verb)
        op = journal.get(receipt)
        if replay is not None and (op is None or replay.receipt != receipt):
            raise ChannelError(409, "receipt_conflict")
        if op is not None:
            self._validate_identity_replay(op, cmd, card, workflow, receipt)
        else:
            op = self._new_identity_operation(journal, cmd, card, workflow, receipt)
        if replay is None:
            journal.remember(op, click.event_id, cmd.verb)
        return op

    def _validate_identity_replay(
        self,
        op: Operation,
        cmd: Command,
        card: ApprovedCard,
        workflow: IdentityWorkflow,
        receipt: str,
    ) -> None:
        expected = (cmd.agent, Mode.PROVISION_IDENTITY, cmd.revision)
        actual = (op.agent, op.mode, op.revision)
        if actual != expected:
            raise ChannelError(409, "receipt_conflict", receipt)
        if (op.display_name, op.icon_sha256) != (card.display_name, card.icon_sha256):
            raise ChannelError(409, "receipt_conflict", receipt)
        if op.state != "open":
            return
        destination = self._destination_with_receipt(workflow, cmd.agent, receipt)
        if op.policy != self._policy() or op.channel_id != destination:
            raise ChannelError(409, "mapping_changed", receipt)

    def _new_identity_operation(
        self,
        journal: JournalSession,
        cmd: Command,
        card: ApprovedCard,
        workflow: IdentityWorkflow,
        receipt: str,
    ) -> Operation:
        channel = workflow.destination(self.workspace, cmd.agent)
        latest = journal.latest(cmd.agent)
        if latest and (
            latest.mode == Mode.PROVISION_IDENTITY or latest.state != "committed"
        ):
            raise ChannelError(409, "receipt_conflict", latest.receipt)
        op = Operation(
            receipt,
            cmd.agent,
            PILOT_NAME,
            Mode.PROVISION_IDENTITY,
            self._policy(),
            journal.binding(cmd.agent),
            channel_id=channel,
            revision=cmd.revision,
            workspace_id=self.workspace.team_id,
            display_name=card.display_name,
            icon_sha256=card.icon_sha256,
        )
        if journal.reserved(op):
            raise ChannelError(409, "channel_conflict")
        return op

    def _destination_with_receipt(
        self, workflow: IdentityWorkflow, agent: Agent, receipt: str
    ) -> str:
        try:
            return workflow.destination(self.workspace, agent)
        except ChannelError as exc:
            raise ChannelError(exc.status, exc.code, receipt) from None

    def _admit_identity_rollback(
        self, journal: JournalSession, click: VerifiedClick, op: Operation
    ) -> Operation:
        self._identity_workflow()
        if op.agent != click.command.agent or op.receipt != identity_receipt(
            self.workspace, op.agent, op.revision
        ):
            raise ChannelError(404, "receipt_not_found")
        replay = journal.clicked(click.event_id, click.command.verb)
        if replay is not None and replay.receipt != op.receipt:
            raise ChannelError(409, "receipt_conflict")
        if op.state != "rolled_back":
            latest = journal.latest(op.agent)
            if latest is None or latest.receipt != op.receipt:
                raise ChannelError(409, "receipt_conflict", op.receipt)
            op = replace(op, state="reverting")
        if replay is None:
            journal.remember(op, click.event_id, click.command.verb)
        return op

    def _enqueue(self, receipt: str, action: str) -> None:
        if self.queue is None:
            raise ChannelError(503, "disabled", receipt)
        try:
            self.queue.enqueue(IdentityJob(self.workspace.team_id, receipt, action))
        except Exception:
            raise ChannelError(503, "dispatch_unavailable", receipt) from None

    def resume_identity_dispatch(self) -> None:
        """Recover admissions interrupted before the host queue acknowledged them."""
        self._identity_workflow()
        try:
            with self.journal.session(self.workspace.team_id) as journal:
                jobs = journal.pending_identity_jobs()
        except (OSError, sqlite3.Error):
            raise ChannelError(503, "journal_unavailable") from None
        for receipt, action in jobs:
            self._enqueue(receipt, action)

    def process_identity(self, payload: object) -> JsonObject:
        """Accept only a reference to an already authorized admission."""
        workflow = self._identity_workflow()
        job = IdentityJob.parse(payload)
        if job.workspace_id != self.workspace.team_id:
            raise ChannelError(409, "workspace_conflict")
        try:
            with self.journal.session(job.workspace_id) as journal:
                op = self._identity_operation(journal, job)
                expected = "open" if job.action == "ensure" else "reverting"
                if op.state != expected:
                    return identity_result(op)
                return workflow.run(journal, op, self.workspace, self.slack)
        except ChannelError as exc:
            raise ChannelError(exc.status, exc.code, job.receipt) from None
        except SlackRefusal as exc:
            raise exc.as_channel_error(job.receipt) from None
        except (OSError, sqlite3.Error):
            raise ChannelError(503, "journal_unavailable", job.receipt) from None

    def _identity_operation(
        self, journal: JournalSession, job: IdentityJob
    ) -> Operation:
        op = journal.get(job.receipt)
        if op is None or op.mode != Mode.PROVISION_IDENTITY:
            raise ChannelError(404, "receipt_not_found")
        expected_receipt = identity_receipt(self.workspace, op.agent, op.revision)
        if op.workspace_id != job.workspace_id or op.receipt != expected_receipt:
            raise ChannelError(409, "mapping_changed")
        if op.state == "open" and op.policy != self._policy():
            raise ChannelError(409, "mapping_changed")
        return op

    def _policy(self) -> list[str]:
        policy = [
            str(self.workspace.tenant_id),
            self.workspace.operator_subject,
            self.workspace.notify_app_id,
            self.workspace.notify_user_id,
            self.workspace.operator_user_id,
        ]
        for agent in Agent:
            target = self.workspace.agents[agent]
            policy.extend(
                [
                    agent,
                    target.app_id,
                    target.bot_user_id,
                    target.existing_channel_id or "",
                ]
            )
        return policy

    def _admit(self, command: Command) -> None:
        if (command.agent == Agent.CMO or command.name == PILOT_NAME) and (
            (command.agent, command.name, command.mode)
            != (
                Agent.CMO,
                PILOT_NAME,
                Mode.BIND_EXISTING,
            )
        ):
            raise ChannelError(403, "pilot_policy")
        if (
            command.mode == Mode.BIND_EXISTING
            and not self.workspace.agents[command.agent].existing_channel_id
        ):
            raise ChannelError(409, "channel_conflict")

    def _ensure_receipt(
        self, journal: JournalSession, cmd: Command, event: str
    ) -> Operation:
        latest = journal.latest(cmd.agent)
        if latest and latest.mode == Mode.PROVISION_IDENTITY:
            raise ChannelError(409, "receipt_conflict")
        replay = journal.clicked(event, "ensure")
        if replay is not None:
            return self._validated_replay(latest, replay, cmd)
        op = self._reusable_operation(latest, cmd)
        if op is None:
            op = self._new_channel_operation(journal, cmd)
        journal.remember(op, event, "ensure")
        return op

    @staticmethod
    def _reusable_operation(latest: Operation | None, cmd: Command) -> Operation | None:
        same_request = latest is not None and (latest.name, latest.mode) == (
            cmd.name,
            cmd.mode,
        )
        if latest and (latest.undoing or (latest.state == "open" and not same_request)):
            raise ChannelError(409, "receipt_conflict", latest.receipt)
        if latest and same_request:
            return latest
        return None

    @staticmethod
    def _validated_replay(
        latest: Operation | None, replay: Operation, cmd: Command
    ) -> Operation:
        if latest is None or replay.receipt != latest.receipt or replay.undoing:
            raise ChannelError(409, "receipt_conflict")
        if (replay.name, replay.mode) != (cmd.name, cmd.mode):
            raise ChannelError(409, "receipt_conflict")
        return replay

    def _new_channel_operation(
        self, journal: JournalSession, cmd: Command
    ) -> Operation:
        if cmd.mode is None:
            raise ChannelError(400, "invalid_request")
        return Operation.start(
            cmd.agent,
            cmd.name,
            cmd.mode,
            self._policy(),
            journal.binding(cmd.agent),
        )

    def _ensure(
        self, journal: JournalSession, cmd: Command, event_id: str
    ) -> JsonObject:
        self._admit(cmd)
        op = self._ensure_receipt(journal, cmd, event_id)
        try:
            if op.pending:
                raise ChannelError(503, "effect_uncertain")
            if journal.reserved(op):
                raise ChannelError(409, "channel_conflict")
            self._verify_workspace(op)
            self._locate(journal, op)
            channel_id = self._verified_channel(op).channel_id
            needed = (
                self.workspace.agents[cmd.agent].bot_user_id,
                self.workspace.operator_user_id,
            )
            if op.state == "open":
                self._invite_missing(journal, op, channel_id, needed)
            if not {*needed, self.workspace.notify_user_id} <= self.slack.members(
                channel_id
            ):
                raise ChannelError(409, "membership_conflict")
            self._verified_channel(op)
            op.state = "committed"
            journal.save(op)
            return {"receipt": op.receipt, "channel_id": channel_id}
        except ChannelError as exc:
            raise ChannelError(exc.status, exc.code, op.receipt) from None
        except SlackRefusal as exc:
            raise exc.as_channel_error(op.receipt) from None

    def _verify_workspace(self, op: Operation) -> None:
        if op.policy != self._policy():
            raise ChannelError(409, "mapping_changed")
        self.slack.verify_identity(self.workspace)

    def _locate(self, journal: JournalSession, op: Operation) -> None:
        if op.channel_id is not None:
            return
        if op.mode == Mode.BIND_EXISTING:
            op.channel_id = self.workspace.agents[op.agent].existing_channel_id
            if journal.reserved(op):
                raise ChannelError(409, "channel_conflict")
            self._verified_channel(op)
            journal.save(op)
            return
        self._intent(journal, op, "create")
        try:
            op.channel_id = self.slack.create(op.name)
        except SlackRefusal as exc:
            self._clear(journal, op)
            if exc.code == "name_taken":
                raise ChannelError(409, "channel_conflict") from None
            raise
        if journal.previously_known(op) or any(
            target.existing_channel_id == op.channel_id
            for target in self.workspace.agents.values()
        ):
            journal.save(op)
            raise ChannelError(503, "effect_uncertain")
        op.created = True
        self._clear(journal, op)

    def _verified_channel(
        self, op: Operation, *, allow_archived: bool = False
    ) -> Conversation:
        if op.channel_id is None:
            raise ChannelError(409, "channel_conflict")
        channel = self.slack.conversation(self.workspace, op.channel_id)
        if channel.name != op.name or (channel.archived and not allow_archived):
            raise ChannelError(409, "channel_conflict")
        if op.mode == Mode.CREATE_PRIVATE and not self._owned_private_channel(
            op, channel
        ):
            raise ChannelError(409, "channel_conflict")
        return channel

    def _owned_private_channel(self, op: Operation, channel: Conversation) -> bool:
        return (
            op.created
            and channel.private
            and channel.creator == self.workspace.notify_user_id
            and channel.channel_id
            != self.workspace.agents[Agent.CMO].existing_channel_id
            and channel.name != PILOT_NAME
        )

    def _invite_missing(
        self,
        journal: JournalSession,
        op: Operation,
        channel_id: str,
        needed: tuple[str, str],
    ) -> None:
        for user in needed:
            members = self.slack.members(channel_id)
            if self.workspace.notify_user_id not in members:
                raise ChannelError(409, "membership_conflict")
            if user in members:
                continue
            if user in op.invited:
                raise ChannelError(409, "membership_conflict")
            self._verified_channel(op)
            self._intent(journal, op, "invite", user)
            try:
                self.slack.invite(channel_id, user)
            except SlackRefusal as exc:
                self._clear(journal, op)
                if exc.code != "already_in_channel":
                    raise
            else:
                op.invited.append(user)
                self._clear(journal, op)

    def _rollback(
        self, journal: JournalSession, cmd: Command, event_id: str
    ) -> JsonObject:
        op = journal.get(cmd.receipt)
        if op is None or op.agent != cmd.agent:
            raise ChannelError(404, "receipt_not_found")
        replay = self._rollback_replay(journal, op, event_id)
        result: JsonObject = {
            "receipt": op.receipt,
            "binding_channel_id": op.previous_channel_id,
        }
        if op.state == "rolled_back":
            return result
        self._admit_rollback(journal, op, replay, event_id)
        try:
            self._compensate(journal, op)
            op.state = "rolled_back"
            journal.save(op)
            return result
        except ChannelError as exc:
            raise ChannelError(exc.status, exc.code, op.receipt) from None
        except SlackRefusal as exc:
            raise exc.as_channel_error(op.receipt) from None

    @staticmethod
    def _rollback_replay(
        journal: JournalSession, op: Operation, event_id: str
    ) -> Operation | None:
        replay = journal.clicked(event_id, "rollback")
        if replay is not None and replay.receipt != op.receipt:
            raise ChannelError(409, "receipt_conflict")
        return replay

    @staticmethod
    def _admit_rollback(
        journal: JournalSession,
        op: Operation,
        replay: Operation | None,
        event_id: str,
    ) -> None:
        latest = journal.latest(op.agent)
        if latest is None or latest.receipt != op.receipt:
            raise ChannelError(409, "receipt_conflict", op.receipt)
        if replay is None:
            journal.remember(op, event_id, "rollback")

    def _compensate(self, journal: JournalSession, op: Operation) -> None:
        if op.pending in {"create", "invite"}:
            # Membership or name observed after an ambiguous write proves no ownership.
            raise ChannelError(503, "effect_uncertain")
        if op.channel_id is None or (not op.created and not op.invited):
            return
        self._verify_workspace(op)
        channel = self._verified_channel(op, allow_archived=op.created)
        op.undoing = True
        journal.save(op)
        if op.created:
            self._archive(journal, op, channel)
        else:
            self._remove_invites(journal, op, channel.channel_id)

    def _archive(
        self, journal: JournalSession, op: Operation, channel: Conversation
    ) -> None:
        if channel.archived:
            op.pending, op.pending_user = "", ""
            return
        if op.pending:
            raise ChannelError(503, "effect_uncertain")
        self._intent(journal, op, "archive")
        try:
            self.slack.archive(channel.channel_id)
        except SlackRefusal as exc:
            self._clear(journal, op)
            if exc.code != "already_archived":
                raise
            if not self._verified_channel(op, allow_archived=True).archived:
                raise ChannelError(409, "channel_conflict") from None
        op.pending, op.pending_user = "", ""

    def _remove_invites(
        self, journal: JournalSession, op: Operation, channel_id: str
    ) -> None:
        for user in reversed(op.invited):
            if user in op.removed:
                continue
            self._verified_channel(op)
            members = self.slack.members(channel_id)
            if (op.pending and op.pending_user != user) or (
                op.pending and user in members
            ):
                raise ChannelError(503, "effect_uncertain")
            if user in members:
                self._intent(journal, op, "kick", user)
                try:
                    self.slack.kick(channel_id, user)
                except SlackRefusal:
                    self._clear(journal, op)
                    raise
            op.removed.append(user)
            self._clear(journal, op)

    @staticmethod
    def _intent(
        journal: JournalSession, op: Operation, effect: str, user: str = ""
    ) -> None:
        op.pending, op.pending_user = effect, user
        journal.save(op)

    @staticmethod
    def _clear(journal: JournalSession, op: Operation) -> None:
        op.pending, op.pending_user = "", ""
        journal.save(op)
