from __future__ import annotations

import logging
from pathlib import Path

from dataclasses import dataclass
import sqlite3

from backend.app.application.services.app_update_service import (
    AppUpdateRegistry,
    AppUpdateService,
    HttpGitHubReleaseClient,
)
from backend.app.application.services.asset_depot_service import AssetDepotService
from backend.app.application.services.cloudflare_preview_service import (
    CloudflarePreviewDoctorService,
)
from backend.app.application.services.domain_factory_service import (
    DomainFactoryService,
)
from backend.app.application.services.dev_pipeline_service import DevPipelineService
from backend.app.application.services.pipeline_quality_service import PipelineQualityService
from backend.app.application.services.jev_advisor import JevAdvisor
from backend.app.application.services.message_service import MessageService
from backend.app.application.services.message_outbox_service import MessageOutboxService
from backend.app.application.services.project_factory_service import (
    ProjectFactoryService,
)
from backend.app.application.services.project_factory_init_service import (
    ProjectFactoryInitService,
)
from backend.app.application.services.project_scaffold_service import (
    ProjectScaffoldService,
)
from backend.app.application.services.project_document_discovery_service import (
    ProjectDocumentDiscoveryService,
)
from backend.app.application.services.project_secret_service import ProjectSecretService
from backend.app.application.services.web_preview_deploy_service import (
    WebPreviewDeployService,
)
from backend.app.application.services.web_preview_invite_service import (
    WebPreviewInviteService,
)
from backend.app.application.services.sdd_codex_job_service import SddCodexJobService
from backend.app.application.services.sdd_project_service import SddProjectService
from backend.app.application.services.sdd_workbench_view_service import (
    SddWorkbenchViewService,
)
from backend.app.application.services.sdd_workbench_kanban_service import (
    SddWorkbenchKanbanService,
)
from backend.app.application.services.feedback_queue_service import FeedbackQueueService
from backend.app.domain.repositories.chat_repository import (
    ChatRepository,
    PersistenceDiagnosticIssue,
)
from backend.app.infrastructure.config.settings import Settings
from backend.app.domain.entities.job import JobStatus
from backend.app.infrastructure.execution.base import ExecutionProvider, ExecutionSnapshot
from backend.app.infrastructure.execution.lambda_provider import LambdaExecutionProvider
from backend.app.infrastructure.execution.detached import Spool
from backend.app.infrastructure.execution.local_provider import LocalExecutionProvider
from backend.app.domain.ai_runtime import AiRuntimePolicy
from backend.app.infrastructure.execution.agent_cli import AgentCli
from backend.app.infrastructure.persistence.in_memory_chat_repository import (
    InMemoryChatRepository,
)
from backend.app.infrastructure.persistence.sqlite_chat_repository import (
    SqliteChatRepository,
)
from backend.app.infrastructure.persistence.unavailable_chat_repository import (
    UnavailableChatRepository,
)
from backend.app.infrastructure.realtime.job_stream_hub import JobStreamHub
from backend.app.infrastructure.speech.base import SpeechSynthesizer
from backend.app.infrastructure.speech.disabled_synthesizer import (
    DisabledSpeechSynthesizer,
)
from backend.app.infrastructure.speech.edge_synthesizer import (
    EdgeSpeechSynthesizer,
)
from backend.app.infrastructure.speech.kokoro_synthesizer import (
    KokoroSpeechSynthesizer,
)
from backend.app.infrastructure.speech.openai_synthesizer import (
    OpenAISpeechSynthesizer,
)
from backend.app.infrastructure.transcription.base import AudioTranscriber
from backend.app.infrastructure.transcription.command_transcriber import (
    CommandAudioTranscriber,
)
from backend.app.infrastructure.transcription.disabled_transcriber import (
    DisabledAudioTranscriber,
)
from backend.app.infrastructure.transcription.faster_whisper_transcriber import (
    FasterWhisperAudioTranscriber,
)
from backend.app.infrastructure.transcription.openai_transcriber import (
    OpenAIAudioTranscriber,
)


