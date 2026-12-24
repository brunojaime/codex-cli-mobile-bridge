from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field

from backend.app.domain.entities.codex_options import CodexRunOptions
from backend.app.domain.entities.job import JobStatus


@dataclass(slots=True)
class ExecutionSnapshot:
    job_id: str
    status: JobStatus
    response: str | None = None
    error: str | None = None
    provider_session_id: str | None = None
    phase: str | None = None
    latest_activity: str | None = None
    activities: list[dict[str, str]] = field(default_factory=list)


class ExecutionProvider(ABC):
    def resolve_model(self, requested: str | None = None) -> str | None:
        """Resolve a legacy frontend hint using backend policy before handoff."""
        return requested

    @abstractmethod
    def execute(
        self,
        message: str,
        *,
        image_paths: list[str] | None = None,
        cleanup_paths: list[str] | None = None,
        provider_session_id: str | None = None,
        model: str | None = None,
        codex_options: CodexRunOptions | None = None,
        serial_key: str | None = None,
        submission_token: str | None = None,
        workdir: str | None = None,
    ) -> str:
        raise NotImplementedError

    @abstractmethod
    def get_status(self, job_id: str) -> JobStatus:
        raise NotImplementedError

    @abstractmethod
    def get_result(self, job_id: str) -> str | None:
        raise NotImplementedError

    @abstractmethod
    def get_error(self, job_id: str) -> str | None:
        raise NotImplementedError

    def has_job(self, job_id: str) -> bool:
        return False

    def get_snapshot(self, job_id: str) -> ExecutionSnapshot:
        return ExecutionSnapshot(
            job_id=job_id,
            status=self.get_status(job_id),
            response=self.get_result(job_id),
            error=self.get_error(job_id),
            provider_session_id=self.get_provider_session_id(job_id),
            phase=self.get_phase(job_id),
            latest_activity=self.get_latest_activity(job_id),
        )

    def watch_job(
        self,
        job_id: str,
        on_change: Callable[[ExecutionSnapshot], None],
    ) -> Callable[[], None] | None:
        return None

    def supports_job_cancellation(self) -> bool:
        return False

    def supports_job_steering(self) -> bool:
        return False

    def steer_job(
        self, job_id: str, message: str, *, display_text: str | None = None
    ) -> bool:
        """Inject a user instruction into a running job; False when unsupported."""
        return False

    def cancel_job(self, job_id: str) -> bool:
        return False

    def supports_interactions(self) -> bool:
        return False

    def respond_interaction(self, job_id: str, request_id: str, decision: dict) -> bool:
        """Answer a pending permission/question/plan request; False when unknown."""
        return False

    # -- agentes que sobreviven a un reinicio del Bridge (docs/ejecutor.md) ----------
    def supports_durable_jobs(self) -> bool:
        """Si ``execute(durable=True)`` y ``steer_job(message_id=...)`` están disponibles."""
        return False

    def recover(self, stored: dict[str, ExecutionSnapshot]) -> set[str]:
        """Retoma los trabajos guardados; ``stored`` trae los activos y su último estado. Devuelve los retomados."""
        return set()

    def job_saved(self, job_id: str) -> None:
        """El trabajo ya está en la base: recién ahora puede arrancar."""

    def release_job(self, job_id: str) -> None:
        """El resultado ya está en la base: no hace falta guardar nada más."""

    def survives_restart(self, job_id: str) -> bool:
        return False

    def replayed_steers(self, job_id: str) -> list[dict]:
        """Los mensajes agregados en marcha que un Bridge anterior entregó en este trabajo."""
        return []

    def auxiliary_job_count(self) -> int:
        """Trabajos internos (títulos, resúmenes, borradores) que un reinicio cortaría."""
        return 0

    def executor_note(self) -> str:
        return ""

    def supports_submission_lookup(self) -> bool:
        return False

    def get_job_id_by_submission_token(self, submission_token: str) -> str | None:
        return None

    @abstractmethod
    def get_provider_session_id(self, job_id: str) -> str | None:
        raise NotImplementedError

    @abstractmethod
    def get_phase(self, job_id: str) -> str | None:
        raise NotImplementedError

    @abstractmethod
    def get_latest_activity(self, job_id: str) -> str | None:
        raise NotImplementedError
