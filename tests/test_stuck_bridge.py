"""Consultar si se puede reiniciar no carga la base entera, y un Bridge trabado cuenta dónde está (24/12/2026)."""
import os
import signal
import subprocess
import sys
from pathlib import Path

from backend.app.application.services.message_service import MessageService
from backend.app.domain.entities.job import Job, JobStatus
from backend.app.infrastructure.persistence.sqlite_chat_repository import SqliteChatRepository

ROOT = Path(__file__).resolve().parents[1]


def _job(**values) -> Job:
    job = Job(id=values.pop("id"), session_id="s", message="m")
    for key, value in values.items():
        setattr(job, key, value)
    return job


def test_the_drain_reads_flags_and_only_settles_what_is_missing():
    asked, settled = [], []

    class Repository:
        def list_jobs(self, *, statuses=None):
            asked.append(statuses)
            assert statuses is not None, "leyó la base entera"
            return []

        list_summary_jobs = lambda self: [  # noqa: E731
            _job(id="listo", status=JobStatus.COMPLETED, auto_chain_processed=True),
            _job(id="falta", status=JobStatus.COMPLETED, auto_chain_processed=False),
            _job(id="corre", status=JobStatus.RUNNING, auto_chain_processed=False),
        ]

    service = MessageService.__new__(MessageService)
    service._repository = Repository()
    service._sync_terminal_job_side_effects = settled.append
    service._reconcile_jobs_for_drain()
    assert asked and settled == ["falta"]


def test_the_light_read_keeps_the_flag_the_drain_needs():
    import inspect

    assert "auto_chain_processed" in inspect.getsource(SqliteChatRepository.list_summary_jobs)


def test_a_stuck_bridge_says_where_and_keeps_running():
    code = (
        "import sys, threading, time; sys.path.insert(0, sys.argv[1]); import main; main._stacks_on_request()\n"
        "def esperando_candado():\n    a = threading.Lock(); a.acquire(); a.acquire(timeout=20)\n"
        "threading.Thread(target=esperando_candado, daemon=True).start(); print('listo', flush=True); sys.stdin.readline(); print('sigue')"
    )
    env = {k: v for k, v in os.environ.items() if k != "CHAT_STORE_PATH"}
    process = subprocess.Popen([sys.executable, "-c", code, str(ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT, env=env)
    assert process.stdout.readline().strip() == "listo"
    process.send_signal(signal.SIGUSR1)
    while "esperando_candado" not in (line := process.stderr.readline()):
        assert line, "no dijo dónde estaba"
    out, _ = process.communicate("\n", timeout=30)
    assert process.returncode == 0 and "sigue" in out


def test_the_tests_never_reach_the_real_fleet():
    from backend.app.application.services.voice_team_home import team_sources

    assert team_sources() == []