@dataclass(slots=True)
class AppContainer:
    settings: Settings
    message_service: MessageService
    feedback_queue_service: FeedbackQueueService
    asset_depot_service: AssetDepotService
    app_update_service: AppUpdateService
    sdd_project_service: SddProjectService
    sdd_workbench_view_service: SddWorkbenchViewService
    sdd_workbench_kanban_service: SddWorkbenchKanbanService
    sdd_codex_job_service: SddCodexJobService
    project_document_discovery_service: ProjectDocumentDiscoveryService
    project_secret_service: ProjectSecretService
    project_factory_service: ProjectFactoryService
    project_factory_init_service: ProjectFactoryInitService
    project_scaffold_service: ProjectScaffoldService
    cloudflare_preview_doctor_service: CloudflarePreviewDoctorService
    web_preview_deploy_service: WebPreviewDeployService
    web_preview_invite_service: WebPreviewInviteService
    domain_factory_service: DomainFactoryService
    dev_pipeline_service: DevPipelineService
    job_stream_hub: JobStreamHub
    audio_transcriber: AudioTranscriber
    speech_synthesizer: SpeechSynthesizer
    persistence_startup_issue: PersistenceDiagnosticIssue | None = None
    pipeline_quality_service: PipelineQualityService | None = None
    message_outbox_service: MessageOutboxService | None = None
    work_coordinator_service: object | None = None


