"""Background loops must only touch sessions that can actually change.

The follow-up reconciler and the work coordinator used to decode every session,
transcript and job on each pass, keeping a core busy on idle Bridges.
"""

from __future__ import annotations

import threading

import pytest

from backend.app.application.services.message_service import MessageService
from backend.app.application.services.work_coordinator import WorkCoordinator
from backend.app.domain.entities.agent_configuration import (
    AgentId,
    AgentTriggerSource,
)
from backend.app.domain.entities.chat_message import (
    ChatMessage,
    ChatMessageAuthorType,
    ChatMessageReasonCode,
    ChatMessageRole,
    ChatMessageStatus,
)
from backend.app.domain.entities.chat_session import ChatSession
from backend.app.domain.entities.job import Job, JobStatus
from backend.app.infrastructure.persistence.in_memory_chat_repository import (
    InMemoryChatRepository,
)
from backend.app.infrastructure.persistence.sqlite_chat_repository import (
    SqliteChatRepository,
)


def _sqlite(tmp_path):
    return SqliteChatRepository(
        database_path=str(tmp_path / "chat.db"), projects_root=str(tmp_path)
    )


def _memory(tmp_path):
    return InMemoryChatRepository(projects_root=str(tmp_path))


REPOSITORIES = [_sqlite, _memory]


def _session(repo, sid, workspace, *, active_run=None):
    session = ChatSession(
        id=sid, title=sid, workspace_path=str(workspace), workspace_name="Lab"
    )
    session.active_agent_run_id = active_run
    repo.save_session(session)
    return session


def _message(repo, sid, mid, status, *, run_id="run-old", job_id=None):
    message = ChatMessage(
        id=mid,
        session_id=sid,
        role=ChatMessageRole.USER,
        author_type=ChatMessageAuthorType.REVIEWER_CODEX,
        content="",
        status=status,
        agent_id=AgentId.REVIEWER,
        trigger_source=AgentTriggerSource.GENERATOR,
        run_id=run_id,
        dedupe_key=f"{sid}:{mid}",
    )
    message.job_id = job_id
    if status == ChatMessageStatus.RESERVED and job_id is None:
        repo.reserve_message(message)
    else:
        repo.save_message(message)
    return message


@pytest.mark.parametrize("factory", REPOSITORIES)
def test_only_sessions_with_unbound_follow_ups_are_listed(tmp_path, factory):
    repo = factory(tmp_path)
    for i in range(30):
        _session(repo, f"idle-{i}", tmp_path)
        _message(repo, f"idle-{i}", f"m{i}", ChatMessageStatus.COMPLETED)
    _session(repo, "reserved", tmp_path)
    _message(repo, "reserved", "r", ChatMessageStatus.RESERVED)
    _session(repo, "pending", tmp_path)
    _message(repo, "pending", "p", ChatMessageStatus.SUBMISSION_PENDING)
    _session(repo, "bound", tmp_path)
    _message(repo, "bound", "b", ChatMessageStatus.RESERVED, job_id="job-1")

    assert sorted(repo.list_session_ids_with_unbound_follow_ups()) == [
        "pending",
        "reserved",
    ]


@pytest.mark.parametrize("factory", REPOSITORIES)
def test_workspace_activity_matches_previous_full_scan(tmp_path, factory):
    repo = factory(tmp_path)
    busy, idle, other = tmp_path / "busy", tmp_path / "idle", tmp_path / "other"
    _session(repo, "run", busy, active_run="run-1")
    _session(repo, "job-owner", idle)
    repo.save_job(Job(id="done", session_id="job-owner", message="x",
                      status=JobStatus.COMPLETED))
    _session(repo, "elsewhere", other)
    repo.save_job(Job(id="open", session_id="elsewhere", message="x",
                      status=JobStatus.RUNNING))

    assert repo.workspace_has_activity(str(busy)) is True
    assert repo.workspace_has_activity(str(busy), exclude_session_id="run") is False
    assert repo.workspace_has_activity(str(idle)) is False
    assert repo.workspace_has_activity(str(other)) is True
    assert repo.workspace_has_activity(str(tmp_path / "missing")) is False

    repo.save_job(Job(id="pending", session_id="job-owner", message="x",
                      status=JobStatus.PENDING))
    assert repo.workspace_has_activity(str(idle)) is True
    assert (
        repo.workspace_has_activity(str(idle), exclude_session_id="job-owner")
        is False
    )


class _CountingSqlite(SqliteChatRepository):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.loaded: list[str] = []
        self.full_scans = 0

    def get_session(self, session_id):
        self.loaded.append(session_id)
        return super().get_session(session_id)

    def list_sessions(self):
        self.full_scans += 1
        return super().list_sessions()


def _reconciler(repo):
    service = MessageService.__new__(MessageService)
    service._repository = repo
    service._follow_up_recovery_guard = threading.RLock()
    return service


def test_reconciler_skips_idle_sessions_and_still_cancels_orphans(tmp_path):
    repo = _CountingSqlite(
        database_path=str(tmp_path / "chat.db"), projects_root=str(tmp_path)
    )
    for i in range(50):
        _session(repo, f"idle-{i}", tmp_path)
        _message(repo, f"idle-{i}", f"m{i}", ChatMessageStatus.COMPLETED)
    _session(repo, "orphan", tmp_path, active_run="run-active")
    _message(repo, "orphan", "stale", ChatMessageStatus.RESERVED, run_id="run-stale")
    repo.loaded.clear()

    _reconciler(repo)._reconcile_all_sessions()

    assert repo.loaded == ["orphan"]
    assert repo.full_scans == 0
    stale = next(m for m in repo.list_messages("orphan") if m.id == "stale")
    assert stale.status == ChatMessageStatus.CANCELLED
    assert stale.reason_code == ChatMessageReasonCode.ORPHANED_FOLLOW_UP_CANCELLED

    repo.loaded.clear()
    _reconciler(repo)._reconcile_all_sessions()
    assert repo.loaded == []


def test_coordinator_activity_check_uses_bounded_query(tmp_path):
    repo = _CountingSqlite(
        database_path=str(tmp_path / "chat.db"), projects_root=str(tmp_path)
    )
    for i in range(20):
        _session(repo, f"s{i}", tmp_path / "ws")
    _session(repo, "busy", tmp_path / "busy", active_run="run-1")

    coordinator = WorkCoordinator.__new__(WorkCoordinator)
    coordinator.messages = _reconciler(repo)

    assert coordinator._active(str(tmp_path / "ws")) is False
    assert coordinator._active(str(tmp_path / "busy")) is True
    assert coordinator._active(str(tmp_path / "busy"), own_session="busy") is False
    assert repo.full_scans == 0