def build_container(settings: Settings | None = None) -> AppContainer:
    resolved_settings = settings or Settings()
    quality_service = (
        PipelineQualityService(
            database_path=resolved_settings.pipeline_quality_database,
            allowed_roots=(
                [resolved_settings.bridge_stage_worktree_path]
                if resolved_settings.bridge_stage_worktree_path
                else [
                    resolved_settings.projects_root,
                    resolved_settings.dev_pipeline_runtime_root,
                    str(Path(resolved_settings.codex_workdir).resolve().parent),
                ]
            )
            + [
                p.strip()
                for p in resolved_settings.pipeline_quality_project_roots.split(",")
                if p.strip()
            ],
            advisor=JevAdvisor(
                api_key=resolved_settings.open_router_api_key.get_secret_value()
                if resolved_settings.open_router_api_key
                else None,
                enabled=resolved_settings.pipeline_quality_jev_enabled,
                model=resolved_settings.pipeline_quality_jev_model,
                timeout=resolved_settings.pipeline_quality_jev_timeout_seconds,
            ),
        )
        if resolved_settings.pipeline_quality_enabled
        else None
    )
    persistence_startup_issue: PersistenceDiagnosticIssue | None = None
    try:
        repository = _build_repository(resolved_settings)
    except Exception as exc:
        persistence_startup_issue = _persistence_startup_issue_from_exception(exc)
        repository = UnavailableChatRepository(persistence_startup_issue)
    provider = _build_execution_provider(resolved_settings)
    if persistence_startup_issue is None:
        _recover_agents(provider, repository)
    audio_transcriber = _build_audio_transcriber(resolved_settings)
    speech_synthesizer = _build_speech_synthesizer(resolved_settings)
    message_service = MessageService(
        repository=repository,
        execution_provider=provider,
        default_workspace_path=resolved_settings.codex_workdir,
        audio_transcriber=audio_transcriber,
        bridge_environment=resolved_settings.bridge_environment,
        bridge_api_port=resolved_settings.api_port,
        document_text_char_limit=resolved_settings.document_text_char_limit,
        title_generation_model=resolved_settings.codex_title_generation_model,
        default_agent_model=resolved_settings.agent_default_model,
        quality_service=quality_service if resolved_settings.bridge_environment == "dev" else None,
        follow_up_reconcile_interval_seconds=(
            float(resolved_settings.poll_interval_seconds)
            if resolved_settings.poll_interval_seconds > 0
            else None
        ),
    )
    job_stream_hub = JobStreamHub(
        poll_interval_seconds=resolved_settings.poll_interval_seconds,
    )
    feedback_queue_service = FeedbackQueueService(
        queue_path=resolved_settings.feedback_queue_path,
        image_dir=resolved_settings.feedback_image_dir,
        audio_dir=resolved_settings.feedback_audio_dir,
    )
    asset_depot_service = AssetDepotService(
        storage_root=resolved_settings.asset_depot_dir,
        max_upload_bytes=resolved_settings.asset_depot_max_upload_bytes,
    )
    app_update_service = AppUpdateService(
        registry=AppUpdateRegistry.from_json_file(
            resolved_settings.app_update_registry_path,
        ),
        release_client=HttpGitHubReleaseClient(
            token=resolved_settings.app_update_github_token,
            timeout_seconds=resolved_settings.app_update_github_timeout_seconds,
        ),
        registry_path=resolved_settings.app_update_registry_path,
    )
    sdd_project_service = SddProjectService(
        projects_root=resolved_settings.projects_root,
        workspace_aliases=resolved_settings.feedback_source_workspace_alias_map,
        file_max_bytes=resolved_settings.sdd_file_max_bytes,
    )
    sdd_codex_job_service = SddCodexJobService(
        projects_root=resolved_settings.projects_root,
        workspace_aliases=resolved_settings.feedback_source_workspace_alias_map,
        codex_command=resolved_settings.codex_command,
        agent_cli=_agent_cli(resolved_settings),
        timeout_seconds=resolved_settings.execution_timeout_seconds,
    )
    cloudflare_preview_doctor_service = CloudflarePreviewDoctorService(
        settings=resolved_settings,
    )
    project_factory_service = ProjectFactoryService(
        projects_root=resolved_settings.projects_root,
        reference_asset_storage_root=(
            resolved_settings.project_factory_reference_asset_dir
        ),
        asset_depot_service=asset_depot_service,
        max_reference_asset_bytes=resolved_settings.image_max_upload_bytes,
        state_root=resolved_settings.project_factory_state_dir,
        codex_command=resolved_settings.codex_command,
        agent_cli=_agent_cli(resolved_settings),
        timeout_seconds=resolved_settings.project_factory_step_timeout_seconds,
        generator_runs_override=(
            resolved_settings.project_factory_generator_runs_override
        ),
        reviewer_runs_override=(
            resolved_settings.project_factory_reviewer_runs_override
        ),
        run_generated_validation=(
            resolved_settings.project_factory_run_generated_validation
        ),
        publication_validation_mode=(
            resolved_settings.project_factory_publication_validation_mode
        ),
        remote_publication_preflight=cloudflare_preview_doctor_service.doctor,
        async_jobs=resolved_settings.project_factory_async_jobs,
        quality_service=quality_service.scoped([resolved_settings.projects_root])
        if quality_service
        else None,
    )
    project_factory_init_service = ProjectFactoryInitService(
        state_root=resolved_settings.project_factory_state_dir,
        github_owner=resolved_settings.project_factory_github_owner,
        github_visibility=resolved_settings.project_factory_github_visibility,
        github_default_branch=resolved_settings.project_factory_github_default_branch,
        command_timeout_seconds=resolved_settings.project_factory_step_timeout_seconds,
        settings=resolved_settings,
        chat_repository=repository,
        asset_depot_service=asset_depot_service,
    )
    project_scaffold_service = ProjectScaffoldService(
        projects_root=resolved_settings.projects_root,
        state_root=resolved_settings.project_factory_state_dir,
        execute_commands=resolved_settings.project_scaffold_execute_commands,
        allow_remote_writes=(
            resolved_settings.project_scaffold_remote_writes_enabled
        ),
        github_owner=resolved_settings.project_factory_github_owner,
    )
    project_document_discovery_service = ProjectDocumentDiscoveryService(
        projects_root=resolved_settings.projects_root,
        workspace_aliases=resolved_settings.feedback_source_workspace_alias_map,
        project_factory_service=project_factory_service,
        project_factory_init_service=project_factory_init_service,
    )
    project_secret_service = ProjectSecretService(
        projects_root=resolved_settings.projects_root,
        workspace_aliases=resolved_settings.feedback_source_workspace_alias_map,
    )
    sdd_workbench_view_service = SddWorkbenchViewService(
        project_document_service=project_document_discovery_service,
    )
    sdd_workbench_kanban_service = SddWorkbenchKanbanService(
        projects_root=resolved_settings.projects_root,
        project_factory_service=project_factory_service,
    )
    web_preview_deploy_service = WebPreviewDeployService(
        settings=resolved_settings,
    )
    web_preview_invite_service = WebPreviewInviteService(
        settings=resolved_settings,
        preview_service=web_preview_deploy_service,
    )
    domain_factory_service = DomainFactoryService(
        projects_root=resolved_settings.projects_root,
        chat_repository=repository,
        app_update_registry_path=resolved_settings.app_update_registry_path,
    )
    dev_pipeline_service = DevPipelineService(
        state_path=resolved_settings.dev_pipeline_state_path,
        runtime_root=resolved_settings.dev_pipeline_runtime_root,
        repository_root=resolved_settings.codex_workdir,
        environment=resolved_settings.bridge_environment,
        backend_url=resolved_settings.api_base_url,
        app_channel=resolved_settings.bridge_app_channel,
        app_label=resolved_settings.bridge_app_label,
        updater_channel=resolved_settings.bridge_updater_channel,
        color=resolved_settings.bridge_environment_color,
        stage_id=resolved_settings.bridge_stage_id,
        spec_id=resolved_settings.bridge_spec_id,
        branch=resolved_settings.bridge_stage_branch,
        worktree_path=resolved_settings.bridge_stage_worktree_path,
        dev_main_branch=resolved_settings.bridge_dev_main_branch,
        enabled=resolved_settings.dev_pipeline_enabled,
        prod_handoff_enabled=resolved_settings.dev_pipeline_prod_handoff_enabled,
        promotion_enabled=resolved_settings.dev_pipeline_promotion_enabled,
        app_update_registry_path=resolved_settings.app_update_registry_path,
        app_update_public_base_url=resolved_settings.app_update_public_base_url,
        app_update_github_token_present=bool(resolved_settings.app_update_github_token),
        project_factory_github_owner=resolved_settings.project_factory_github_owner,
        project_factory_github_visibility=(
            resolved_settings.project_factory_github_visibility
        ),
        project_factory_github_default_branch=(
            resolved_settings.project_factory_github_default_branch
        ),
        installable_apps_registration_token=(
            resolved_settings.installable_apps_registration_token
        ),
        prod_update_executor_enabled=(
            resolved_settings.dev_pipeline_prod_update_executor_enabled
        ),
        execution_provider=provider,
        quality_service=quality_service,
    )
    message_service.set_domain_factory_service(domain_factory_service)
    return AppContainer(
        settings=resolved_settings,
        message_service=message_service,
        feedback_queue_service=feedback_queue_service,
        asset_depot_service=asset_depot_service,
        app_update_service=app_update_service,
        sdd_project_service=sdd_project_service,
        sdd_workbench_view_service=sdd_workbench_view_service,
        sdd_workbench_kanban_service=sdd_workbench_kanban_service,
        sdd_codex_job_service=sdd_codex_job_service,
        project_document_discovery_service=project_document_discovery_service,
        project_secret_service=project_secret_service,
        project_factory_service=project_factory_service,
        project_factory_init_service=project_factory_init_service,
        project_scaffold_service=project_scaffold_service,
        cloudflare_preview_doctor_service=cloudflare_preview_doctor_service,
        web_preview_deploy_service=web_preview_deploy_service,
        web_preview_invite_service=web_preview_invite_service,
        domain_factory_service=domain_factory_service,
        dev_pipeline_service=dev_pipeline_service,
        job_stream_hub=job_stream_hub,
        audio_transcriber=audio_transcriber,
        speech_synthesizer=speech_synthesizer,
        persistence_startup_issue=persistence_startup_issue,
        pipeline_quality_service=quality_service,
    )


def _build_repository(settings: Settings) -> ChatRepository:
    if settings.chat_store_backend == "memory":
        return InMemoryChatRepository(projects_root=settings.projects_root)

    return SqliteChatRepository(
        database_path=settings.chat_store_path,
        projects_root=settings.projects_root,
    )


def _persistence_startup_issue_from_exception(
    exc: Exception,
) -> PersistenceDiagnosticIssue:
    if isinstance(exc, sqlite3.DatabaseError):
        return PersistenceDiagnosticIssue(
            table="database",
            row_id=None,
            field=None,
            code="sqlite_database_error",
            detail=str(exc),
        )
    return PersistenceDiagnosticIssue(
        table="database",
        row_id=None,
        field=None,
        code="persistence_startup_failure",
        detail=str(exc),
    )


def _ai_policy(settings: Settings) -> AiRuntimePolicy:
    return AiRuntimePolicy(
        provider=settings.ai_provider,
        model=settings.ai_model or settings.agent_default_model,
        effort=settings.ai_effort if settings.ai_provider != "auto" else settings.claude_effort,
    )


def _agent_cli(settings: Settings) -> AgentCli:
    return AgentCli(_ai_policy(settings), settings.codex_command, settings.claude_command, settings.claude_permission_mode)


def agents_folder(settings: Settings) -> Path:
    return Path(settings.agent_executor_dir or Path(settings.chat_store_path).parent / "agentes").expanduser().resolve()


def _build_spool(settings: Settings) -> Spool | None:
    """Las carpetas de los agentes que corren aparte; también con la opción apagada si quedó alguno."""
    if settings.effective_backend_mode == "lambda" or settings.chat_store_backend != "sqlite":
        return None
    root = agents_folder(settings)
    if not settings.agent_executor and not root.exists():
        return None
    return Spool(root, launching=settings.agent_executor, orphan_seconds=settings.agent_executor_orphan_minutes * 60)


def _recover_agents(provider: ExecutionProvider, repository: ChatRepository) -> None:
    """Antes que nadie pregunte por un trabajo: el que no se retoma figura como perdido."""
    active = {JobStatus.PENDING, JobStatus.RUNNING}
    try:
        stored = {
            job.id: ExecutionSnapshot(
                job_id=job.id, status=job.status, response=job.response, error=job.error,
                provider_session_id=job.provider_session_id, phase=job.phase,
                latest_activity=job.latest_activity, activities=list(job.activities or []),
            )
            for job in repository.list_jobs(statuses=active)
        }
    except Exception:
        logging.getLogger("ejecutor").exception("no pude leer los trabajos guardados: no se retoma ninguno")
        return
    provider.recover(stored)


def _build_execution_provider(settings: Settings) -> ExecutionProvider:
    policy = _ai_policy(settings)
    if settings.effective_backend_mode == "lambda":
        if policy.engine == "claude":
            raise ValueError("Claude routing requires the local backend; Lambda has no verified Claude adapter.")
        return LambdaExecutionProvider(
            endpoint=settings.lambda_endpoint,
            timeout_seconds=settings.execution_timeout_seconds,
        )

    return LocalExecutionProvider(
        command=settings.codex_command,
        claude_command=settings.claude_command,
        claude_effort=policy.effort,
        claude_background_seconds=settings.claude_background_listen_hours * 3600,
        claude_permission_mode=settings.claude_permission_mode,
        claude_chrome=settings.claude_chrome,
        ai_policy=policy,
        use_exec_mode=settings.codex_use_exec,
        streaming_mode=settings.codex_streaming_mode,
        exec_args=settings.codex_exec_args,
        resume_args=settings.codex_resume_args,
        default_reasoning_effort=(policy.effort if settings.ai_provider != "auto" else settings.codex_reasoning_effort),
        workdir=settings.codex_workdir,
        timeout_seconds=settings.execution_timeout_seconds,
        spool=_build_spool(settings),
    )


def _build_audio_transcriber(settings: Settings) -> AudioTranscriber:
    if settings.audio_transcription_backend == "auto":
        if settings.audio_transcription_command:
            return CommandAudioTranscriber(
                command=settings.audio_transcription_command,
                timeout_seconds=settings.audio_transcription_timeout_seconds,
            )

        if settings.openai_api_key:
            return OpenAIAudioTranscriber(
                api_key=settings.openai_api_key,
                model=settings.audio_transcription_model,
                base_url=settings.openai_base_url,
                timeout_seconds=settings.audio_transcription_timeout_seconds,
                default_language=settings.audio_transcription_language,
            )

        return FasterWhisperAudioTranscriber(
            model=settings.audio_transcription_local_model,
            device=settings.audio_transcription_local_device,
            compute_type=settings.audio_transcription_local_compute_type,
        )

    if settings.audio_transcription_backend == "command":
        return CommandAudioTranscriber(
            command=settings.audio_transcription_command,
            timeout_seconds=settings.audio_transcription_timeout_seconds,
        )

    if settings.audio_transcription_backend == "openai":
        return OpenAIAudioTranscriber(
            api_key=settings.openai_api_key,
            model=settings.audio_transcription_model,
            base_url=settings.openai_base_url,
            timeout_seconds=settings.audio_transcription_timeout_seconds,
            default_language=settings.audio_transcription_language,
        )

    if settings.audio_transcription_backend == "mlx_whisper":
        from backend.app.infrastructure.transcription.mlx_whisper_transcriber import (
            MlxWhisperAudioTranscriber,
        )

        return MlxWhisperAudioTranscriber(
            mlx_model=settings.audio_transcription_mlx_model,
            model=settings.audio_transcription_local_model,
            device=settings.audio_transcription_local_device,
            compute_type=settings.audio_transcription_local_compute_type,
        )

    if settings.audio_transcription_backend == "faster_whisper":
        return FasterWhisperAudioTranscriber(
            model=settings.audio_transcription_local_model,
            device=settings.audio_transcription_local_device,
            compute_type=settings.audio_transcription_local_compute_type,
        )

    return DisabledAudioTranscriber()


def _build_speech_synthesizer(settings: Settings) -> SpeechSynthesizer:
    if settings.speech_synthesis_backend == "openai":
        return OpenAISpeechSynthesizer(
            api_key=settings.openai_api_key,
            model=settings.speech_synthesis_model,
            voice=settings.speech_synthesis_voice,
            response_format=settings.speech_synthesis_response_format,
            instructions=settings.speech_synthesis_instructions,
            base_url=settings.openai_base_url,
            timeout_seconds=settings.speech_synthesis_timeout_seconds,
        )

    if settings.speech_synthesis_backend == "kokoro":
        return KokoroSpeechSynthesizer(
            lang_code=settings.speech_synthesis_kokoro_lang_code,
            voice=settings.speech_synthesis_kokoro_voice,
            speed=settings.speech_synthesis_kokoro_speed,
            split_pattern=settings.speech_synthesis_kokoro_split_pattern,
            sample_rate=settings.speech_synthesis_kokoro_sample_rate,
            response_format=settings.speech_synthesis_response_format,
        )

    if settings.speech_synthesis_backend == "edge":
        return EdgeSpeechSynthesizer(
            voice=settings.speech_synthesis_edge_voice,
            rate=settings.speech_synthesis_edge_rate,
            timeout_seconds=min(settings.speech_synthesis_timeout_seconds, 60),
        )

    return DisabledSpeechSynthesizer()
