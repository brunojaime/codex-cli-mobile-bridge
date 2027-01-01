from __future__ import annotations

import base64
from backend.app.application.services.feedback_submission import FeedbackSubmissions, SubmissionConflict
import binascii
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import sqlite3
import logging
import time as _voice_time
from functools import lru_cache
from pathlib import Path
from threading import Thread
from tempfile import NamedTemporaryFile
from typing import Any, Callable, Literal
from urllib.parse import unquote, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    Header,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from backend.app.application.services.workspace_execution_order import workspaces_by_execution
from backend.app.api.session_list_routes import build_session_list_router
from backend.app.api.project_secret_routes import build_secret_router
from backend.app.api.schemas import (
    HuntAnswerRequest,
    FaultAnswerRequest,
    RadarOutcomeRequest,
    RadarSourceRequest,
    AgentConfigurationRequest,
    AgentProfileCreateRequest,
    AgentProfileImportRequest,
    AgentProfileResponse,
    AgentProfileSelectionRequest,
    ArchiveSessionRequest,
    AudioMessageAcceptedResponse,
    AutoModeConfigRequest,
    BackendDrainRequest,
    BackendDrainStatusResponse,
    CodexConfigProfileResponse,
    CodexMcpAppInstallResponse,
    CodexMcpAppPreviewResponse,
    CodexMcpAppPromptArgumentResponse,
    CodexMcpAppPromptResponse,
    CodexMcpAppResourceResponse,
    CodexMcpAppResponse,
    CodexMcpAppToolResponse,
    CodexMcpServerResponse,
    CodexRunOptionsRequest,
    CodexSkillResponse,
    CodexStatusResponse,
    CodexToolingResponse,
    CreateSessionRequest,
    DocumentMessageAcceptedResponse,
    DevPipelineBackfillRequest,
    DevPipelineBacklogNotifyRequest,
    DevPipelineClaimRequest,
    DevPipelineHandoffDraftRequest,
    DevPipelineHandoffRequest,
    DevPipelineMaterializeRequest,
    DevPipelineMergeApplyRequest,
    DevPipelineMergeRequest,
    DevPipelineProdUpdateRequest,
    DevPipelineProdUpdateAcknowledgeRequest,
    DevPipelineProdUpdateForceRequest,
    DevPipelineProdUpdatePrepareRequest,
    DevPipelinePromotionAdvanceRequest,
    DevPipelinePromotionRequest,
    DevPipelineReleaseChannelValidationRequest,
    DevPipelineResponse,
    DevPipelineSessionBindRequest,
    DevPipelineStageLifecycleRequest,
    DevPipelineStageRegisterRequest,
    DevPipelineStageRunControlRequest,
    DevPipelineStageRunRequest,
    DevPipelineStageSessionRequest,
    AssetDepotDeleteResponse,
    AssetDepotFromJobAttachmentRequest,
    AssetDepotItemResponse,
    AssetDepotListResponse,
    AppUpdateRegistryItemResponse,
    AppUpdateRegistryResponse,
    AppUpdateResponse,
    InstallableAppRegistrationRequest,
    InstallableAppResponse,
    InstallableAppsResponse,
    FeedbackBatchStartRequest,
    FeedbackBatchStatusResponse,
    FeedbackQuickAskAcceptedResponse,
    FeedbackQuickAskRequest,
    FeedbackQuickAskResponse,
    FeedbackQueueItemRequest,
    FeedbackQueueItemResponse,
    FeedbackQueueStartRequest,
    FeedbackWorkflowPresetResponse,
    FeedbackWorkflowPresetsResponse,
    GenerateSessionTitleRequest,
    HealthResponse,
    ImageMessageAcceptedResponse,
    JobResponse,
    MessageAcceptedResponse,
    MessageRecoveryRequest,
    MessageRequest,
    PersistenceIntegrityIssueResponse,
    PersistenceIntegrityResponse,
    DomainFactoryCompletionEvidenceResponse,
    DomainFactoryImplementationResponse,
    DomainFactoryIntakeRequest,
    DomainFactoryIntakeResponse,
    DomainFactoryReleaseEvidencePersistRequest,
    DomainFactoryReleaseEvidencePersistResponse,
    DomainFactoryReleaseEvidenceValidationRequest,
    DomainFactoryReleaseEvidenceValidationResponse,
    DomainFactoryStartRequest,
    DomainFactoryStartResponse,
    ProjectFactoryDraftRequest,
    ProjectFactoryDraftAssetLinkRequest,
    ProjectFactoryDraftAssetResponse,
    ProjectFactoryDraftAssetsResponse,
    ProjectFactoryDraftResponse,
    ProjectFactoryDraftsResponse,
    ProjectFactoryDoctorResponse,
    ProjectFactoryDryRunResponse,
    ProjectFactoryGuidedIntakeAnswerRequest,
    ProjectFactoryGuidedIntakeResponse,
    ProjectFactoryInitJobResponse,
    ProjectFactoryInitStartRequest,
    ProjectFactoryJobResponse,
    ProjectFactoryJobsResponse,
    ProjectFactoryOptionsResponse,
    ProjectScaffoldConfirmRequest,
    ProjectScaffoldDraftRequest,
    ProjectScaffoldDraftResponse,
    ProjectScaffoldDraftsResponse,
    ProjectScaffoldJobResponse,
    ProjectScaffoldJobsResponse,
    ProjectScaffoldStartProductRequest,
    ProjectDocumentCharterReleaseRequest,
    ProjectDocumentCharterReleaseResponse,
    ProjectDocumentCharterRenderRequest,
    ProjectDocumentCharterRenderResponse,
    ProjectDocumentCharterPdfRequest,
    ProjectDocumentCharterPdfResponse,
    ProjectDocumentCharterReleasesResponse,
    ProjectDocumentCharterResponse,
    ProjectDocumentCharterValidationRequest,
    ProjectDocumentCharterValidationResponse,
    ProjectDocumentsResponse,
    ProjectFactoryReferenceAssetDeleteResponse,
    ProjectFactoryReferenceAssetResponse,
    ProjectFactoryReferenceAssetsResponse,
    RenameSessionRequest,
    ServerCapabilitiesResponse,
    SessionDetailResponse,
    SessionSummaryResponse,
    SpeechRequest,
    VoiceRoleResponse,
    VoiceTextTurnRequest,
    VoiceDropReport,
    NoveltyAnswerRequest,
    NoveltyTopicRequest,
    BudgetRequest,
    BudgetWorkRequest,
    CommitmentRequest,
    MemoryPersonRequest,
    MemoryPreferenceRequest,
    OpportunityDecisionRequest,
    VoiceDelegationMessageRequest,
    VoiceExecutionCancelRequest,
    VoiceDelegationReplyResponse,
    VoiceDelegationRequest,
    VoiceExecutionRequest,
    VoiceHandoffRequest,
    VoiceResultOpenRequest,
    VoiceSettingsRequest,
    VoiceHistoryResponse,
    VoiceHeardRequest,
    VoiceJobResponse,
    VoiceTurnResponse,
    SddActivityResponse,
    SddBridgeCaptureIntakeRequest,
    SddBridgeCaptureIntakeResponse,
    SddCodexJobApplyResponse,
    SddCodexJobReviewResponse,
    SddCodexJobResponse,
    SddCodexJobRetryResponse,
    SddDiagramResponse,
    SddDoctorResponse,
    SddFileResponse,
    SddRenderedDiagramExportRequest,
    SddRenderedDiagramExportResponse,
    SddMediaCleanupRequest,
    SddMediaDeleteRequest,
    SddMediaLifecycleResponse,
    SddMediaUploadResponse,
    SddPlanNodeResponse,
    SddProjectDiagramsResponse,
    SddProjectLazySummaryResponse,
    SddProjectResponse,
    SddProjectSpecResponse,
    SddProjectsResponse,
    SddProjectSummaryResponse,
    SddSpecApplyResponse,
    SddSpecCreationDryRunResponse,
    SddSpecDryRunRequest,
    SddSpecEditApplyResponse,
    SddSpecEditDryRunResponse,
    SddSpecResponse,
    SddSpecTreeResponse,
    SddTaskNodeResponse,
    SddWorkbenchKanbanHistoryItemResponse,
    SddWorkbenchKanbanHistoryResponse,
    SddWorkbenchKanbanResponse,
    SddWorkbenchKanbanScopesResponse,
    SddWorkbenchViewResponse,
    TurnSummaryConfigRequest,
    WebPreviewDeployRequest,
    WebPreviewInviteCreateRequest,
    WebPreviewInviteListResponse,
    WebPreviewInviteResendRequest,
    WebPreviewInviteResponse,
    WebPreviewLifecycleRequest,
    WebPreviewListResponse,
    WebPreviewPlanRequest,
    WebPreviewResponse,
    WorkspaceResponse,
)
from backend.app.application.services.asset_depot_service import AssetDepotError
from backend.app.application.services.session_file_service import (
    SessionFileError,
    resolve_session_file,
    session_file_metadata,
)
from backend.app.application.services.project_factory_manifest_service import (
    ProjectFactoryManifestInput,
)
from backend.app.domain.workspace_visibility import selectable_workspaces
from backend.app.domain.entities.project_scaffold import (
    AwsReadinessMode,
    CloudflareMode,
    CreationMode,
    ScaffoldLifecycleState,
)
from backend.app.application.services.project_factory_service import (
    ProjectFactoryGenerationConflictError,
)
from backend.app.application.services.project_scaffold_service import (
    ScaffoldDraftInput,
    ScaffoldError,
)
from backend.app.application.services.project_factory_reference_asset_service import (
    ProjectFactoryReferenceAssetError,
)
from backend.app.application.services.project_document_discovery_service import (
    ProjectDocumentNotFoundError,
    ProjectDocumentWorkspaceError,
)

from backend.app.application.services.web_preview_deploy_service import (
    WebPreviewDeployInput,
    WebPreviewError,
    WebPreviewLifecycleInput,
    WebPreviewPlanInput,
)
from backend.app.application.services.web_preview_invite_service import (
    WebPreviewInviteCreateInput,
    WebPreviewInviteError,
)
from backend.app.application.services.app_update_service import (
    AppDisabledError,
    AppUpdateConfig,
    AppUpdateAssetNotFoundError,
    AppUpdateResult,
    GitHubReleaseError,
    UnknownAppError,
)
from backend.app.application.services.dev_pipeline_service import DevPipelineError
from backend.app.application.services.message_service import (
    AttachmentInput,
    DocumentProcessingError,
    MaintenanceModeError,
    MessageService,
    UnsupportedDocumentError,
)
from backend.app.application.services.sdd_project_service import (
    SddDiagram,
    SddFile,
    SddPlanNode,
    SddProject,
    SddProjectError,
    SddProjectSummary,
    SddRenderedDiagramExport,
    SddSpec,
    SddSpecNotFoundError,
    SddSpecTree,
    SddTaskNode,
    SddWorkspacePathError,
)
from backend.app.application.services.sdd_media_upload_service import (
    SddMediaUploadService,
)
from backend.app.application.services.sdd_bridge_capture_service import (
    SddBridgeCaptureService,
)
from backend.app.application.services.sdd_spec_creation_service import (
    SddSpecCreationService,
)
from backend.app.application.services.sdd_spec_edit_service import SddSpecEditService
from backend.app.application.services.sdd_spec_target_service import (
    SpecIntakeMediaItemInput,
    SpecIntakeValidationInput,
    SpecTargetInput,
)
from backend.app.domain.entities.chat_message import ChatMessage
from backend.app.domain.entities.agent_configuration import (
    AgentConfiguration,
    AgentDisplayMode,
    AgentId,
    AgentPreset,
    AgentVisibilityMode,
    TurnBudgetMode,
)
from backend.app.domain.entities.job import Job, JobStatus
from backend.app.container import AppContainer, agents_folder
from backend.app.infrastructure.codex_tooling import (
    inspect_codex_mcp_server_selection,
    inspect_codex_tooling,
    validate_requested_mcp_server_ids,
)
from backend.app.infrastructure.mcp_apps import install_repo_mcp_app
from backend.app.infrastructure.network.tailscale import detect_tailscale_info
from backend.app.infrastructure.execution.quick_model import ClaudeQuickModel
from backend.app.application.services.voice_delegation_service import (
    DelegationService,
    ROLE_NAMES as VOICE_DELEGATION_ROLES,
)
from backend.app.application.services.voice_speech_guard import (
    analyze_audio_file,
    analyze_pcm,
    configure_drop_log,
    drop_log_path,
    log_drop,
)
from backend.app.application.services.execution_space import Placement, close_copies
from backend.app.application.services.fleet_service import load_config as load_fleet_config, self_host
from backend.app.application.services.permission_desk import PermissionDesk
from backend.app.application.services.voice_delegation_service import is_quiet
from backend.app.novelties.agenda import PendingCalendar
from backend.app.novelties.desk import CONFIG as NEWS_CONFIG, NoveltyDesk, permission_push, permission_push_off, push_event, team_push
from backend.app.novelties.case_minds import Minds
from backend.app.novelties.cases import GroupCases
from backend.app.novelties.group_source import GroupSource
from backend.app.novelties.inbox import BadNews
from backend.app.novelties.model import clean
from backend.app.testers.whatsapp import ReplyDesk
from backend.app.novelties.reels import Reels
from backend.app.novelties.radar import GUIDE as RADAR_GUIDE, BadCard, Radar, catalog_titles
from backend.app.api import claude_usage_routes
from backend.app.infrastructure.execution.cloud_sessions import CloudDown, CloudSessions
from backend.app.novelties.cloud import CLOUD, JOIN, JOIN_GUIDE, Cloud, Mirror
from backend.app.novelties.factory import Factory
from backend.app.novelties.hunt import BUILD as HUNT_BUILD, CANNED, CANNED_SUPPORTS, GUIDE as HUNT_GUIDE, IDEA, SEARCH, BadHunt, Hunt
from backend.app.budget.governor import Governor, restart_waiting
from backend.app.domain.topic_owner import Owners
from backend.app.novelties.detector import read_config as read_news_config
from backend.app.novelties.fixes import FIX, GUIDE as FIX_GUIDE, BadFault, Fixes
from backend.app.application.services.role_connectors import (
    EXTERNAL_NOTE,
    BadQuery,
    ConnectorError,
    RoleConnectors,
    build_connectors,
    config_path,
    load_config,
)
from backend.app.application.services.voice_team_home import (
    TeamSourceSync,
    remote_team,
    team_declaration,
    team_sources,
)
from backend.app.application.services.voice_stream_service import (
    SAMPLE_RATE as VOICE_STREAM_SAMPLE_RATE,
    VoiceStreamService,
)
from backend.app.application.services.voice_chat_history import session_title
from backend.app.api.owner_device import CALLER, agent_behind, agent_job, agent_line, from_owner_phone
from backend.app.application.services.role_mail import MailDesk, MailRejected, build_mail_desk
from backend.app.application.services.voice_mode_service import (
    VOICE_ROLES,
    VoiceModeService,
    role_by_id,
)
from backend.app.infrastructure.speech.edge_synthesizer import (
    EdgeSpeechSynthesizer,
)
from backend.app.infrastructure.speech.base import (
    SpeechSynthesisError,
    SpeechSynthesisUnavailableError,
)
from backend.app.infrastructure.transcription.base import (
    AudioTranscriptionError,
    AudioTranscriptionUnavailableError,
)


router = APIRouter()

_IMAGE_CONTENT_TYPE_SUFFIXES = {
    "image/bmp": ".bmp",
    "image/gif": ".gif",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/tiff": ".tiff",
    "image/webp": ".webp",
}

_TRANSPARENT_PNG_BASE64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/"
    "x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)

_FALLBACK_FEEDBACK_WORKFLOW_PRESETS = (
    FeedbackWorkflowPresetResponse(
        id="generator_only",
        name="Generator only",
        description="Run one implementation agent for the queued app feedback.",
        target_mode="generator_only",
        includes_reviewer=False,
        default=True,
    ),
    FeedbackWorkflowPresetResponse(
        id="generator_reviewer",
        name="Generator + Reviewer",
        description="Run the implementation agent, then review the result.",
        target_mode="generator_reviewer",
        includes_reviewer=True,
    ),
)
_FEEDBACK_WORKSPACE_KEY_PATTERN = re.compile(r"[^a-z0-9]+")
_BACKEND_FEATURES = {
    "message_outbox": True,
    "voice_mode_v1": True,
    "voice_delegation_v1": True,
    "voice_executions_v1": True,
    "voice_stream_v1": True,
    "voice_history_v1": True,
    "voice_team_home_v1": True,
    "video_preview_v1": True,
    "video_transcription_v1": True,
    "project_factory": True,
    "domain_factory": True,
    "sdd": True,
    "feedback_bridge": True,
    "app_updates": True,
    "project_secrets": True,
    "session_pagination_v1": True,
}


def get_container() -> AppContainer:
    raise RuntimeError("Container dependency was not configured.")


router.include_router(build_secret_router(get_container))


def get_message_service(
    container: AppContainer = Depends(get_container),
) -> MessageService:
    return container.message_service


@lru_cache(maxsize=1)
def _backend_commit() -> str | None:
    env_sha = os.environ.get("GITHUB_SHA") or os.environ.get("SOURCE_VERSION")
    if env_sha:
        return env_sha[:12]
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    commit = result.stdout.strip()
    return commit or None


from backend.app.application.services.backend_automation_release import loaded_revision as _loaded_automation_revision


@router.get("/automation/version")
def automation_version(container: AppContainer = Depends(get_container)):
    return {"environment": container.settings.bridge_environment, "commit": _loaded_automation_revision()}


@router.get("/health", response_model=HealthResponse)
async def healthcheck(
    container: AppContainer = Depends(get_container),
) -> HealthResponse:
    tailscale = detect_tailscale_info(
        container.settings.tailscale_socket,
        api_port=container.settings.api_port,
    )
    audio_status = container.audio_transcriber.status()
    speech_status = container.speech_synthesizer.status()
    persistence_issue = container.persistence_startup_issue
    return HealthResponse(
        server_name=container.settings.server_name,
        backend_version="bridge-local",
        backend_commit=_backend_commit(),
        features=_BACKEND_FEATURES,
        backend_mode=container.settings.effective_backend_mode,
        projects_root=container.settings.projects_root,
        persistence_available=container.message_service.is_persistence_available(),
        persistence_error_code=persistence_issue.code if persistence_issue else None,
        persistence_error_detail=persistence_issue.detail
        if persistence_issue
        else None,
        audio_transcription_backend=container.settings.audio_transcription_backend,
        audio_transcription_resolved_backend=audio_status.backend,
        audio_transcription_ready=audio_status.ready,
        audio_transcription_detail=audio_status.detail,
        speech_synthesis_backend=speech_status.backend,
        speech_synthesis_ready=speech_status.ready,
        speech_synthesis_detail=speech_status.detail,
        speech_synthesis_voice=speech_status.voice,
        speech_synthesis_response_format=speech_status.response_format,
        tailscale_installed=tailscale.installed,
        tailscale_online=tailscale.online,
        tailscale_tailnet_name=tailscale.tailnet_name,
        tailscale_device_name=tailscale.device_name,
        tailscale_magic_dns_name=tailscale.magic_dns_name,
        tailscale_ipv4=tailscale.ipv4,
        tailscale_suggested_url=tailscale.suggested_url,
        preferred_client_url=tailscale.preferred_client_url,
        public_base_urls=tailscale.public_base_urls,
        environment_identity=container.dev_pipeline_service.identity_payload(),
    )


def _dev_pipeline_response(data: dict[str, Any] | list[Any]) -> DevPipelineResponse:
    return DevPipelineResponse(
        kind="codex.devPipelineResponse",
        version=1,
        data=data,
    )


def _raise_dev_pipeline_error(exc: DevPipelineError) -> None:
    status_code = 403 if exc.code.endswith("_environment_required") else 409
    raise HTTPException(
        status_code=status_code,
        detail={"code": exc.code, "message": exc.message},
    )


def _notify_dev_pipeline_backend(
    *,
    notify_url: str | None,
    handoff_id: str,
    worker_id: str,
) -> None:
    if not notify_url:
        return
    body = json.dumps(
        {
            "handoff_id": handoff_id,
            "worker_id": worker_id,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        notify_url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            response.read()
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        # Best-effort wakeup only. DEV also reconciles queued backlog, so a
        # missed notify must not fail the PROD enqueue path.
        return


def _project_stage_run(container: AppContainer, run: dict[str, Any]) -> dict[str, Any]:
    projection: dict[str, Any] = {}
    job_id = run.get("job_id")
    job = container.message_service.get_job(str(job_id)) if job_id else None
    if run.get("status") in {"pause_requested", "paused", "resume_requested"}:
        projection["status"] = run["status"]
        projection["blocker_reason"] = run.get("blocker_reason")
    elif job is None:
        if job_id:
            projection["status"] = "blocked"
            projection["blocker_reason"] = "stage_run_job_missing"
        else:
            projection.setdefault("status", run.get("status") or "planned")
            projection.setdefault("blocker_reason", "stage_run_has_no_job")
    else:
        status_map = {
            "pending": "queued",
            "running": "running",
            "completed": "completed",
            "failed": "failed",
            "cancelled": "cancelled",
        }
        projection["status"] = status_map.get(str(job.status), str(job.status))
        projection["job_id"] = job.id
        projection["agent_run_id"] = job.run_id
        projection["started_at"] = job.created_at.isoformat()
        projection["finished_at"] = (
            job.completed_at.isoformat() if job.completed_at else None
        )
    evidence = dict(run.get("evidence") or {})
    evidence["changed_files"] = _stage_run_changed_files(run)
    messages = container.message_service.list_messages(str(run["session_id"]))
    run_messages = [
        message for message in messages if message.run_id == run.get("agent_run_id")
    ]
    message_text = "\n".join(message.content for message in run_messages)
    evidence["tests_declared"] = _stage_run_test_lines(message_text)
    evidence["tests_executed"] = _stage_run_test_lines(message_text, executed=True)
    reviewer_messages = [
        message
        for message in run_messages
        if _enum_value(message.agent_id) == "reviewer" and message.content.strip()
    ]
    reviewer_evidence = dict(evidence.get("reviewer") or {})
    if reviewer_messages:
        latest = reviewer_messages[-1].content.strip()
        contract = _stage_run_reviewer_contract(latest)
        reviewer_evidence.update(contract)
        if contract["status"] == "complete":
            evidence["final_summary"] = _stage_run_final_summary(
                run=run,
                reviewer=contract,
                changed_files=evidence["changed_files"],
                tests=evidence["tests_executed"] or evidence["tests_declared"],
            )
            projection.setdefault("status", "completed")
            projection.setdefault("finished_at", _utc_now_iso())
        elif contract["status"] == "continue":
            projection.setdefault("status", run.get("status") or "running")
        else:
            evidence.setdefault("blockers", []).append("reviewer_contract_invalid")
    evidence["reviewer"] = reviewer_evidence
    assistant_messages = [
        message
        for message in run_messages
        if _enum_value(message.role) == "assistant" and message.content.strip()
    ]
    if assistant_messages:
        evidence["final_summary"] = assistant_messages[-1].content.strip()[:2000]
    projection["evidence"] = evidence
    if projection:
        try:
            return container.dev_pipeline_service.update_stage_run_projection(
                run_id=str(run["id"]),
                projection=projection,
            )
        except DevPipelineError:
            return {**run, **projection}
    return run


def _stage_run_reviewer_contract(text: str) -> dict[str, Any]:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {
            "status": "invalid_contract",
            "raw": text[:1000],
            "blocker": "reviewer_response_must_be_json",
        }
    if not isinstance(parsed, dict):
        return {
            "status": "invalid_contract",
            "raw": text[:1000],
            "blocker": "reviewer_response_must_be_json_object",
        }
    status = str(parsed.get("status") or "").strip().lower()
    if status == "complete":
        summary = str(parsed.get("summary") or "").strip()
        if not summary:
            return {
                "status": "invalid_contract",
                "payload": parsed,
                "blocker": "reviewer_complete_requires_summary",
            }
        return {"status": "complete", "completion": summary, "payload": parsed}
    if status == "continue":
        prompt = str(parsed.get("prompt") or parsed.get("message") or "").strip()
        if not prompt:
            return {
                "status": "invalid_contract",
                "payload": parsed,
                "blocker": "reviewer_continue_requires_prompt",
            }
        return {"status": "continue", "continue": prompt, "payload": parsed}
    return {
        "status": "invalid_contract",
        "payload": parsed,
        "blocker": "reviewer_status_must_be_complete_or_continue",
    }


def _stage_run_final_summary(
    *,
    run: dict[str, Any],
    reviewer: dict[str, Any],
    changed_files: list[str],
    tests: list[str],
) -> str:
    files = "\n".join(f"- {item}" for item in changed_files) or "- Not reported"
    tests_text = "\n".join(f"- {item}" for item in tests) or "- Not reported"
    return "\n".join(
        [
            "Termine.",
            "",
            "Que cambio",
            reviewer.get("completion") or "Reviewer marked the stage complete.",
            "",
            "Archivos tocados",
            files,
            "",
            "Tests ejecutados",
            tests_text,
            "",
            "Riesgos",
            "- Review generated from DEV stage evidence; operator should verify.",
            "",
            "Que deberias probar",
            f"- Stage {run.get('stage_id')} on {run.get('branch')}",
            "",
            "Resultado final",
            "Reviewer JSON contract returned complete.",
        ]
    )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value))


def _stage_run_changed_files(run: dict[str, Any]) -> list[str]:
    stage = run.get("stage") or {}
    worktree_path = run.get("worktree_path") or stage.get("worktree_path")
    if not worktree_path:
        return []
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=worktree_path,
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return [
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip()
    ][:200]


def _stage_run_test_lines(text: str, *, executed: bool = False) -> list[str]:
    patterns = ("pytest", "ruff", "flutter test", "flutter analyze")
    lines = []
    for line in text.splitlines():
        lowered = line.lower()
        if any(pattern in lowered for pattern in patterns):
            if not executed or any(
                marker in lowered for marker in ("pass", "passed", "ran", "executed")
            ):
                lines.append(line.strip())
    return lines[:50]


_DEV_STAGE_AGENT_TURN_BUDGET = 20


def _dev_stage_handoff_payload(
    projection: dict[str, Any],
    *,
    stage_id: str,
) -> dict[str, Any]:
    for handoff in projection.get("handoffs") or []:
        if handoff.get("stage_id") == stage_id:
            payload = handoff.get("payload") or {}
            return payload if isinstance(payload, dict) else {}
    for backlog in projection.get("backlog") or []:
        if backlog.get("stage_id") != stage_id:
            continue
        handoff_id = backlog.get("handoff_id")
        for handoff in projection.get("handoffs") or []:
            if handoff.get("id") == handoff_id:
                payload = handoff.get("payload") or {}
                return payload if isinstance(payload, dict) else {}
    return {}


def _dev_stage_chat_title(stage: dict[str, Any], payload: dict[str, Any]) -> str:
    title = str(payload.get("title") or stage["spec_id"]).strip()
    return f"DEV {stage['stage_id']} - {title}"[:120]


def _dev_stage_generator_prompt(stage: dict[str, Any]) -> str:
    return "\n".join(
        [
            "Sos el Generator Codex de un stage DEV del Codex Mobile Bridge.",
            f"Stage: {stage['stage_id']}",
            f"Spec: {stage['spec_id']}",
            f"Worktree permitido: {stage['worktree_path']}",
            f"Branch permitido: {stage['branch']}",
            "",
            "Trabaja solo en ese worktree DEV. No toques PROD, no reinicies PROD y no "
            "promuevas cambios a produccion.",
            "Lee spec.md, plan.md y tasks.md antes de modificar codigo.",
            "Implementa el spec completo, actualiza tareas/evidencia cuando corresponda, "
            "ejecuta validaciones enfocadas y reporta archivos cambiados, tests, riesgos "
            "y blockers concretos.",
            "Si el reviewer devuelve un prompt de continuacion, seguilo y conserva el "
            "mismo objetivo hasta terminar el spec.",
        ]
    )


def _dev_stage_reviewer_prompt(stage: dict[str, Any]) -> str:
    return "\n".join(
        [
            "Sos el Reviewer Codex de un stage DEV del Codex Mobile Bridge.",
            f"Stage: {stage['stage_id']}",
            f"Spec: {stage['spec_id']}",
            f"Worktree esperado: {stage['worktree_path']}",
            "",
            "Despues de cada respuesta del generator, revisa estrictamente contra "
            "spec.md, plan.md, tasks.md y los acceptance criteria del handoff.",
            "Verifica que el generator trabaje solo en DEV, que no use mock/demo paths "
            "para releases reales, que ejecute tests relevantes y que deje evidencia.",
            "Si falta implementacion, tests, validacion, limpieza o documentacion, "
            "devolve status=continue con un prompt concreto en espanol para el generator.",
            "Usa status=complete solo cuando el spec este implementado, testeado, "
            "validado y listo para considerar merge a dev/main.",
            "No devuelvas texto fuera del JSON que exige el backend.",
        ]
    )


def _configure_dev_stage_agents(
    container: AppContainer,
    *,
    session_id: str,
    stage: dict[str, Any],
) -> None:
    configuration = AgentConfiguration.default().normalized()
    for agent_id, definition in configuration.agents.items():
        definition.trigger_interval = 0
        if agent_id == AgentId.GENERATOR:
            definition.enabled = True
            definition.label = "DEV Generator"
            definition.prompt = _dev_stage_generator_prompt(stage)
            definition.visibility = AgentVisibilityMode.VISIBLE
            definition.max_turns = _DEV_STAGE_AGENT_TURN_BUDGET
        elif agent_id == AgentId.REVIEWER:
            definition.enabled = True
            definition.label = "DEV Reviewer"
            definition.prompt = _dev_stage_reviewer_prompt(stage)
            definition.visibility = AgentVisibilityMode.COLLAPSED
            definition.max_turns = _DEV_STAGE_AGENT_TURN_BUDGET
        else:
            definition.enabled = False
            definition.max_turns = 0
    container.message_service.update_agent_configuration(
        session_id=session_id,
        configuration=AgentConfiguration(
            preset=AgentPreset.REVIEW,
            display_mode=AgentDisplayMode.SHOW_ALL,
            turn_budget_mode=TurnBudgetMode.EACH_AGENT,
            agents=configuration.agents,
            supervisor_member_ids=configuration.supervisor_member_ids,
            summary_strategy=configuration.summary_strategy,
        ),
    )


def _start_dev_stage_chat_run(
    container: AppContainer,
    *,
    stage_id: str,
    session_id: str,
    requested_by: str,
    initial_prompt: str | None = None,
) -> dict[str, Any]:
    stage = container.dev_pipeline_service.get_stage(stage_id)
    prepared = container.dev_pipeline_service.prepare_stage_run_start(
        stage_id=stage_id,
        session_id=session_id,
        backend_url=str(stage["backend_url"]),
        initial_prompt=initial_prompt,
    )
    _configure_dev_stage_agents(
        container,
        session_id=session_id,
        stage=prepared["stage"],
    )
    job = container.message_service.submit_message(
        prepared["prompt"],
        session_id=session_id,
        workspace_path=prepared["stage"]["worktree_path"],
    )
    run = container.dev_pipeline_service.record_stage_run_start(
        stage_id=stage_id,
        session_id=session_id,
        requested_by=requested_by,
        prompt=prepared["prompt"],
        job_id=job.id,
        agent_run_id=job.run_id,
        generator_max_turns=_DEV_STAGE_AGENT_TURN_BUDGET,
        reviewer_max_turns=_DEV_STAGE_AGENT_TURN_BUDGET,
    )
    projected = _project_stage_run(container, run)
    container.dev_pipeline_service.record_stage_auto_start(
        stage_id=stage_id,
        status=str(projected.get("status") or "queued"),
        session_id=session_id,
        run_id=str(projected["id"]),
    )
    return projected


def ensure_dev_stage_chat_run(
    container: AppContainer,
    *,
    stage_id: str,
    requested_by: str = "dev-auto-runner",
    initial_prompt: str | None = None,
    raise_errors: bool = False,
) -> dict[str, Any]:
    try:
        stage = container.dev_pipeline_service.get_stage(stage_id)
        projection = container.dev_pipeline_service.pipeline_projection(
            stage_id=stage_id
        )
        runs = list(projection.get("runs") or [])
        if runs:
            run = sorted(runs, key=lambda item: str(item.get("created_at") or ""))[-1]
            projected = _project_stage_run(container, run)
            container.dev_pipeline_service.record_stage_auto_start(
                stage_id=stage_id,
                status=str(projected.get("status") or run.get("status") or "queued"),
                session_id=str(run.get("session_id") or ""),
                run_id=str(run.get("id") or ""),
            )
            return projected

        payload = _dev_stage_handoff_payload(projection, stage_id=stage_id)
        bindings = [
            item for item in projection.get("sessions") or []
            if item.get("stage_id") == stage_id
        ]
        session_id = str(bindings[0]["session_id"]) if bindings else ""
        session = (
            container.message_service.get_session(session_id) if session_id else None
        )
        if session is None:
            session = container.message_service.create_session(
                title=_dev_stage_chat_title(stage, payload),
                workspace_path=stage["worktree_path"],
                title_is_placeholder=False,
            )
            session_id = session.id
        container.dev_pipeline_service.bind_stage_session(
            session_id=session_id,
            stage_id=stage_id,
        )
        return _start_dev_stage_chat_run(
            container,
            stage_id=stage_id,
            session_id=session_id,
            requested_by=requested_by,
            initial_prompt=initial_prompt,
        )
    except Exception as exc:
        reason = exc.code if isinstance(exc, DevPipelineError) else exc.__class__.__name__
        detail = exc.message if isinstance(exc, DevPipelineError) else str(exc)
        with suppress(Exception):
            container.dev_pipeline_service.record_stage_auto_start(
                stage_id=stage_id,
                status="blocked",
                blocker_reason=reason,
                blocker_detail=detail,
            )
        if raise_errors:
            raise
        return {
            "kind": "codex.devStageAutoStart",
            "version": 1,
            "stage_id": stage_id,
            "status": "blocked",
            "blocker_reason": reason,
            "blocker_detail": detail,
        }


@router.get("/dev-pipeline", response_model=DevPipelineResponse)
async def get_dev_pipeline_snapshot(
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        snapshot = container.dev_pipeline_service.snapshot()
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(snapshot)


@router.get("/dev-pipeline/projection", response_model=DevPipelineResponse)
async def get_dev_pipeline_projection(
    stage_id: str | None = Query(default=None, max_length=80),
    spec_id: str | None = Query(default=None, max_length=160),
    handoff_id: str | None = Query(default=None, max_length=120),
    status: str | None = Query(default=None, max_length=80),
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        projection = container.dev_pipeline_service.pipeline_projection(
            stage_id=stage_id,
            spec_id=spec_id,
            handoff_id=handoff_id,
            status=status,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(projection)


@router.get("/dev-pipeline/identity", response_model=DevPipelineResponse)
async def get_dev_pipeline_identity(
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    return _dev_pipeline_response(container.dev_pipeline_service.identity_payload())


@router.get("/dev-pipeline/permissions", response_model=DevPipelineResponse)
async def get_dev_pipeline_permissions(
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    return _dev_pipeline_response(container.dev_pipeline_service.permission_matrix())


@router.post("/dev-pipeline/handoffs/draft", response_model=DevPipelineResponse)
async def draft_dev_handoff(
    payload: DevPipelineHandoffDraftRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    session = None
    messages: list[dict[str, Any]] = []
    if payload.session_id:
        session = container.message_service.get_session(payload.session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "unknown_session",
                    "message": f"Session {payload.session_id} was not found.",
                },
            )
        messages = [
            {
                "id": message.id,
                "role": str(message.role),
                "agent_label": message.agent_label,
                "content": message.content,
                "created_at": message.created_at.isoformat(),
            }
            for message in container.message_service.list_messages(session.id)
        ]
    try:
        draft = container.dev_pipeline_service.draft_handoff(
            session_id=session.id if session else payload.session_id,
            session_title=session.title if session else None,
            workspace_path=session.workspace_path if session else None,
            messages=messages,
            title=payload.title,
            problem=payload.problem,
            context=payload.context,
            acceptance_criteria=payload.acceptance_criteria,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(draft)


@router.get(
    "/dev-pipeline/handoffs/drafts/{draft_id}", response_model=DevPipelineResponse
)
async def get_dev_handoff_draft(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        draft = container.dev_pipeline_service.get_handoff_draft(draft_id)
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(draft)


@router.post("/dev-pipeline/handoffs", response_model=DevPipelineResponse)
async def enqueue_dev_handoff(
    payload: DevPipelineHandoffRequest,
    background_tasks: BackgroundTasks,
    x_idempotency_key: str | None = Header(default=None),
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    selected_context = dict(payload.selected_context)
    selected_context.setdefault(
        "created_from_session_id", payload.created_from_session_id
    )
    selected_context.setdefault("created_by_action", payload.created_by_action)
    try:
        handoff = container.dev_pipeline_service.enqueue_handoff(
            payload.model_dump(),
            idempotency_key=x_idempotency_key or payload.idempotency_key,
            selected_context=selected_context,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    background_tasks.add_task(
        _notify_dev_pipeline_backend,
        notify_url=container.settings.dev_pipeline_dev_notify_url,
        handoff_id=str(handoff["id"]),
        worker_id=container.settings.dev_pipeline_auto_runner_worker_id,
    )
    return _dev_pipeline_response(handoff)


@router.post("/dev-pipeline/backlog/notify", response_model=DevPipelineResponse)
async def notify_dev_backlog(
    payload: DevPipelineBacklogNotifyRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.auto_materialize_backlog_item(
            worker_id=payload.worker_id,
            handoff_id=payload.handoff_id,
        )
        stage = item.get("stage") if isinstance(item, dict) else None
        if isinstance(stage, dict) and stage.get("stage_id"):
            item["stage_run"] = ensure_dev_stage_chat_run(
                container,
                stage_id=str(stage["stage_id"]),
                requested_by=payload.worker_id,
            )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post("/dev-pipeline/backlog/claim", response_model=DevPipelineResponse)
async def claim_dev_backlog(
    payload: DevPipelineClaimRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.claim_backlog_item(
            worker_id=payload.worker_id,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post(
    "/dev-pipeline/backlog/{handoff_id}/materialize",
    response_model=DevPipelineResponse,
)
async def materialize_dev_backlog(
    handoff_id: str,
    payload: DevPipelineMaterializeRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.materialize_backlog_item(
            handoff_id=handoff_id,
            worker_id=payload.worker_id,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post("/dev-pipeline/backfill/stages", response_model=DevPipelineResponse)
async def dry_run_dev_stage_backfill(
    payload: DevPipelineBackfillRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        result = container.dev_pipeline_service.backfill_stage_candidates(
            dry_run=payload.dry_run,
            spec_ids=payload.spec_ids,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(result)


@router.post("/dev-pipeline/stages", response_model=DevPipelineResponse)
async def register_dev_stage(
    payload: DevPipelineStageRegisterRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        stage = container.dev_pipeline_service.register_stage(
            spec_id=payload.spec_id,
            stage_id=payload.stage_id,
            branch=payload.branch,
            worktree_path=payload.worktree_path,
            backend_url=payload.backend_url,
            owner=payload.owner,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(stage)


@router.post("/dev-pipeline/sessions/bind", response_model=DevPipelineResponse)
async def bind_dev_stage_session(
    payload: DevPipelineSessionBindRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        binding = container.dev_pipeline_service.bind_session(
            session_id=payload.session_id,
            stage_id=payload.stage_id,
            workspace_path=payload.workspace_path,
            branch=payload.branch,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(binding)


@router.post(
    "/dev-pipeline/stages/{stage_id}/sessions",
    response_model=DevPipelineResponse,
)
async def bind_or_create_dev_stage_session(
    stage_id: str,
    payload: DevPipelineStageSessionRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        stage = container.dev_pipeline_service.get_stage(stage_id)
        if payload.session_id:
            session = container.message_service.get_session(payload.session_id)
            if session is None:
                raise DevPipelineError(
                    "unknown_session", f"Session {payload.session_id} was not found."
                )
            session_id = session.id
        else:
            session = container.message_service.create_session(
                title=payload.title or f"{stage_id} DEV Stage",
                workspace_path=stage["worktree_path"],
            )
            session_id = session.id
        binding = container.dev_pipeline_service.bind_stage_session(
            session_id=session_id,
            stage_id=stage_id,
        )
        _configure_dev_stage_agents(
            container,
            session_id=session_id,
            stage=stage,
        )
    except (DevPipelineError, RuntimeError, ValueError) as exc:
        if isinstance(exc, DevPipelineError):
            _raise_dev_pipeline_error(exc)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _dev_pipeline_response(binding)


@router.get(
    "/dev-pipeline/sessions/{session_id}/binding",
    response_model=DevPipelineResponse,
)
async def get_dev_stage_session_binding(
    session_id: str,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        binding = container.dev_pipeline_service.get_stage_session_binding(
            session_id=session_id,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(binding)


@router.post(
    "/dev-pipeline/stages/{stage_id}/runs/start",
    response_model=DevPipelineResponse,
)
async def start_dev_stage_run(
    stage_id: str,
    payload: DevPipelineStageRunRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        run = _start_dev_stage_chat_run(
            container,
            stage_id=stage_id,
            session_id=payload.session_id,
            requested_by=payload.requested_by,
            initial_prompt=payload.initial_prompt,
        )
    except (DevPipelineError, RuntimeError, ValueError) as exc:
        if isinstance(exc, DevPipelineError):
            _raise_dev_pipeline_error(exc)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _dev_pipeline_response(run)


@router.get(
    "/dev-pipeline/stage-runs/{run_id}",
    response_model=DevPipelineResponse,
)
async def get_dev_stage_run(
    run_id: str,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        run = container.dev_pipeline_service.stage_run_status(run_id=run_id)
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(_project_stage_run(container, run))


@router.post(
    "/dev-pipeline/stage-runs/{run_id}/cancel",
    response_model=DevPipelineResponse,
)
async def cancel_dev_stage_run(
    run_id: str,
    payload: DevPipelineStageRunControlRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        run = container.dev_pipeline_service.stage_run_status(run_id=run_id)
        if run.get("job_id"):
            container.message_service.cancel_job(str(run["job_id"]))
        run = container.dev_pipeline_service.control_stage_run(
            run_id=run_id,
            action="cancel",
            requested_by=payload.requested_by,
        )
    except (DevPipelineError, RuntimeError, ValueError) as exc:
        if isinstance(exc, DevPipelineError):
            _raise_dev_pipeline_error(exc)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _dev_pipeline_response(_project_stage_run(container, run))


@router.post(
    "/dev-pipeline/stage-runs/{run_id}/retry",
    response_model=DevPipelineResponse,
)
async def retry_dev_stage_run(
    run_id: str,
    payload: DevPipelineStageRunControlRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        run = container.dev_pipeline_service.stage_run_status(run_id=run_id)
        retry_job = None
        if run.get("job_id"):
            retry_job = container.message_service.retry_job(str(run["job_id"]))
        run = container.dev_pipeline_service.control_stage_run(
            run_id=run_id,
            action="retry",
            requested_by=payload.requested_by,
        )
        if retry_job is not None:
            run = container.dev_pipeline_service.update_stage_run_projection(
                run_id=run_id,
                projection={
                    "job_id": retry_job.id,
                    "agent_run_id": retry_job.run_id,
                    "status": "queued",
                    "started_at": retry_job.created_at.isoformat(),
                    "finished_at": None,
                },
            )
    except (DevPipelineError, RuntimeError, ValueError) as exc:
        if isinstance(exc, DevPipelineError):
            _raise_dev_pipeline_error(exc)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _dev_pipeline_response(_project_stage_run(container, run))


@router.post(
    "/dev-pipeline/stage-runs/{run_id}/pause",
    response_model=DevPipelineResponse,
)
async def pause_dev_stage_run(
    run_id: str,
    payload: DevPipelineStageRunControlRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        run = container.dev_pipeline_service.control_stage_run(
            run_id=run_id,
            action="pause",
            requested_by=payload.requested_by,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(_project_stage_run(container, run))


@router.post(
    "/dev-pipeline/stage-runs/{run_id}/resume",
    response_model=DevPipelineResponse,
)
async def resume_dev_stage_run(
    run_id: str,
    payload: DevPipelineStageRunControlRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        run = container.dev_pipeline_service.control_stage_run(
            run_id=run_id,
            action="resume",
            requested_by=payload.requested_by,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(_project_stage_run(container, run))


@router.post(
    "/dev-pipeline/stages/{stage_id}/lifecycle", response_model=DevPipelineResponse
)
async def run_dev_stage_lifecycle(
    stage_id: str,
    payload: DevPipelineStageLifecycleRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        result = container.dev_pipeline_service.stage_lifecycle(
            stage_id=stage_id,
            action=payload.action,
            apply=payload.apply,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(result)


@router.post("/dev-pipeline/merge-queue", response_model=DevPipelineResponse)
async def queue_dev_stage_merge(
    payload: DevPipelineMergeRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.queue_merge(
            stage_id=payload.stage_id,
            requested_by=payload.requested_by,
            approved=payload.approved,
            evidence_validated=payload.evidence_validated,
            validation_passed=payload.validation_passed,
            validation_log=payload.validation_log,
            tests_executed=payload.tests_executed,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.get("/dev-pipeline/merge-queue/{merge_id}", response_model=DevPipelineResponse)
async def get_dev_stage_merge_status(
    merge_id: str,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.merge_status(merge_id=merge_id)
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post(
    "/dev-pipeline/merge-queue/{merge_id}/apply",
    response_model=DevPipelineResponse,
)
async def apply_dev_stage_merge(
    merge_id: str,
    payload: DevPipelineMergeApplyRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.apply_merge(
            merge_id=merge_id,
            requested_by=payload.requested_by,
            evidence_validated=payload.evidence_validated,
            validation_passed=payload.validation_passed,
            validation_log=payload.validation_log,
            tests_executed=payload.tests_executed,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post("/dev-pipeline/promotions", response_model=DevPipelineResponse)
async def request_dev_pipeline_promotion(
    payload: DevPipelinePromotionRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.request_promotion(
            requested_by=payload.requested_by,
            target=payload.target,
            release_tag=payload.release_tag,
            user_approved=payload.user_approved,
            dry_run=payload.dry_run,
            drain_status=container.message_service.backend_drain_status(),
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.get("/dev-pipeline/promotions/{promotion_id}", response_model=DevPipelineResponse)
async def get_dev_pipeline_promotion(
    promotion_id: str,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.promotion_status(
            promotion_id=promotion_id,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post(
    "/dev-pipeline/promotions/{promotion_id}/advance",
    response_model=DevPipelineResponse,
)
async def advance_dev_pipeline_promotion(
    promotion_id: str,
    payload: DevPipelinePromotionAdvanceRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.advance_promotion(
            promotion_id=promotion_id,
            requested_by=payload.requested_by,
            user_approved=payload.user_approved,
            dry_run=payload.dry_run,
            drain_status=container.message_service.backend_drain_status(),
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post("/dev-pipeline/prod-update/status", response_model=DevPipelineResponse)
async def get_prod_update_gate_status(
    payload: DevPipelineProdUpdateRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.prod_update_status(
            prepared_update_id=payload.prepared_update_id,
            update_version=payload.update_version,
            force_requested=payload.force_requested,
            acknowledged=payload.acknowledged,
            requested_by=payload.requested_by,
            strong_confirmation=payload.strong_confirmation,
            drain_status=container.message_service.backend_drain_status(),
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.get("/dev-pipeline/prod-update/status", response_model=DevPipelineResponse)
async def read_prod_update_gate_status(
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.prod_update_status(
            prepared_update_id=None,
            drain_status=container.message_service.backend_drain_status(),
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post("/dev-pipeline/prod-update/prepare", response_model=DevPipelineResponse)
async def prepare_prod_update_gate(
    payload: DevPipelineProdUpdatePrepareRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.prod_update_status(
            prepared_update_id=payload.prepared_update_id,
            update_version=payload.update_version,
            requested_by=payload.requested_by,
            drain_status=container.message_service.backend_drain_status(),
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post(
    "/dev-pipeline/prod-update/acknowledge",
    response_model=DevPipelineResponse,
)
async def acknowledge_prod_update_gate(
    payload: DevPipelineProdUpdateAcknowledgeRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.prod_update_status(
            prepared_update_id=None,
            acknowledged=True,
            requested_by=payload.acknowledged_by,
            drain_status=container.message_service.backend_drain_status(),
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post("/dev-pipeline/prod-update/force", response_model=DevPipelineResponse)
async def force_prod_update_gate(
    payload: DevPipelineProdUpdateForceRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        item = container.dev_pipeline_service.prod_update_status(
            prepared_update_id=None,
            force_requested=True,
            requested_by=payload.requested_by,
            strong_confirmation=payload.strong_confirmation,
            drain_status=container.message_service.backend_drain_status(),
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(item)


@router.post(
    "/dev-pipeline/release-channels/validate", response_model=DevPipelineResponse
)
async def validate_dev_pipeline_release_channels(
    payload: DevPipelineReleaseChannelValidationRequest,
    container: AppContainer = Depends(get_container),
) -> DevPipelineResponse:
    try:
        result = container.dev_pipeline_service.validate_release_channels(
            payload.configs,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    return _dev_pipeline_response(result)


@router.get("/capabilities", response_model=ServerCapabilitiesResponse)
async def capabilities(
    container: AppContainer = Depends(get_container),
) -> ServerCapabilitiesResponse:
    audio_status = container.audio_transcriber.status()
    speech_status = container.speech_synthesizer.status()
    service = container.message_service
    tailscale = detect_tailscale_info(
        container.settings.tailscale_socket,
        api_port=container.settings.api_port,
    )
    return ServerCapabilitiesResponse(
        supports_audio_input=audio_status.ready,
        supports_speech_output=speech_status.ready,
        supports_image_input=service.supports_image_input(),
        supports_document_input=True,
        supports_attachment_batch=True,
        supports_job_cancellation=service.supports_job_cancellation(),
        supports_job_retry=service.supports_job_retry(),
        supports_push_job_stream=True,
        supports_sdd=True,
        supports_project_factory=True,
        supports_domain_factory=True,
        backend_version="bridge-local",
        backend_commit=_backend_commit(),
        features=_BACKEND_FEATURES,
        speech_output_backend=speech_status.backend,
        speech_output_voice=speech_status.voice,
        speech_output_response_format=speech_status.response_format,
        audio_max_upload_bytes=container.settings.audio_max_upload_bytes,
        image_max_upload_bytes=container.settings.image_max_upload_bytes,
        document_max_upload_bytes=container.settings.document_max_upload_bytes,
        document_text_char_limit=container.settings.document_text_char_limit,
        feedback_source_workspace_aliases=(
            container.settings.feedback_source_workspace_alias_map
        ),
        preferred_client_url=tailscale.preferred_client_url,
        public_base_urls=tailscale.public_base_urls,
    )


@router.get("/assets", response_model=AssetDepotListResponse)
async def list_asset_depot_assets(
    limit: int = 100,
    container: AppContainer = Depends(get_container),
) -> AssetDepotListResponse:
    assets = await run_in_threadpool(
        container.asset_depot_service.list_assets,
        limit=limit,
    )
    return AssetDepotListResponse(
        assets=[AssetDepotItemResponse(**asset.to_payload()) for asset in assets],
    )


@router.post("/assets", response_model=AssetDepotItemResponse)
async def upload_asset_depot_asset(
    asset: UploadFile = File(...),
    source: str = Form(default="manual_upload"),
    container: AppContainer = Depends(get_container),
) -> AssetDepotItemResponse:
    temp_path = await _store_uploaded_file(
        asset,
        max_bytes=container.settings.asset_depot_max_upload_bytes,
        default_filename="asset-upload.bin",
        size_limit_label="Asset",
    )
    try:
        content = temp_path.read_bytes()
        created = await run_in_threadpool(
            container.asset_depot_service.create_asset,
            filename=asset.filename or temp_path.name,
            content_type=asset.content_type,
            content=content,
            source=source,
        )
    except AssetDepotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        temp_path.unlink(missing_ok=True)
        await asset.close()
    return AssetDepotItemResponse(**created.to_payload())


@router.post("/assets/from-job-attachment", response_model=AssetDepotItemResponse)
async def create_asset_from_job_attachment(
    request: AssetDepotFromJobAttachmentRequest,
    container: AppContainer = Depends(get_container),
) -> AssetDepotItemResponse:
    attachment = await run_in_threadpool(
        container.message_service.get_job_image_attachment_file,
        request.job_id,
        request.attachment_index,
    )
    if attachment is None:
        raise HTTPException(status_code=404, detail="Job attachment not found.")
    try:
        created = await run_in_threadpool(
            container.asset_depot_service.import_file,
            path=attachment.path,
            filename=attachment.path.name,
            content_type=attachment.media_type,
            source=request.source,
        )
    except AssetDepotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return AssetDepotItemResponse(**created.to_payload())


@router.get("/assets/{asset_id}", response_model=AssetDepotItemResponse)
async def get_asset_depot_asset(
    asset_id: str,
    container: AppContainer = Depends(get_container),
) -> AssetDepotItemResponse:
    try:
        asset = await run_in_threadpool(
            container.asset_depot_service.get_asset,
            asset_id,
        )
    except AssetDepotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found.")
    return AssetDepotItemResponse(**asset.to_payload())


@router.get("/assets/{asset_id}/download")
async def download_asset_depot_asset(
    asset_id: str,
    container: AppContainer = Depends(get_container),
) -> FileResponse:
    try:
        asset = await run_in_threadpool(
            container.asset_depot_service.get_asset,
            asset_id,
        )
    except AssetDepotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found.")
    return FileResponse(
        container.asset_depot_service.asset_file_path(asset),
        media_type=asset.content_type,
        filename=asset.original_filename,
    )


@router.delete("/assets/{asset_id}", response_model=AssetDepotDeleteResponse)
async def delete_asset_depot_asset(
    asset_id: str,
    container: AppContainer = Depends(get_container),
) -> AssetDepotDeleteResponse:
    try:
        deleted = await run_in_threadpool(
            container.asset_depot_service.delete_asset,
            asset_id,
        )
    except AssetDepotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Asset not found.")
    return AssetDepotDeleteResponse(asset_id=asset_id, deleted=True)


@router.get("/project-factory/options", response_model=ProjectFactoryOptionsResponse)
async def project_factory_options(
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryOptionsResponse:
    payload = container.project_factory_service.options()
    payload["scaffold_enabled"] = container.settings.project_scaffold_enabled
    scaffold = payload.get("scaffold")
    if isinstance(scaffold, dict):
        scaffold["github_owner_inferred"] = bool(
            container.settings.project_factory_github_owner
        )
        scaffold["github_owner_required"] = not bool(
            container.settings.project_factory_github_owner
        )
    return ProjectFactoryOptionsResponse(**payload)


@router.post(
    "/project-factory/scaffolds",
    response_model=ProjectScaffoldDraftResponse,
)
async def create_project_scaffold_draft(
    request: ProjectScaffoldDraftRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldDraftResponse:
    _require_project_scaffold_enabled(container)
    try:
        draft = await run_in_threadpool(
            container.project_scaffold_service.create_draft,
            _project_scaffold_draft_input(request),
        )
    except ScaffoldError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ProjectScaffoldDraftResponse(**draft.to_payload())


@router.get(
    "/project-factory/scaffolds",
    response_model=ProjectScaffoldDraftsResponse,
)
async def list_project_scaffold_drafts(
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldDraftsResponse:
    _require_project_scaffold_enabled(container)
    drafts = await run_in_threadpool(container.project_scaffold_service.list_drafts)
    return ProjectScaffoldDraftsResponse(
        drafts=[ProjectScaffoldDraftResponse(**item.to_payload()) for item in drafts]
    )


@router.get(
    "/project-factory/scaffolds/{draft_id}",
    response_model=ProjectScaffoldDraftResponse,
)
async def get_project_scaffold_draft(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldDraftResponse:
    _require_project_scaffold_enabled(container)
    draft = await run_in_threadpool(
        container.project_scaffold_service.get_draft,
        draft_id,
    )
    if draft is None:
        raise HTTPException(status_code=404, detail="Scaffold draft not found.")
    return ProjectScaffoldDraftResponse(**draft.to_payload())


@router.post(
    "/project-factory/scaffolds/{draft_id}/confirm",
    response_model=ProjectScaffoldDraftResponse,
)
async def confirm_project_scaffold_draft(
    draft_id: str,
    request: ProjectScaffoldConfirmRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldDraftResponse:
    _require_project_scaffold_enabled(container)
    try:
        draft = await run_in_threadpool(
            container.project_scaffold_service.confirm_draft,
            draft_id,
            request.expected_contract_hash,
        )
    except ScaffoldError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ProjectScaffoldDraftResponse(**draft.to_payload())


@router.post(
    "/project-factory/scaffolds/{draft_id}/jobs",
    response_model=ProjectScaffoldJobResponse,
)
async def start_project_scaffold_job(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldJobResponse:
    _require_project_scaffold_enabled(container)
    try:
        job = await run_in_threadpool(
            container.project_scaffold_service.start_or_resume,
            draft_id,
        )
    except ScaffoldError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if container.settings.project_factory_async_jobs:
        Thread(
            target=container.project_scaffold_service.run,
            args=(job.id,),
            daemon=True,
        ).start()
    else:
        job = await run_in_threadpool(container.project_scaffold_service.run, job.id)
    return ProjectScaffoldJobResponse(**job.to_payload())


@router.get(
    "/project-factory/scaffold-jobs",
    response_model=ProjectScaffoldJobsResponse,
)
async def list_project_scaffold_jobs(
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldJobsResponse:
    _require_project_scaffold_enabled(container)
    jobs = await run_in_threadpool(container.project_scaffold_service.list_jobs)
    return ProjectScaffoldJobsResponse(
        jobs=[ProjectScaffoldJobResponse(**item.to_payload()) for item in jobs]
    )


@router.get(
    "/project-factory/scaffold-jobs/{job_id}",
    response_model=ProjectScaffoldJobResponse,
)
async def get_project_scaffold_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldJobResponse:
    _require_project_scaffold_enabled(container)
    job = await run_in_threadpool(container.project_scaffold_service.get_job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scaffold job not found.")
    return ProjectScaffoldJobResponse(**job.to_payload())


@router.post(
    "/project-factory/scaffold-jobs/{job_id}/retry",
    response_model=ProjectScaffoldJobResponse,
)
async def retry_project_scaffold_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldJobResponse:
    _require_project_scaffold_enabled(container)
    try:
        job = await run_in_threadpool(container.project_scaffold_service.retry, job_id)
        job = await run_in_threadpool(container.project_scaffold_service.run, job.id)
    except ScaffoldError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ProjectScaffoldJobResponse(**job.to_payload())


@router.post(
    "/project-factory/scaffold-jobs/{job_id}/cancel",
    response_model=ProjectScaffoldJobResponse,
)
async def cancel_project_scaffold_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldJobResponse:
    _require_project_scaffold_enabled(container)
    try:
        job = await run_in_threadpool(container.project_scaffold_service.cancel, job_id)
    except ScaffoldError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ProjectScaffoldJobResponse(**job.to_payload())


@router.get("/project-factory/scaffold-jobs/{job_id}/result")
async def get_project_scaffold_result(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    _require_project_scaffold_enabled(container)
    job = await run_in_threadpool(container.project_scaffold_service.get_job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scaffold job not found.")
    if job.result is None:
        raise HTTPException(status_code=409, detail="Scaffold result is not ready.")
    return dict(job.result)


@router.post(
    "/project-factory/scaffold-jobs/{job_id}/start-product",
    response_model=ProjectScaffoldJobResponse,
)
async def start_product_from_scaffold(
    job_id: str,
    request: ProjectScaffoldStartProductRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectScaffoldJobResponse:
    _require_project_scaffold_enabled(container)
    job = await run_in_threadpool(container.project_scaffold_service.get_job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scaffold job not found.")
    if job.domain_factory_relationship is not None:
        return ProjectScaffoldJobResponse(**job.to_payload())
    if job.lifecycle_state is not ScaffoldLifecycleState.SCAFFOLD_READY:
        raise HTTPException(
            status_code=409,
            detail="Start Product requires scaffold_ready.",
        )
    linked = False
    try:
        domain_context = await run_in_threadpool(
            container.domain_factory_service.build_context,
            session_id=request.session_id,
            workspace_path=job.workspace_path,
        )
        if domain_context.blockers:
            blocker_codes = ", ".join(item.code for item in domain_context.blockers)
            raise RuntimeError(
                f"Domain Factory preflight failed: {blocker_codes or 'unknown'}"
            )
        job = await run_in_threadpool(
            container.project_scaffold_service.start_product,
            job_id,
            session_id=request.session_id,
        )
        linked = True
        domain_start = await run_in_threadpool(
            container.domain_factory_service.start,
            session_id=request.session_id,
            workspace_path=job.workspace_path,
        )
        if domain_start.status != "ready":
            blocker_codes = ", ".join(
                item.code for item in domain_start.context.blockers
            )
            raise RuntimeError(
                f"Domain Factory did not activate: {blocker_codes or 'unknown'}"
            )
    except ValueError as exc:
        if linked:
            await run_in_threadpool(
                container.project_scaffold_service.rollback_product_start,
                job_id,
                session_id=request.session_id,
            )
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RuntimeError, ScaffoldError) as exc:
        if linked:
            await run_in_threadpool(
                container.project_scaffold_service.rollback_product_start,
                job_id,
                session_id=request.session_id,
            )
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ProjectScaffoldJobResponse(**job.to_payload())


@router.post("/project-factory/drafts", response_model=ProjectFactoryDraftResponse)
async def create_project_factory_draft(
    request: ProjectFactoryDraftRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryDraftResponse:
    if request.creation_mode == CreationMode.SCAFFOLD.value:
        _require_project_scaffold_enabled(container)
        raise HTTPException(
            status_code=409,
            detail=(
                "Scaffold creation must use /project-factory/scaffolds so product "
                "intake and execution cannot be started implicitly."
            ),
        )
    draft = await run_in_threadpool(
        container.project_factory_service.create_draft,
        _project_factory_manifest_input(request),
    )
    return ProjectFactoryDraftResponse(**draft.to_payload())


@router.get("/project-factory/drafts", response_model=ProjectFactoryDraftsResponse)
async def list_project_factory_drafts(
    limit: int = 50,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryDraftsResponse:
    drafts = await run_in_threadpool(
        container.project_factory_service.list_drafts,
        limit=limit,
    )
    return ProjectFactoryDraftsResponse(drafts=list(drafts))


@router.get(
    "/project-factory/drafts/{draft_id}",
    response_model=ProjectFactoryDraftResponse,
)
async def get_project_factory_draft(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryDraftResponse:
    draft = await run_in_threadpool(
        container.project_factory_service.get_draft,
        draft_id,
    )
    if draft is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryDraftResponse(**draft.to_payload())


@router.post(
    "/project-factory/drafts/{draft_id}/dry-run",
    response_model=ProjectFactoryDryRunResponse,
)
async def project_factory_dry_run(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryDryRunResponse:
    manifest_plan = await run_in_threadpool(
        container.project_factory_service.dry_run,
        draft_id,
    )
    if manifest_plan is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryDryRunResponse(**manifest_plan.to_payload())


@router.get(
    "/project-factory/drafts/{draft_id}/intake",
    response_model=ProjectFactoryGuidedIntakeResponse,
)
async def get_project_factory_guided_intake(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryGuidedIntakeResponse:
    payload = await run_in_threadpool(
        container.project_factory_service.get_guided_intake,
        draft_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryGuidedIntakeResponse(**payload)


@router.post(
    "/project-factory/drafts/{draft_id}/intake/answers",
    response_model=ProjectFactoryGuidedIntakeResponse,
)
async def answer_project_factory_guided_intake(
    draft_id: str,
    request: ProjectFactoryGuidedIntakeAnswerRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryGuidedIntakeResponse:
    payload = await run_in_threadpool(
        container.project_factory_service.answer_guided_intake_question,
        draft_id,
        question_id=request.question_id,
        value=request.value,
        source=request.source,
        confidence=request.confidence,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryGuidedIntakeResponse(**payload)


@router.post(
    "/project-factory/drafts/{draft_id}/intake/preview",
    response_model=ProjectFactoryGuidedIntakeResponse,
)
async def preview_project_factory_guided_intake_contract(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryGuidedIntakeResponse:
    payload = await run_in_threadpool(
        container.project_factory_service.preview_guided_intake_contract,
        draft_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryGuidedIntakeResponse(**payload)


@router.post(
    "/project-factory/drafts/{draft_id}/intake/confirm",
    response_model=ProjectFactoryGuidedIntakeResponse,
)
async def confirm_project_factory_guided_intake_contract(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryGuidedIntakeResponse:
    payload = await run_in_threadpool(
        container.project_factory_service.confirm_guided_intake_contract,
        draft_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryGuidedIntakeResponse(**payload)


@router.post(
    "/project-factory/drafts/{draft_id}/init",
    response_model=ProjectFactoryInitJobResponse,
)
async def start_project_factory_deterministic_init(
    draft_id: str,
    request: ProjectFactoryInitStartRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryInitJobResponse:
    draft = await run_in_threadpool(
        container.project_factory_service.get_draft,
        draft_id,
    )
    if draft is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    project_slug = draft.request.slug or _project_factory_slug(
        draft.request.name or draft_id,
    )
    job = await run_in_threadpool(
        container.project_factory_init_service.start_or_resume,
        draft_id=draft_id,
        chat_session_id=request.chat_session_id,
        workspace_path=str(
            (Path(container.settings.projects_root) / project_slug).resolve()
        ),
        project_name=draft.request.name,
        slug=project_slug,
        frontend_strategy=draft.request.frontend_strategy,
    )
    if container.settings.project_factory_async_jobs:
        Thread(
            target=container.project_factory_init_service.run_pipeline,
            args=(job.id,),
            daemon=True,
        ).start()
    return ProjectFactoryInitJobResponse(
        **container.project_factory_init_service.to_response_payload(job)
    )


@router.get(
    "/project-factory/init-jobs/{init_job_id}",
    response_model=ProjectFactoryInitJobResponse,
)
async def get_project_factory_deterministic_init(
    init_job_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryInitJobResponse:
    job = await run_in_threadpool(
        container.project_factory_init_service.get_job,
        init_job_id,
    )
    if job is None:
        raise HTTPException(
            status_code=404,
            detail="Project factory init job not found.",
        )
    return ProjectFactoryInitJobResponse(
        **container.project_factory_init_service.to_response_payload(job)
    )


@router.post(
    "/project-factory/drafts/{draft_id}/reference-assets",
    response_model=ProjectFactoryReferenceAssetResponse,
)
async def upload_project_factory_reference_asset(
    draft_id: str,
    asset: UploadFile = File(...),
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryReferenceAssetResponse:
    content = await asset.read()
    try:
        created_asset = await run_in_threadpool(
            container.project_factory_service.create_reference_asset,
            draft_id=draft_id,
            filename=asset.filename or "",
            content_type=asset.content_type,
            content=content,
        )
    except ProjectFactoryReferenceAssetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if created_asset is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryReferenceAssetResponse(**created_asset.to_payload())


@router.get(
    "/project-factory/drafts/{draft_id}/reference-assets",
    response_model=ProjectFactoryReferenceAssetsResponse,
)
async def list_project_factory_reference_assets(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryReferenceAssetsResponse:
    assets = await run_in_threadpool(
        container.project_factory_service.list_reference_assets,
        draft_id,
    )
    if assets is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryReferenceAssetsResponse(
        draft_id=draft_id,
        assets=[
            ProjectFactoryReferenceAssetResponse(**asset.to_payload())
            for asset in assets
        ],
    )


@router.delete(
    "/project-factory/drafts/{draft_id}/reference-assets/{asset_id}",
    response_model=ProjectFactoryReferenceAssetDeleteResponse,
)
async def delete_project_factory_reference_asset(
    draft_id: str,
    asset_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryReferenceAssetDeleteResponse:
    try:
        deleted = await run_in_threadpool(
            container.project_factory_service.delete_reference_asset,
            draft_id=draft_id,
            asset_id=asset_id,
        )
    except ProjectFactoryReferenceAssetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if deleted is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    if not deleted:
        raise HTTPException(status_code=404, detail="Reference asset not found.")
    return ProjectFactoryReferenceAssetDeleteResponse(
        draft_id=draft_id,
        asset_id=asset_id,
        deleted=True,
    )


@router.post(
    "/project-factory/drafts/{draft_id}/assets",
    response_model=ProjectFactoryDraftAssetResponse,
)
async def link_project_factory_draft_asset(
    draft_id: str,
    request: ProjectFactoryDraftAssetLinkRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryDraftAssetResponse:
    try:
        linked = await run_in_threadpool(
            container.project_factory_service.link_asset_to_draft,
            draft_id=draft_id,
            asset_id=request.asset_id,
            role=request.role,
            notes=request.notes,
        )
    except AssetDepotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if linked is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryDraftAssetResponse(**linked.to_payload())


@router.get(
    "/project-factory/drafts/{draft_id}/assets",
    response_model=ProjectFactoryDraftAssetsResponse,
)
async def list_project_factory_draft_assets(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryDraftAssetsResponse:
    assets = await run_in_threadpool(
        container.project_factory_service.list_draft_assets,
        draft_id,
    )
    if assets is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryDraftAssetsResponse(
        draft_id=draft_id,
        assets=[
            ProjectFactoryDraftAssetResponse(**asset.to_payload()) for asset in assets
        ],
    )


@router.post(
    "/project-factory/drafts/{draft_id}/generate",
    response_model=ProjectFactoryJobResponse,
)
async def start_project_factory_generation(
    draft_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryJobResponse:
    try:
        job = await run_in_threadpool(
            container.project_factory_service.start_generation,
            draft_id,
        )
    except ProjectFactoryGenerationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if job is None:
        raise HTTPException(status_code=404, detail="Project factory draft not found.")
    return ProjectFactoryJobResponse(**job.to_payload())


@router.get("/project-factory/jobs", response_model=ProjectFactoryJobsResponse)
async def list_project_factory_jobs(
    status: str | None = None,
    draft_id: str | None = None,
    limit: int = 50,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryJobsResponse:
    jobs = await run_in_threadpool(
        container.project_factory_service.list_jobs,
        status=status,
        draft_id=draft_id,
        limit=limit,
    )
    return ProjectFactoryJobsResponse(jobs=list(jobs))


@router.get(
    "/project-factory/jobs/{job_id}",
    response_model=ProjectFactoryJobResponse,
)
async def get_project_factory_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryJobResponse:
    job = await run_in_threadpool(container.project_factory_service.get_job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Project factory job not found.")
    return ProjectFactoryJobResponse(**job.to_payload())


@router.get(
    "/project-factory/doctor",
    response_model=ProjectFactoryDoctorResponse,
)
async def project_factory_doctor(
    container: AppContainer = Depends(get_container),
) -> ProjectFactoryDoctorResponse:
    payload = await run_in_threadpool(container.project_factory_service.doctor)
    payload["web_preview"] = await run_in_threadpool(
        container.cloudflare_preview_doctor_service.doctor,
    )
    return ProjectFactoryDoctorResponse(**payload)


@router.post("/web-previews/plan", response_model=WebPreviewResponse)
async def plan_web_preview(
    request: WebPreviewPlanRequest,
    container: AppContainer = Depends(get_container),
) -> WebPreviewResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_deploy_service.plan,
            WebPreviewPlanInput(
                project_path=request.project_path,
                manifest_path=request.manifest_path,
                source_app=request.source_app,
            ),
        )
    except WebPreviewError as exc:
        raise _web_preview_http_error(exc) from exc
    return await _web_preview_response(payload, container)


@router.post("/web-previews/deploy", response_model=WebPreviewResponse)
async def deploy_web_preview(
    request: WebPreviewDeployRequest,
    container: AppContainer = Depends(get_container),
) -> WebPreviewResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_deploy_service.deploy,
            WebPreviewDeployInput(
                project_path=request.project_path,
                manifest_path=request.manifest_path,
                source_app=request.source_app,
                confirm_apply=request.confirm_apply,
                expected_plan_hash=request.expected_plan_hash,
            ),
        )
    except WebPreviewError as exc:
        raise _web_preview_http_error(exc) from exc
    return await _web_preview_response(payload, container)


@router.get("/web-previews", response_model=WebPreviewListResponse)
async def list_web_previews(
    limit: int = Query(default=50, ge=1, le=200),
    container: AppContainer = Depends(get_container),
) -> WebPreviewListResponse:
    previews = await run_in_threadpool(
        container.web_preview_deploy_service.list_previews,
        limit=limit,
    )
    email_preflight = await run_in_threadpool(
        container.web_preview_invite_service.email_delivery_preflight,
    )
    return WebPreviewListResponse(
        previews=[
            WebPreviewResponse(**{**preview, "invite_email_delivery": email_preflight})
            for preview in previews
        ],
    )


@router.get("/web-previews/invite-email-preflight")
async def web_preview_invite_email_preflight(
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    return await run_in_threadpool(
        container.web_preview_invite_service.email_delivery_preflight,
    )


@router.get("/web-previews/{preview_id}", response_model=WebPreviewResponse)
async def get_web_preview(
    preview_id: str,
    container: AppContainer = Depends(get_container),
) -> WebPreviewResponse:
    preview = await run_in_threadpool(
        container.web_preview_deploy_service.get_preview,
        preview_id,
    )
    if preview is None:
        raise HTTPException(status_code=404, detail={"code": "web_preview_not_found"})
    return await _web_preview_response(preview, container)


@router.post("/web-previews/{preview_id}/disable", response_model=WebPreviewResponse)
async def disable_web_preview(
    preview_id: str,
    request: WebPreviewLifecycleRequest = Body(
        default_factory=WebPreviewLifecycleRequest,
    ),
    container: AppContainer = Depends(get_container),
) -> WebPreviewResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_deploy_service.disable_preview,
            WebPreviewLifecycleInput(
                preview_id=preview_id,
                reason=request.reason,
            ),
        )
    except WebPreviewError as exc:
        raise _web_preview_http_error(exc) from exc
    return await _web_preview_response(payload, container)


@router.post("/web-previews/{preview_id}/expire", response_model=WebPreviewResponse)
async def expire_web_preview(
    preview_id: str,
    request: WebPreviewLifecycleRequest = Body(
        default_factory=WebPreviewLifecycleRequest,
    ),
    container: AppContainer = Depends(get_container),
) -> WebPreviewResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_deploy_service.expire_preview,
            WebPreviewLifecycleInput(
                preview_id=preview_id,
                reason=request.reason,
            ),
        )
    except WebPreviewError as exc:
        raise _web_preview_http_error(exc) from exc
    return await _web_preview_response(payload, container)


@router.post("/web-previews/{preview_id}/extend", response_model=WebPreviewResponse)
async def extend_web_preview(
    preview_id: str,
    request: WebPreviewLifecycleRequest = Body(
        default_factory=WebPreviewLifecycleRequest,
    ),
    container: AppContainer = Depends(get_container),
) -> WebPreviewResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_deploy_service.extend_preview,
            WebPreviewLifecycleInput(
                preview_id=preview_id,
                ttl_seconds=request.ttl_seconds,
                reason=request.reason,
            ),
        )
    except WebPreviewError as exc:
        raise _web_preview_http_error(exc) from exc
    return await _web_preview_response(payload, container)


@router.post(
    "/web-previews/{preview_id}/invites",
    response_model=WebPreviewInviteResponse,
)
async def create_web_preview_invite(
    preview_id: str,
    request: WebPreviewInviteCreateRequest = Body(
        default_factory=WebPreviewInviteCreateRequest,
    ),
    container: AppContainer = Depends(get_container),
) -> WebPreviewInviteResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_invite_service.create_invite,
            WebPreviewInviteCreateInput(
                preview_id=preview_id,
                ttl_seconds=request.ttl_seconds,
                single_use=request.single_use,
                email=request.email,
                role=request.role,
            ),
        )
    except WebPreviewInviteError as exc:
        raise _web_preview_invite_http_error(exc) from exc
    return WebPreviewInviteResponse(**payload)


@router.post(
    "/web-previews/{preview_id}/invites/{invite_id}/resend",
    response_model=WebPreviewInviteResponse,
)
async def resend_web_preview_invite(
    preview_id: str,
    invite_id: str,
    request: WebPreviewInviteResendRequest = Body(
        default_factory=WebPreviewInviteResendRequest,
    ),
    container: AppContainer = Depends(get_container),
) -> WebPreviewInviteResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_invite_service.resend_invite,
            preview_id=preview_id,
            invite_id=invite_id,
            ttl_seconds=request.ttl_seconds,
        )
    except WebPreviewInviteError as exc:
        raise _web_preview_invite_http_error(exc) from exc
    return WebPreviewInviteResponse(**payload)


@router.post(
    "/web-previews/{preview_id}/invites/{invite_id}/expire",
    response_model=WebPreviewInviteResponse,
)
async def expire_web_preview_invite(
    preview_id: str,
    invite_id: str,
    container: AppContainer = Depends(get_container),
) -> WebPreviewInviteResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_invite_service.expire_invite,
            preview_id=preview_id,
            invite_id=invite_id,
        )
    except WebPreviewInviteError as exc:
        raise _web_preview_invite_http_error(exc) from exc
    return WebPreviewInviteResponse(**payload)


@router.get(
    "/web-previews/{preview_id}/invites",
    response_model=WebPreviewInviteListResponse,
)
async def list_web_preview_invites(
    preview_id: str,
    container: AppContainer = Depends(get_container),
) -> WebPreviewInviteListResponse:
    if (
        await run_in_threadpool(
            container.web_preview_deploy_service.get_preview,
            preview_id,
        )
        is None
    ):
        raise HTTPException(status_code=404, detail={"code": "web_preview_not_found"})
    invites = await run_in_threadpool(
        container.web_preview_invite_service.list_invites,
        preview_id,
    )
    return WebPreviewInviteListResponse(
        invites=[WebPreviewInviteResponse(**invite) for invite in invites],
    )


@router.delete(
    "/web-previews/{preview_id}/invites/{invite_id}",
    response_model=WebPreviewInviteResponse,
)
async def revoke_web_preview_invite(
    preview_id: str,
    invite_id: str,
    container: AppContainer = Depends(get_container),
) -> WebPreviewInviteResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_invite_service.revoke_invite,
            preview_id=preview_id,
            invite_id=invite_id,
        )
    except WebPreviewInviteError as exc:
        raise _web_preview_invite_http_error(exc) from exc
    return WebPreviewInviteResponse(**payload)


@router.post(
    "/web-previews/{preview_id}/invites/{invite_id}/sync",
    response_model=WebPreviewInviteResponse,
)
async def sync_web_preview_invite(
    preview_id: str,
    invite_id: str,
    container: AppContainer = Depends(get_container),
) -> WebPreviewInviteResponse:
    try:
        payload = await run_in_threadpool(
            container.web_preview_invite_service.sync_invite,
            preview_id=preview_id,
            invite_id=invite_id,
        )
    except WebPreviewInviteError as exc:
        raise _web_preview_invite_http_error(exc) from exc
    return WebPreviewInviteResponse(**payload)


@router.get("/project-documents", response_model=ProjectDocumentsResponse)
async def list_project_documents(
    workspace_path: str | None = Query(default=None),
    workspace_path_alias: str | None = Query(default=None, alias="workspacePath"),
    draft_id: str | None = Query(default=None),
    draft_id_alias: str | None = Query(default=None, alias="draftId"),
    job_id: str | None = Query(default=None),
    job_id_alias: str | None = Query(default=None, alias="jobId"),
    container: AppContainer = Depends(get_container),
) -> ProjectDocumentsResponse:
    try:
        payload = await run_in_threadpool(
            container.project_document_discovery_service.list_documents,
            workspace_path=workspace_path or workspace_path_alias,
            draft_id=draft_id or draft_id_alias,
            job_id=job_id or job_id_alias,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProjectDocumentsResponse(**payload)


@router.get(
    "/project-documents/charter",
    response_model=ProjectDocumentCharterResponse,
)
async def get_project_document_charter(
    workspace_path: str | None = Query(default=None),
    workspace_path_alias: str | None = Query(default=None, alias="workspacePath"),
    draft_id: str | None = Query(default=None),
    draft_id_alias: str | None = Query(default=None, alias="draftId"),
    job_id: str | None = Query(default=None),
    job_id_alias: str | None = Query(default=None, alias="jobId"),
    include_render_content: bool = Query(default=True),
    container: AppContainer = Depends(get_container),
) -> ProjectDocumentCharterResponse:
    try:
        payload = await run_in_threadpool(
            container.project_document_discovery_service.charter_detail,
            workspace_path=workspace_path or workspace_path_alias,
            draft_id=draft_id or draft_id_alias,
            job_id=job_id or job_id_alias,
            include_render_content=include_render_content,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProjectDocumentCharterResponse(**payload)


@router.post(
    "/project-documents/charter/validate",
    response_model=ProjectDocumentCharterValidationResponse,
)
async def validate_project_document_charter(
    request: ProjectDocumentCharterValidationRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectDocumentCharterValidationResponse:
    try:
        payload = await run_in_threadpool(
            container.project_document_discovery_service.validate_charter,
            workspace_path=request.workspace_path,
            draft_id=request.draft_id,
            job_id=request.job_id,
            client_export=request.client_export,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProjectDocumentCharterValidationResponse(**payload)


@router.post(
    "/project-documents/charter/render",
    response_model=ProjectDocumentCharterRenderResponse,
)
async def render_project_document_charter(
    request: ProjectDocumentCharterRenderRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectDocumentCharterRenderResponse:
    try:
        payload = await run_in_threadpool(
            container.project_document_discovery_service.render_charter,
            workspace_path=request.workspace_path,
            draft_id=request.draft_id,
            job_id=request.job_id,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProjectDocumentCharterRenderResponse(**payload)


@router.post(
    "/project-documents/charter/pdf",
    response_model=ProjectDocumentCharterPdfResponse,
)
async def generate_project_document_charter_pdf(
    request: ProjectDocumentCharterPdfRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectDocumentCharterPdfResponse:
    try:
        payload = await run_in_threadpool(
            container.project_document_discovery_service.generate_charter_pdf,
            workspace_path=request.workspace_path,
            draft_id=request.draft_id,
            job_id=request.job_id,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not payload.get("ok"):
        raise HTTPException(status_code=409, detail=payload)
    return ProjectDocumentCharterPdfResponse(**payload)


@router.get("/project-documents/charter/pdf/download")
async def download_project_document_charter_pdf(
    workspace_path: str | None = Query(default=None),
    workspace_path_alias: str | None = Query(default=None, alias="workspacePath"),
    draft_id: str | None = Query(default=None),
    draft_id_alias: str | None = Query(default=None, alias="draftId"),
    job_id: str | None = Query(default=None),
    job_id_alias: str | None = Query(default=None, alias="jobId"),
    container: AppContainer = Depends(get_container),
) -> FileResponse:
    try:
        path = await run_in_threadpool(
            container.project_document_discovery_service.current_charter_pdf_path,
            workspace_path=workspace_path or workspace_path_alias,
            draft_id=draft_id or draft_id_alias,
            job_id=job_id or job_id_alias,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ProjectDocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type="application/pdf", filename="acta-de-proyecto.pdf")


@router.post(
    "/project-documents/charter/release",
    response_model=ProjectDocumentCharterReleaseResponse,
)
async def release_project_document_charter(
    request: ProjectDocumentCharterReleaseRequest,
    container: AppContainer = Depends(get_container),
) -> ProjectDocumentCharterReleaseResponse:
    try:
        payload = await run_in_threadpool(
            container.project_document_discovery_service.release_charter,
            version=request.version,
            workspace_path=request.workspace_path,
            draft_id=request.draft_id,
            job_id=request.job_id,
            changed_fields=set(request.changed_fields),
            changelog_entry=request.changelog_entry,
            client_export=request.client_export,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not payload.get("ok"):
        raise HTTPException(status_code=409, detail=payload)
    return ProjectDocumentCharterReleaseResponse(**payload)


@router.get(
    "/project-documents/charter/releases",
    response_model=ProjectDocumentCharterReleasesResponse,
)
async def list_project_document_charter_releases(
    workspace_path: str | None = Query(default=None),
    workspace_path_alias: str | None = Query(default=None, alias="workspacePath"),
    draft_id: str | None = Query(default=None),
    draft_id_alias: str | None = Query(default=None, alias="draftId"),
    job_id: str | None = Query(default=None),
    job_id_alias: str | None = Query(default=None, alias="jobId"),
    container: AppContainer = Depends(get_container),
) -> ProjectDocumentCharterReleasesResponse:
    try:
        payload = await run_in_threadpool(
            container.project_document_discovery_service.list_charter_releases,
            workspace_path=workspace_path or workspace_path_alias,
            draft_id=draft_id or draft_id_alias,
            job_id=job_id or job_id_alias,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProjectDocumentCharterReleasesResponse(**payload)


@router.get(
    "/project-documents/charter/releases/{release_version}",
    response_model=ProjectDocumentCharterReleaseResponse,
)
async def get_project_document_charter_release(
    release_version: str,
    workspace_path: str | None = Query(default=None),
    workspace_path_alias: str | None = Query(default=None, alias="workspacePath"),
    draft_id: str | None = Query(default=None),
    draft_id_alias: str | None = Query(default=None, alias="draftId"),
    job_id: str | None = Query(default=None),
    job_id_alias: str | None = Query(default=None, alias="jobId"),
    include_render_content: bool = Query(default=False),
    container: AppContainer = Depends(get_container),
) -> ProjectDocumentCharterReleaseResponse:
    try:
        payload = await run_in_threadpool(
            container.project_document_discovery_service.read_charter_release,
            release_version,
            workspace_path=workspace_path or workspace_path_alias,
            draft_id=draft_id or draft_id_alias,
            job_id=job_id or job_id_alias,
            include_render_content=include_render_content,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ProjectDocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ProjectDocumentCharterReleaseResponse(**payload)


@router.get("/project-documents/charter/releases/{release_version}/pdf")
async def download_project_document_charter_release_pdf(
    release_version: str,
    workspace_path: str | None = Query(default=None),
    workspace_path_alias: str | None = Query(default=None, alias="workspacePath"),
    draft_id: str | None = Query(default=None),
    draft_id_alias: str | None = Query(default=None, alias="draftId"),
    job_id: str | None = Query(default=None),
    job_id_alias: str | None = Query(default=None, alias="jobId"),
    container: AppContainer = Depends(get_container),
) -> FileResponse:
    try:
        path = await run_in_threadpool(
            container.project_document_discovery_service.release_charter_pdf_path,
            release_version,
            workspace_path=workspace_path or workspace_path_alias,
            draft_id=draft_id or draft_id_alias,
            job_id=job_id or job_id_alias,
        )
    except ProjectDocumentWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ProjectDocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"acta-de-proyecto-{release_version}.pdf",
    )


@router.get("/sdd/projects", response_model=SddProjectsResponse)
async def list_sdd_projects(
    container: AppContainer = Depends(get_container),
) -> SddProjectsResponse:
    projects = await run_in_threadpool(container.sdd_project_service.list_projects)
    return SddProjectsResponse(
        default_workspace_path=container.settings.codex_workdir,
        projects=[_sdd_project_summary_response(project) for project in projects],
    )


@router.get("/sdd/project", response_model=SddProjectResponse)
async def get_sdd_project(
    workspace_path: str = Query(...),
    container: AppContainer = Depends(get_container),
) -> SddProjectResponse:
    try:
        project = await run_in_threadpool(
            container.sdd_project_service.get_project,
            workspace_path,
        )
    except SddWorkspacePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _sdd_project_response(project)


@router.get("/sdd/project/summary", response_model=SddProjectLazySummaryResponse)
async def get_sdd_project_summary(
    workspace_path: str = Query(...),
    container: AppContainer = Depends(get_container),
) -> SddProjectLazySummaryResponse:
    try:
        project = await run_in_threadpool(
            container.sdd_project_service.get_project_summary,
            workspace_path,
        )
    except SddWorkspacePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload = _sdd_project_response(project).model_dump()
    payload["kind"] = "codex.sddProjectSummary"
    return SddProjectLazySummaryResponse(**payload)


@router.get("/sdd/project/spec", response_model=SddProjectSpecResponse)
async def get_sdd_project_spec(
    workspace_path: str = Query(...),
    spec_id: str = Query(...),
    container: AppContainer = Depends(get_container),
) -> SddProjectSpecResponse:
    try:
        spec = await run_in_threadpool(
            container.sdd_project_service.get_spec,
            workspace_path,
            spec_id,
        )
    except SddWorkspacePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SddSpecNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return SddProjectSpecResponse(
        workspace_path=str(Path(workspace_path).expanduser()),
        spec=_sdd_spec_response(spec),
    )


@router.get("/sdd/project/diagrams", response_model=SddProjectDiagramsResponse)
async def get_sdd_project_diagrams(
    workspace_path: str = Query(...),
    container: AppContainer = Depends(get_container),
) -> SddProjectDiagramsResponse:
    try:
        diagrams = await run_in_threadpool(
            container.sdd_project_service.get_diagrams,
            workspace_path,
        )
    except SddWorkspacePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SddProjectDiagramsResponse(
        workspace_path=workspace_path,
        diagrams=[_sdd_diagram_response(diagram) for diagram in diagrams],
    )


@router.get("/sdd/project/diagrams/asset")
async def get_sdd_project_diagram_asset(
    workspace_path: str = Query(...),
    diagram_path: str = Query(...),
    container: AppContainer = Depends(get_container),
) -> Response:
    try:
        asset = await run_in_threadpool(
            container.sdd_project_service.get_diagram_asset,
            workspace_path,
            diagram_path,
        )
    except SddWorkspacePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SddProjectError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(
        content=asset.content,
        media_type=asset.content_type,
        headers={
            "ETag": asset.digest,
            "Last-Modified": asset.updated_at,
            "X-SDD-Diagram-Path": asset.path,
        },
    )


@router.post(
    "/sdd/project/diagrams/rendered-export",
    response_model=SddRenderedDiagramExportResponse,
)
async def persist_sdd_rendered_diagram_export(
    request: SddRenderedDiagramExportRequest,
    container: AppContainer = Depends(get_container),
) -> SddRenderedDiagramExportResponse:
    try:
        diagram = await run_in_threadpool(
            container.sdd_project_service.persist_rendered_diagram,
            SddRenderedDiagramExport(
                workspace_path=request.workspace_path,
                spec_id=request.spec_id,
                diagram_id=request.diagram_id,
                title=request.title,
                diagram_type=request.diagram_type,
                svg=request.svg,
                renderer=request.renderer,
                diagram_spec_id=request.diagram_spec_id,
            ),
        )
    except SddWorkspacePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SddSpecNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SddProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SddRenderedDiagramExportResponse(
        workspace_path=request.workspace_path,
        diagram=_sdd_diagram_response(diagram),
    )


@router.get("/sdd/doctor", response_model=SddDoctorResponse)
async def run_sdd_doctor(
    workspace_path: str = Query(...),
    strict: bool = Query(default=False),
    selected_artifact: str | None = Query(default=None),
    query: str = Query(default=""),
    container: AppContainer = Depends(get_container),
) -> SddDoctorResponse:
    try:
        workspace = Path(workspace_path).expanduser().resolve()
        await run_in_threadpool(
            container.sdd_project_service.get_project,
            str(workspace),
        )
    except SddWorkspacePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[3] / "scripts/codex_bridge_sdd_doctor.py"),
        "--workspace",
        str(workspace),
        "--projects-root",
        container.settings.projects_root,
        "--json",
    ]
    if strict:
        command.append("--strict")
    if selected_artifact:
        command.extend(["--selected-artifact", selected_artifact])
    if query:
        command.extend(["--query", query])
    result = await run_in_threadpool(
        subprocess.run,
        command,
        check=False,
        capture_output=True,
        text=True,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        detail = result.stderr.strip() or result.stdout.strip() or str(exc)
        raise HTTPException(status_code=500, detail=detail) from exc
    return SddDoctorResponse(**payload)


@router.get("/sdd/workbench/view", response_model=SddWorkbenchViewResponse)
async def get_sdd_workbench_view(
    workspace_path: str = Query(...),
    preset: str = Query("new-feature"),
    selected_artifact: str | None = Query(default=None),
    query: str = Query(default=""),
    auto_regenerate_indexes: bool = Query(default=True),
    allow_degraded: bool = Query(default=True),
    container: AppContainer = Depends(get_container),
) -> SddWorkbenchViewResponse:
    try:
        project = await run_in_threadpool(
            container.sdd_project_service.get_project,
            workspace_path,
        )
    except SddWorkspacePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    view = await run_in_threadpool(
        container.sdd_workbench_view_service.build_view,
        workspace=Path(project.workspace_path),
        project=project,
        preset=preset,
        selected_artifact=selected_artifact,
        query=query,
        auto_regenerate_indexes=auto_regenerate_indexes,
        allow_degraded=allow_degraded,
    )
    return SddWorkbenchViewResponse(**view.to_payload())


@router.get("/sdd/workbench/kanban", response_model=SddWorkbenchKanbanResponse)
async def get_sdd_workbench_kanban(
    workspace_path: str | None = Query(default=None),
    spec_id: str | None = Query(default=None),
    draft_id: str | None = Query(default=None),
    job_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> SddWorkbenchKanbanResponse:
    project: SddProject | None = None
    workspace: Path | None = None
    if workspace_path:
        try:
            project = await run_in_threadpool(
                container.sdd_project_service.get_project,
                workspace_path,
            )
            workspace = Path(project.workspace_path)
        except SddWorkspacePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if workspace is None and not (draft_id or job_id):
        raise HTTPException(
            status_code=400,
            detail="workspace_path, draft_id, or job_id is required.",
        )
    result = await run_in_threadpool(
        container.sdd_workbench_kanban_service.build_board,
        workspace=workspace,
        project=project,
        spec_id=spec_id,
        draft_id=draft_id,
        job_id=job_id,
    )
    return SddWorkbenchKanbanResponse(**result.payload)


@router.get(
    "/sdd/workbench/kanban/scopes",
    response_model=SddWorkbenchKanbanScopesResponse,
)
async def get_sdd_workbench_kanban_scopes(
    workspace_path: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> SddWorkbenchKanbanScopesResponse:
    project: SddProject | None = None
    workspace: Path | None = None
    if workspace_path:
        try:
            project = await run_in_threadpool(
                container.sdd_project_service.get_project,
                workspace_path,
            )
            workspace = Path(project.workspace_path)
        except SddWorkspacePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload = await run_in_threadpool(
        container.sdd_workbench_kanban_service.build_scopes,
        workspace=workspace,
        project=project,
    )
    return SddWorkbenchKanbanScopesResponse(**payload)


@router.post("/sdd/workbench/kanban/refresh", response_model=SddWorkbenchKanbanResponse)
async def refresh_sdd_workbench_kanban(
    workspace_path: str | None = Query(default=None),
    spec_id: str | None = Query(default=None),
    draft_id: str | None = Query(default=None),
    job_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> SddWorkbenchKanbanResponse:
    project: SddProject | None = None
    workspace: Path | None = None
    if workspace_path:
        try:
            project = await run_in_threadpool(
                container.sdd_project_service.get_project,
                workspace_path,
            )
            workspace = Path(project.workspace_path)
        except SddWorkspacePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if workspace is None and not (draft_id or job_id):
        raise HTTPException(
            status_code=400,
            detail="workspace_path, draft_id, or job_id is required.",
        )
    result = await run_in_threadpool(
        container.sdd_workbench_kanban_service.build_board,
        workspace=workspace,
        project=project,
        spec_id=spec_id,
        draft_id=draft_id,
        job_id=job_id,
        force_refresh=True,
    )
    return SddWorkbenchKanbanResponse(**result.payload)


@router.get(
    "/sdd/workbench/kanban/history",
    response_model=SddWorkbenchKanbanHistoryResponse,
)
async def get_sdd_workbench_kanban_history(
    workspace_path: str | None = Query(default=None),
    scope_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=80),
    container: AppContainer = Depends(get_container),
) -> SddWorkbenchKanbanHistoryResponse:
    workspace: Path | None = None
    if workspace_path:
        try:
            project = await run_in_threadpool(
                container.sdd_project_service.get_project_summary,
                workspace_path,
            )
            workspace = Path(project.workspace_path)
        except SddWorkspacePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload = await run_in_threadpool(
        container.sdd_workbench_kanban_service.history,
        workspace=workspace,
        scope_id=scope_id,
        limit=limit,
    )
    return SddWorkbenchKanbanHistoryResponse(**payload)


@router.get(
    "/sdd/workbench/kanban/history/{update_id}",
    response_model=SddWorkbenchKanbanHistoryItemResponse,
)
async def get_sdd_workbench_kanban_history_item(
    update_id: str,
    workspace_path: str | None = Query(default=None),
    scope_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> SddWorkbenchKanbanHistoryItemResponse:
    workspace: Path | None = None
    if workspace_path:
        try:
            project = await run_in_threadpool(
                container.sdd_project_service.get_project_summary,
                workspace_path,
            )
            workspace = Path(project.workspace_path)
        except SddWorkspacePathError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload = await run_in_threadpool(
        container.sdd_workbench_kanban_service.history_item,
        update_id=update_id,
        workspace=workspace,
        scope_id=scope_id,
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="Curator update not found.")
    return SddWorkbenchKanbanHistoryItemResponse(**payload)


@router.post("/sdd/specs/dry-run", response_model=SddSpecCreationDryRunResponse)
async def dry_run_sdd_spec_creation(
    request: SddSpecDryRunRequest,
    container: AppContainer = Depends(get_container),
) -> SddSpecCreationDryRunResponse:
    service = SddSpecCreationService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
    )
    plan = await run_in_threadpool(
        service.dry_run_new_spec,
        _spec_intake_validation_input(request),
        job_id=request.job_id,
    )
    return SddSpecCreationDryRunResponse(**plan.to_payload())


@router.post("/sdd/specs/apply", response_model=SddSpecApplyResponse)
async def apply_sdd_spec_creation(
    request: SddSpecDryRunRequest,
    container: AppContainer = Depends(get_container),
) -> SddSpecApplyResponse:
    service = SddSpecCreationService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
    )
    result = await run_in_threadpool(
        service.apply_new_spec,
        _spec_intake_validation_input(request),
        job_id=request.job_id,
    )
    return SddSpecApplyResponse(**result.to_payload())


@router.post(
    "/sdd/specs/edit/dry-run",
    response_model=SddSpecEditDryRunResponse,
)
async def dry_run_sdd_spec_edit(
    request: SddSpecDryRunRequest,
    container: AppContainer = Depends(get_container),
) -> SddSpecEditDryRunResponse:
    service = SddSpecEditService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
    )
    plan = await run_in_threadpool(
        service.dry_run_existing_spec_edit,
        _spec_intake_validation_input(request),
    )
    return SddSpecEditDryRunResponse(**plan.to_payload())


@router.post(
    "/sdd/specs/edit/apply",
    response_model=SddSpecEditApplyResponse,
)
async def apply_sdd_spec_edit(
    request: SddSpecDryRunRequest,
    container: AppContainer = Depends(get_container),
) -> SddSpecEditApplyResponse:
    service = SddSpecEditService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
        codex_job_service=container.sdd_codex_job_service,
    )
    result = await run_in_threadpool(
        service.apply_existing_spec_edit,
        _spec_intake_validation_input(request),
    )
    return SddSpecEditApplyResponse(**result.to_payload())


@router.get("/sdd/codex-jobs/{job_id}", response_model=SddCodexJobResponse)
async def get_sdd_codex_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> SddCodexJobResponse:
    job = await run_in_threadpool(container.sdd_codex_job_service.get_job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="SDD Codex job not found.")
    return SddCodexJobResponse(**job.to_payload())


@router.get(
    "/sdd/codex-jobs/{job_id}/activity",
    response_model=SddActivityResponse,
)
async def get_sdd_codex_job_activity(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> SddActivityResponse:
    job = await run_in_threadpool(container.sdd_codex_job_service.get_job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="SDD Codex job not found.")
    return SddActivityResponse(**job.to_payload()["activity"])


@router.post("/sdd/codex-jobs/{job_id}/run", response_model=SddCodexJobResponse)
async def run_sdd_codex_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> SddCodexJobResponse:
    try:
        job = await run_in_threadpool(container.sdd_codex_job_service.run_job, job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="SDD Codex job not found.") from exc
    return SddCodexJobResponse(**job.to_payload())


@router.post("/sdd/codex-jobs/{job_id}/cancel", response_model=SddCodexJobResponse)
async def cancel_sdd_codex_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> SddCodexJobResponse:
    try:
        job = await run_in_threadpool(
            container.sdd_codex_job_service.cancel_job,
            job_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="SDD Codex job not found.") from exc
    return SddCodexJobResponse(**job.to_payload())


@router.post(
    "/sdd/codex-jobs/{job_id}/retry",
    response_model=SddCodexJobRetryResponse,
)
async def retry_sdd_codex_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> SddCodexJobRetryResponse:
    try:
        result = await run_in_threadpool(
            container.sdd_codex_job_service.retry_job,
            job_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="SDD Codex job not found.") from exc
    return SddCodexJobRetryResponse(**result.to_payload())


@router.get(
    "/sdd/codex-jobs/{job_id}/review",
    response_model=SddCodexJobReviewResponse,
)
async def review_sdd_codex_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> SddCodexJobReviewResponse:
    try:
        review = await run_in_threadpool(
            container.sdd_codex_job_service.review_job,
            job_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="SDD Codex job not found.") from exc
    return SddCodexJobReviewResponse(**review.to_payload())


@router.post(
    "/sdd/codex-jobs/{job_id}/apply",
    response_model=SddCodexJobApplyResponse,
)
async def apply_sdd_codex_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> SddCodexJobApplyResponse:
    try:
        result = await run_in_threadpool(
            container.sdd_codex_job_service.apply_reviewed_job,
            job_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="SDD Codex job not found.") from exc
    return SddCodexJobApplyResponse(**result.to_payload())


@router.post(
    "/sdd/specs/intake/media",
    response_model=SddMediaUploadResponse,
)
async def upload_sdd_spec_intake_media(
    media: UploadFile = File(...),
    workspace_path: str = Form(...),
    kind: str = Form(default="image"),
    mime_type: str | None = Form(default=None),
    sha256: str | None = Form(default=None),
    duration_ms: int | None = Form(default=None),
    source_ref: str | None = Form(default=None),
    region: str | None = Form(default=None),
    container: AppContainer = Depends(get_container),
) -> SddMediaUploadResponse:
    content = await media.read()
    region_payload = _parse_region_form(region)
    service = SddMediaUploadService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
    )
    result = await run_in_threadpool(
        service.stage_media,
        workspace_path=workspace_path,
        kind=kind,
        filename=media.filename or "image.png",
        mime_type=mime_type or media.content_type,
        content=content,
        sha256=sha256,
        duration_ms=duration_ms,
        source_ref=source_ref,
        region=region_payload,
    )
    return SddMediaUploadResponse(**result.to_payload())


@router.post(
    "/sdd/specs/intake/media/delete",
    response_model=SddMediaLifecycleResponse,
)
async def delete_sdd_spec_intake_media(
    request: SddMediaDeleteRequest,
    container: AppContainer = Depends(get_container),
) -> SddMediaLifecycleResponse:
    service = SddMediaUploadService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
    )
    result = await run_in_threadpool(
        service.delete_staged_media,
        workspace_path=request.workspace_path,
        staged_path=request.staged_path,
    )
    return SddMediaLifecycleResponse(**result.to_payload())


@router.post(
    "/sdd/specs/intake/media/cleanup",
    response_model=SddMediaLifecycleResponse,
)
async def cleanup_sdd_spec_intake_media(
    request: SddMediaCleanupRequest,
    container: AppContainer = Depends(get_container),
) -> SddMediaLifecycleResponse:
    service = SddMediaUploadService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
    )
    result = await run_in_threadpool(
        service.cleanup_staged_media,
        workspace_path=request.workspace_path,
        dry_run=request.dry_run,
        older_than_hours=request.older_than_hours,
    )
    return SddMediaLifecycleResponse(**result.to_payload())


async def _feedback_items_for_sdd_capture(
    item_ids: list[str],
    *,
    container: AppContainer,
):
    items = []
    for item_id in item_ids:
        try:
            items.append(
                await run_in_threadpool(
                    container.feedback_queue_service.get_item,
                    item_id,
                    include_image=False,
                )
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail=f"Feedback item not found: {item_id}",
            ) from exc
    return tuple(items)


def _resolve_sdd_bridge_capture_target(
    request_target: object | None,
    feedback_items: tuple[object, ...],
) -> tuple[SpecTargetInput | None, list[str]]:
    embedded_targets = [
        _spec_target_from_payload(getattr(item, "spec_target", {}))
        for item in feedback_items
    ]
    embedded_targets = [
        target
        for target in embedded_targets
        if target is not None and target.mode != "none"
    ]
    unique_embedded = {_spec_target_key(target) for target in embedded_targets}
    if len(unique_embedded) > 1:
        return (
            None,
            [
                "spec_target_conflict: feedback items contain different embedded spec_target values"
            ],
        )

    embedded_target = embedded_targets[0] if embedded_targets else None
    explicit_target = (
        _spec_target_input(request_target) if request_target is not None else None
    )
    if explicit_target is None or explicit_target.mode == "none":
        return (embedded_target or explicit_target or SpecTargetInput(mode="none"), [])
    if embedded_target is not None and _spec_target_key(
        explicit_target
    ) != _spec_target_key(embedded_target):
        return (
            explicit_target,
            [
                "spec_target_conflict: request spec_target does not match embedded feedback spec_target"
            ],
        )
    return (explicit_target, [])


def _spec_target_from_payload(payload: object) -> SpecTargetInput | None:
    if not isinstance(payload, dict) or not payload:
        return None
    return SpecTargetInput(
        mode=str(payload.get("mode") or "none"),
        spec_id=(
            str(payload.get("spec_id") or payload.get("specId"))
            if payload.get("spec_id") or payload.get("specId")
            else None
        ),
        artifact=str(payload.get("artifact") or "auto"),
    )


def _spec_target_key(target: SpecTargetInput) -> tuple[str, str, str]:
    return (
        target.mode,
        target.spec_id or "",
        target.artifact or "auto",
    )


def _blocked_sdd_bridge_capture_payload(
    *,
    request: SddBridgeCaptureIntakeRequest,
    target: SpecTargetInput | None,
    errors: list[str],
) -> dict[str, object]:
    return {
        "kind": "codex.sddBridgeCaptureIntake",
        "version": 1,
        "status": "blocked",
        "workspace_path": request.workspace_path,
        "target_mode": (target.mode if target is not None else "unknown"),
        "feedback_item_ids": list(request.feedback_item_ids),
        "intake_items": [],
        "staged_media": [],
        "dry_run": None,
        "apply_result": None,
        "blocked": errors,
        "next_actions": ["Resolve spec_target conflicts before SDD intake."],
    }


@router.post(
    "/sdd/bridge-captures/dry-run",
    response_model=SddBridgeCaptureIntakeResponse,
)
async def dry_run_sdd_bridge_capture(
    request: SddBridgeCaptureIntakeRequest,
    container: AppContainer = Depends(get_container),
) -> SddBridgeCaptureIntakeResponse:
    feedback_items = await _feedback_items_for_sdd_capture(
        request.feedback_item_ids,
        container=container,
    )
    resolved_target, target_errors = _resolve_sdd_bridge_capture_target(
        request.spec_target,
        feedback_items,
    )
    if target_errors:
        return SddBridgeCaptureIntakeResponse(
            **_blocked_sdd_bridge_capture_payload(
                request=request,
                target=resolved_target,
                errors=target_errors,
            )
        )
    service = SddBridgeCaptureService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
        codex_job_service=container.sdd_codex_job_service,
    )
    result = await run_in_threadpool(
        service.dry_run_capture,
        workspace_path=request.workspace_path,
        spec_target=resolved_target or SpecTargetInput(mode="none"),
        feedback_items=feedback_items,
        artifact=None if request.artifact == "auto" else request.artifact,
        job_id=request.job_id,
    )
    return SddBridgeCaptureIntakeResponse(**result.to_payload())


@router.post(
    "/sdd/bridge-captures/apply",
    response_model=SddBridgeCaptureIntakeResponse,
)
async def apply_sdd_bridge_capture(
    request: SddBridgeCaptureIntakeRequest,
    container: AppContainer = Depends(get_container),
) -> SddBridgeCaptureIntakeResponse:
    feedback_items = await _feedback_items_for_sdd_capture(
        request.feedback_item_ids,
        container=container,
    )
    resolved_target, target_errors = _resolve_sdd_bridge_capture_target(
        request.spec_target,
        feedback_items,
    )
    if target_errors:
        return SddBridgeCaptureIntakeResponse(
            **_blocked_sdd_bridge_capture_payload(
                request=request,
                target=resolved_target,
                errors=target_errors,
            )
        )
    service = SddBridgeCaptureService(
        projects_root=container.settings.projects_root,
        workspace_aliases=container.settings.feedback_source_workspace_alias_map,
        codex_job_service=container.sdd_codex_job_service,
    )
    result = await run_in_threadpool(
        service.apply_capture,
        workspace_path=request.workspace_path,
        spec_target=resolved_target or SpecTargetInput(mode="none"),
        feedback_items=feedback_items,
        artifact=None if request.artifact == "auto" else request.artifact,
        job_id=request.job_id,
    )
    return SddBridgeCaptureIntakeResponse(**result.to_payload())


def _spec_intake_validation_input(
    request: SddSpecDryRunRequest,
) -> SpecIntakeValidationInput:
    return SpecIntakeValidationInput(
        workspace_path=request.workspace_path,
        spec_target=_spec_target_input(request.spec_target),
        intake_items=tuple(
            _spec_intake_item_input(item) for item in request.intake_items
        ),
        title_seed=request.title_seed,
        workbench_spec_target=_spec_target_input(request.workbench_spec_target)
        if request.workbench_spec_target is not None
        else None,
        bridge_spec_target=_spec_target_input(request.bridge_spec_target)
        if request.bridge_spec_target is not None
        else None,
    )


def _parse_region_form(region: str | None) -> dict[str, object] | None:
    if region is None or not region.strip():
        return None
    try:
        payload = json.loads(region)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=400, detail="Invalid crop region JSON."
        ) from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Crop region must be an object.")
    return payload


def _spec_target_input(target: object) -> SpecTargetInput:
    return SpecTargetInput(
        mode=getattr(target, "mode"),
        spec_id=getattr(target, "spec_id"),
        artifact=getattr(target, "artifact"),
    )


def _spec_intake_item_input(item: object) -> SpecIntakeMediaItemInput:
    region = getattr(item, "region", None)
    return SpecIntakeMediaItemInput(
        kind=getattr(item, "kind"),
        mime_type=getattr(item, "mime_type"),
        byte_size=getattr(item, "byte_size"),
        filename=getattr(item, "filename"),
        sha256=getattr(item, "sha256"),
        text=getattr(item, "text"),
        transcript=getattr(item, "transcript"),
        duration_ms=getattr(item, "duration_ms"),
        source_ref=getattr(item, "source_ref"),
        payload_ref=getattr(item, "payload_ref"),
        region=region.model_dump() if region is not None else None,
        image_count=getattr(item, "image_count"),
        frame_count=getattr(item, "frame_count"),
        audio_track_count=getattr(item, "audio_track_count"),
        timeline_ms=tuple(getattr(item, "timeline_ms")),
        references=tuple(getattr(item, "references")),
    )


def _sdd_file_response(file_value: SddFile | None) -> SddFileResponse | None:
    if file_value is None:
        return None
    return SddFileResponse(
        path=file_value.path,
        title=file_value.title,
        size_bytes=file_value.size_bytes,
        content=file_value.content,
        error=file_value.error,
    )


def _sdd_diagram_response(diagram: SddDiagram) -> SddDiagramResponse:
    return SddDiagramResponse(
        path=diagram.path,
        title=diagram.title,
        size_bytes=diagram.size_bytes,
        content=diagram.content,
        error=diagram.error,
        diagram_type=diagram.diagram_type,
        scope=diagram.scope,
        spec_id=diagram.spec_id,
        diagram_id=diagram.diagram_id,
        source_format=diagram.source_format,
        rendered_format=diagram.rendered_format,
        content_type=diagram.content_type,
        digest=diagram.digest,
        updated_at=diagram.updated_at,
        metadata_path=diagram.metadata_path,
        renderer=diagram.renderer,
    )


def _sdd_task_node_response(task: SddTaskNode) -> SddTaskNodeResponse:
    return SddTaskNodeResponse(
        id=task.id,
        title=task.title,
        number=task.number,
        status=task.status,
        description=task.description,
        file=_sdd_file_response(task.file),
        diagrams=[_sdd_diagram_response(diagram) for diagram in task.diagrams],
    )


def _sdd_plan_node_response(plan: SddPlanNode) -> SddPlanNodeResponse:
    return SddPlanNodeResponse(
        id=plan.id,
        title=plan.title,
        number=plan.number,
        status=plan.status,
        description=plan.description,
        file=_sdd_file_response(plan.file),
        diagrams=[_sdd_diagram_response(diagram) for diagram in plan.diagrams],
        tasks=[_sdd_task_node_response(task) for task in plan.tasks],
    )


def _sdd_spec_tree_response(tree: SddSpecTree | None) -> SddSpecTreeResponse | None:
    if tree is None:
        return None
    return SddSpecTreeResponse(
        file=_sdd_file_response(tree.file),
        diagrams=[_sdd_diagram_response(diagram) for diagram in tree.diagrams],
        plans=[_sdd_plan_node_response(plan) for plan in tree.plans],
        complete=tree.complete,
        missing=list(tree.missing),
    )


def _sdd_spec_response(spec: SddSpec) -> SddSpecResponse:
    metadata = spec.metadata
    tree_linked = spec.tree is not None and spec.tree.complete
    return SddSpecResponse(
        id=spec.id,
        title=spec.title,
        description=metadata.description,
        path=spec.path,
        lifecycle_status=metadata.lifecycle_status,
        traceability_status=(
            "incomplete"
            if (
                spec.missing
                or (not tree_linked and spec.spec is None)
                or (not tree_linked and spec.plan is None)
                or (not tree_linked and spec.tasks is None)
            )
            else "linked"
        ),
        created_at=metadata.created_at,
        updated_at=metadata.updated_at,
        generated_title=metadata.generated.title,
        generated_description=metadata.generated.description,
        user_pinned_title=metadata.generated.user_pinned_title,
        user_pinned_description=metadata.generated.user_pinned_description,
        task_total=metadata.tasks.total,
        task_completed=metadata.tasks.completed,
        task_pending=metadata.tasks.pending,
        last_run_state=metadata.last_run_state,
        metadata_status=metadata.metadata_status,
        metadata_warnings=list(metadata.metadata_warnings),
        metadata_stale_paths=list(metadata.metadata_stale_paths),
        spec=_sdd_file_response(spec.spec),
        plan=_sdd_file_response(spec.plan),
        tasks=_sdd_file_response(spec.tasks),
        spec_files=[
            file_response
            for file_value in spec.spec_files
            if (file_response := _sdd_file_response(file_value)) is not None
        ],
        plan_files=[
            file_response
            for file_value in spec.plan_files
            if (file_response := _sdd_file_response(file_value)) is not None
        ],
        task_files=[
            file_response
            for file_value in spec.task_files
            if (file_response := _sdd_file_response(file_value)) is not None
        ],
        slice_docs=[
            file_response
            for file_value in spec.slice_docs
            if (file_response := _sdd_file_response(file_value)) is not None
        ],
        diagrams=[_sdd_diagram_response(diagram) for diagram in spec.diagrams],
        tree=_sdd_spec_tree_response(spec.tree),
        missing=list(spec.missing),
    )


def _sdd_project_summary_response(
    project: SddProjectSummary,
) -> SddProjectSummaryResponse:
    return SddProjectSummaryResponse(
        workspace_name=project.workspace_name,
        workspace_path=project.workspace_path,
        has_manifest=project.has_manifest,
        has_constitution=project.has_constitution,
        spec_count=project.spec_count,
        diagram_count=project.diagram_count,
        missing_required=list(project.missing_required),
    )


def _sdd_project_response(
    project: SddProject,
) -> SddProjectResponse:
    return SddProjectResponse(
        workspace_name=project.workspace_name,
        workspace_path=project.workspace_path,
        required=project.required,
        manifest=_sdd_file_response(project.manifest),
        constitution=_sdd_file_response(project.constitution),
        architecture_diagrams=[
            _sdd_diagram_response(diagram) for diagram in project.architecture_diagrams
        ],
        specs=[_sdd_spec_response(spec) for spec in project.specs],
        missing_required=list(project.missing_required),
    )


@router.get("/maintenance/drain", response_model=BackendDrainStatusResponse)
async def get_backend_drain_status(
    service: MessageService = Depends(get_message_service),
) -> BackendDrainStatusResponse:
    status = await run_in_threadpool(service.backend_drain_status)
    return BackendDrainStatusResponse.from_domain(status)


@router.post("/maintenance/drain", response_model=BackendDrainStatusResponse)
async def set_backend_drain(
    payload: BackendDrainRequest,
    service: MessageService = Depends(get_message_service),
) -> BackendDrainStatusResponse:
    status = await run_in_threadpool(service.set_backend_drain, payload.requested)
    return BackendDrainStatusResponse.from_domain(status)


@router.get("/app-updates", response_model=AppUpdateRegistryResponse)
async def list_app_updates(
    container: AppContainer = Depends(get_container),
) -> AppUpdateRegistryResponse:
    return AppUpdateRegistryResponse(
        apps=[
            AppUpdateRegistryItemResponse(
                source_app=config.source_app,
                display_name=config.display_name,
                enabled=config.enabled,
                required_minimum_build=config.required_minimum_build,
                release_channel=config.release_channel,
                release_tag_pattern=config.release_tag_pattern,
                apk_asset_pattern=config.apk_asset_pattern,
                latest_asset_name=config.latest_asset_name,
                private_install=config.release_channel == "private-install",
                expected_package_id=config.expected_package_id,
                preview_url=config.preview_url,
                runtime_profile=config.runtime_profile,
                production_ready=config.production_ready,
                mock_or_demo=config.mock_or_demo,
                release_metadata=config.release_metadata or {},
                aliases=list(config.aliases),
            )
            for config in container.app_update_service.list_apps()
        ],
    )


@router.get("/installable-apps", response_model=InstallableAppsResponse)
async def list_installable_apps(
    request: Request,
    platform: str = "android",
    channel: str = "stable",
    container: AppContainer = Depends(get_container),
) -> InstallableAppsResponse:
    apps = []
    for config in await run_in_threadpool(container.app_update_service.list_apps):
        apps.append(
            await _installable_app_for_config(
                request=request,
                config=config,
                platform=platform,
                channel=channel,
                container=container,
            )
        )
    return InstallableAppsResponse(apps=apps)


@router.post(
    "/installable-apps",
    response_model=AppUpdateRegistryItemResponse,
    status_code=201,
)
async def register_installable_app(
    payload: InstallableAppRegistrationRequest,
    authorization: str | None = Header(default=None),
    x_bridge_registration_token: str | None = Header(default=None),
    container: AppContainer = Depends(get_container),
) -> AppUpdateRegistryItemResponse:
    _authorize_installable_app_registration(
        container=container,
        authorization=authorization,
        registration_token=x_bridge_registration_token,
    )
    try:
        config = await run_in_threadpool(
            container.app_update_service.register_app,
            source_app=payload.source_app,
            display_name=payload.display_name,
            repo=payload.repo,
            release_tag_pattern=payload.release_tag_pattern,
            apk_asset_pattern=payload.apk_asset_pattern,
            latest_asset_name=payload.latest_asset_name,
            required_minimum_build=payload.required_minimum_build,
            enabled=payload.enabled,
            release_channel=payload.release_channel,
            expected_package_id=payload.expected_package_id,
            verified_package_ids=payload.verified_package_ids,
            preview_url=payload.preview_url,
            runtime_profile=payload.runtime_profile,
            production_ready=payload.production_ready,
            mock_or_demo=payload.mock_or_demo,
            release_metadata=payload.release_metadata,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return AppUpdateRegistryItemResponse(
        source_app=config.source_app,
        display_name=config.display_name,
        enabled=config.enabled,
        required_minimum_build=config.required_minimum_build,
        release_channel=config.release_channel,
        release_tag_pattern=config.release_tag_pattern,
        apk_asset_pattern=config.apk_asset_pattern,
        latest_asset_name=config.latest_asset_name,
        private_install=config.release_channel == "private-install",
        expected_package_id=config.expected_package_id,
        preview_url=config.preview_url,
        runtime_profile=config.runtime_profile,
        production_ready=config.production_ready,
        mock_or_demo=config.mock_or_demo,
        release_metadata=config.release_metadata or {},
        aliases=list(config.aliases),
    )


@router.get(
    "/installable-apps/{source_app}",
    response_model=InstallableAppResponse,
)
async def get_installable_app(
    request: Request,
    source_app: str,
    platform: str = "android",
    channel: str = "stable",
    container: AppContainer = Depends(get_container),
) -> InstallableAppResponse:
    try:
        config = await run_in_threadpool(
            container.app_update_service.get_config,
            source_app,
        )
    except (UnknownAppError, AppDisabledError) as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "unknown_source_app",
                "sourceApp": source_app,
            },
        ) from exc
    return await _installable_app_for_config(
        request=request,
        config=config,
        platform=platform,
        channel=channel,
        container=container,
    )


@router.get("/app-updates/{source_app}", response_model=AppUpdateResponse)
async def get_app_update(
    request: Request,
    source_app: str,
    platform: str = "android",
    currentVersion: str | None = None,
    currentBuild: int | None = None,
    channel: str = "stable",
    container: AppContainer = Depends(get_container),
) -> AppUpdateResponse:
    try:
        result = await run_in_threadpool(
            container.app_update_service.check_update,
            source_app=source_app,
            platform=platform,
            current_version=currentVersion,
            current_build=currentBuild,
            channel=channel,
        )
    except UnknownAppError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "unknown_source_app",
                "sourceApp": source_app,
            },
        ) from exc
    except AppDisabledError:
        result = AppUpdateResult(
            source_app=source_app,
            display_name=None,
            platform=platform,
            current_version=currentVersion,
            current_build=currentBuild,
            latest_version=currentVersion,
            latest_build=currentBuild,
            release_tag=None,
            release_url=None,
            apk_url=None,
            apk_asset_name=None,
            sha256=None,
            size_bytes=None,
            release_notes=None,
            release_channel="stable",
            release_prerelease=False,
            private_install=False,
            package_id=None,
            required=False,
            available=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GitHubReleaseError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "github_unavailable",
                "message": "GitHub release metadata is unavailable.",
                "sourceApp": source_app,
            },
        ) from exc

    apk_url = None
    response_channel = result.release_channel or channel
    if result.available and result.release_tag and result.apk_asset_name:
        apk_url = _app_update_apk_proxy_url(
            request=request,
            container=container,
            source_app=result.source_app,
            release_tag=result.release_tag,
            asset_name=result.apk_asset_name,
            platform=platform,
            channel=response_channel,
            preview_url=_app_update_preview_url(container, result.source_app),
        )
    return _app_update_response(result, apk_url=apk_url)


@router.head("/app-updates/{source_app}/apk/{release_tag}/{asset_name}")
async def head_app_update_apk(
    source_app: str,
    release_tag: str,
    asset_name: str,
    platform: str = "android",
    channel: str = "stable",
    container: AppContainer = Depends(get_container),
) -> Response:
    try:
        _, asset = await run_in_threadpool(
            container.app_update_service.resolve_apk_asset,
            source_app=source_app,
            release_tag=release_tag,
            asset_name=asset_name,
            platform=platform,
            channel=channel,
        )
    except AppUpdateAssetNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "apk_asset_not_found",
                "sourceApp": source_app,
                "releaseTag": release_tag,
                "assetName": asset_name,
            },
        ) from exc
    except UnknownAppError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "unknown_source_app",
                "sourceApp": source_app,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AppDisabledError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "unknown_source_app",
                "sourceApp": source_app,
            },
        ) from exc

    return Response(
        media_type="application/vnd.android.package-archive",
        headers=_apk_download_headers(asset.name, content_length=asset.size),
    )


@router.get("/app-updates/{source_app}/apk/{release_tag}/{asset_name}")
async def download_app_update_apk(
    source_app: str,
    release_tag: str,
    asset_name: str,
    platform: str = "android",
    channel: str = "stable",
    container: AppContainer = Depends(get_container),
) -> Response:
    try:
        asset, stream = await run_in_threadpool(
            container.app_update_service.open_apk_asset_stream,
            source_app=source_app,
            release_tag=release_tag,
            asset_name=asset_name,
            platform=platform,
            channel=channel,
        )
        iterator = stream.iter_bytes()
        initial_chunks = await run_in_threadpool(_prime_apk_stream, iterator)
    except AppUpdateAssetNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "apk_asset_not_found",
                "sourceApp": source_app,
                "releaseTag": release_tag,
                "assetName": asset_name,
            },
        ) from exc
    except UnknownAppError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "unknown_source_app",
                "sourceApp": source_app,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AppDisabledError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "unknown_source_app",
                "sourceApp": source_app,
            },
        ) from exc
    except GitHubReleaseError as exc:
        if "stream" in locals():
            stream.close()
        raise HTTPException(
            status_code=502,
            detail={
                "code": "github_unavailable",
                "message": "GitHub release asset is unavailable.",
                "sourceApp": source_app,
            },
        ) from exc

    return StreamingResponse(
        _stream_apk_body(initial_chunks, iterator, stream),
        media_type="application/vnd.android.package-archive",
        headers=_apk_download_headers(
            asset.name,
            content_length=stream.content_length or asset.size,
        ),
    )


@router.post("/audio/speech")
async def synthesize_speech(
    payload: SpeechRequest,
    container: AppContainer = Depends(get_container),
) -> Response:
    try:
        speech_kwargs: dict[str, str] = {}
        if payload.voice:
            speech_kwargs["voice"] = payload.voice
        if payload.rate and isinstance(
            container.speech_synthesizer, EdgeSpeechSynthesizer
        ):
            speech_kwargs["rate"] = payload.rate
        result = await run_in_threadpool(
            lambda: container.speech_synthesizer.synthesize(
                payload.text, **speech_kwargs
            )
        )
    except SpeechSynthesisUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SpeechSynthesisError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return Response(
        content=result.audio_bytes,
        media_type=result.content_type,
        headers={"X-Response-Format": result.response_format},
    )


@router.get("/debug/persistence/integrity", response_model=PersistenceIntegrityResponse)
async def persistence_integrity(
    container: AppContainer = Depends(get_container),
) -> PersistenceIntegrityResponse:
    issues = await run_in_threadpool(
        container.message_service.validate_persistence_integrity,
    )
    return PersistenceIntegrityResponse(
        backend=container.settings.chat_store_backend,
        is_healthy=not issues,
        issues=[
            PersistenceIntegrityIssueResponse.from_domain(issue) for issue in issues
        ],
    )


async def not_an_agent(container: AppContainer) -> None:
    """Lo que sólo puede hacer Bruno: dar un permiso o hablarle a un rol. Un agente que lo intente por la terminal no pasa."""
    if await run_in_threadpool(agent_behind, CALLER.get(), str(agents_folder(container.settings))):
        raise HTTPException(status_code=403, detail="Eso lo decide Bruno desde su teléfono: un agente no puede darse permisos ni hablar en su nombre.")


async def not_an_agent_to_a_role(container: AppContainer, session_id: str | None) -> None:
    """Lo que se escribe en el chat de un rol vale como dicho por Bruno."""
    if session_id and container.settings.voice_mode_enabled and _voice_mode_service(container).is_role_chat(session_id):
        await not_an_agent(container)


async def only_bruno(container: AppContainer = Depends(get_container)) -> None:
    await not_an_agent(container)


@router.post("/message", response_model=MessageAcceptedResponse, status_code=202)
async def post_message(
    payload: MessageRequest,
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> MessageAcceptedResponse:
    await not_an_agent_to_a_role(container, payload.session_id)
    codex_options = await _validate_codex_options(
        payload.codex_options.to_domain()
        if payload.codex_options is not None
        else None,
        container=container,
    )
    if payload.session_id:
        try:
            container.dev_pipeline_service.validate_stage_session_execution(
                session_id=payload.session_id,
                workspace_path=payload.workspace_path,
                backend_url=container.settings.api_base_url,
            )
        except DevPipelineError as exc:
            _raise_dev_pipeline_error(exc)
    try:
        job = await run_in_threadpool(
            service.submit_message,
            payload.message,
            session_id=payload.session_id,
            workspace_path=payload.workspace_path,
            codex_options=codex_options,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return MessageAcceptedResponse.from_domain(job)


def _feedback_item_response(
    item,
    *,
    include_image: bool = False,
) -> FeedbackQueueItemResponse:
    return FeedbackQueueItemResponse.model_validate(
        item.to_dict(include_image=include_image)
    )


def _feedback_workflow_presets(
    service: MessageService,
) -> list[FeedbackWorkflowPresetResponse]:
    profiles = service.list_agent_profiles()
    presets: list[FeedbackWorkflowPresetResponse] = []
    for profile in profiles:
        configuration = profile.resolved_configuration().normalized()
        includes_reviewer = configuration.agents[AgentId.REVIEWER].enabled
        presets.append(
            FeedbackWorkflowPresetResponse(
                id=profile.id,
                name=profile.name,
                description=profile.description,
                target_mode=(
                    "generator_reviewer" if includes_reviewer else "generator_only"
                ),
                agent_profile_id=profile.id,
                includes_reviewer=includes_reviewer,
                default=profile.id == "default",
            )
        )
    return presets or list(_FALLBACK_FEEDBACK_WORKFLOW_PRESETS)


def _feedback_preset_by_id(
    preset_id: str,
    *,
    service: MessageService,
) -> FeedbackWorkflowPresetResponse | None:
    normalized_id = preset_id.strip()
    presets = _feedback_workflow_presets(service)
    matched_preset = next(
        (preset for preset in presets if preset.id == normalized_id),
        None,
    )
    if matched_preset is not None:
        return matched_preset
    fallback_preset = next(
        (
            preset
            for preset in _FALLBACK_FEEDBACK_WORKFLOW_PRESETS
            if preset.id == normalized_id
        ),
        None,
    )
    if fallback_preset is not None:
        return fallback_preset
    return None


def _normalize_feedback_workspace_key(value: str | None) -> str:
    raw_value = (value or "").strip().lower()
    if not raw_value:
        return ""
    parts = [part for part in _FEEDBACK_WORKSPACE_KEY_PATTERN.split(raw_value) if part]
    return "-".join(parts)


def _feedback_batch_workspace_path(
    payload: FeedbackBatchStartRequest,
    *,
    item_payloads: list[dict],
    container: AppContainer,
) -> str | None:
    return _feedback_workspace_path_for_source(
        source_app=payload.sourceApp,
        source_display_name=payload.sourceDisplayName,
        workspace_path=payload.workspace_path,
        item_payloads=item_payloads,
        container=container,
    )


def _feedback_batch_release_target(
    payload: FeedbackBatchStartRequest,
    *,
    item_payloads: list[dict],
    workspace_path: str | None,
    container: AppContainer,
) -> dict[str, Any]:
    raw_target = (
        payload.release_target if isinstance(payload.release_target, dict) else {}
    )
    source_app = _feedback_first_text(
        raw_target.get("sourceApp"),
        raw_target.get("source_app"),
        payload.sourceApp,
        *(item.get("sourceApp") for item in item_payloads),
        *(item.get("source_app") for item in item_payloads),
    )
    source_display_name = _feedback_first_text(
        raw_target.get("sourceDisplayName"),
        raw_target.get("source_display_name"),
        raw_target.get("workspaceLabel"),
        raw_target.get("workspace_label"),
        payload.sourceDisplayName,
        *(item.get("sourceDisplayName") for item in item_payloads),
        *(item.get("source_display_name") for item in item_payloads),
    )
    explicit_target_workspace = _feedback_first_text(
        raw_target.get("workspacePath"),
        raw_target.get("workspace_path"),
    )
    target_workspace_path = (
        _resolve_explicit_feedback_workspace_path(
            explicit_target_workspace,
            container=container,
        )
        if explicit_target_workspace
        else _feedback_workspace_path_for_source(
            source_app=source_app,
            source_display_name=source_display_name,
            workspace_path=None,
            item_payloads=item_payloads,
            container=container,
        )
    )
    if target_workspace_path is None and not source_app and workspace_path:
        target_workspace_path = workspace_path

    target: dict[str, Any] = {
        "kind": _feedback_first_text(raw_target.get("kind")) or "app",
    }
    if source_app:
        target["sourceApp"] = source_app
    if source_display_name:
        target["sourceDisplayName"] = source_display_name
        target["workspaceLabel"] = source_display_name
    elif source_app or target_workspace_path:
        target["workspaceLabel"] = _feedback_source_label(
            source_display_name=None,
            source_app=source_app,
            workspace_path=target_workspace_path,
        )
    if target_workspace_path:
        target["workspacePath"] = target_workspace_path
    return target


def _feedback_first_text(*values: object | None) -> str | None:
    for value in values:
        text = str(value or "").strip()
        if text and text.lower() != "unknown":
            return text
    return None


def _feedback_workspace_path_for_source(
    *,
    source_app: str | None,
    source_display_name: str | None,
    workspace_path: str | None,
    item_payloads: list[dict],
    container: AppContainer,
) -> str | None:
    explicit_workspace_path = (workspace_path or "").strip()
    if explicit_workspace_path:
        return _resolve_explicit_feedback_workspace_path(
            explicit_workspace_path,
            container=container,
        )

    candidates = [
        source_app,
        source_display_name,
    ]
    for item_payload in item_payloads:
        candidates.extend(
            [
                item_payload.get("sourceApp"),
                item_payload.get("source_app"),
                item_payload.get("sourceDisplayName"),
                item_payload.get("source_display_name"),
            ]
        )
    candidate_keys = {
        key
        for key in (
            _normalize_feedback_workspace_key(str(candidate))
            for candidate in candidates
            if candidate is not None
        )
        if key and key != "unknown"
    }
    if not candidate_keys:
        return None

    aliases = {
        _normalize_feedback_workspace_key(source_app): workspace_path
        for source_app, workspace_path in (
            container.settings.feedback_source_workspace_alias_map.items()
        )
    }
    # Product IDs do not have to equal workspace directory names. Keep this
    # mapping server-owned; consumers must not patch fetch to route a batch.
    registry = Path(__file__).parents[1] / "infrastructure/config/feedback_consumers.json"
    registered = json.loads(registry.read_text())["aliases"]
    for source, folder in registered.items():
        aliases.setdefault(_normalize_feedback_workspace_key(source), str(Path(container.settings.projects_root) / folder))
    for candidate_key in candidate_keys:
        configured_workspace_path = aliases.get(candidate_key)
        if configured_workspace_path:
            workspace_path = _known_feedback_workspace_path(
                configured_workspace_path,
                container=container,
            )
            if workspace_path:
                return workspace_path

    for workspace in container.message_service.list_workspaces():
        workspace_keys = {
            _normalize_feedback_workspace_key(workspace.name),
            _normalize_feedback_workspace_key(Path(workspace.path).name),
        }
        if candidate_keys & workspace_keys:
            return workspace.path

    return None


def _resolve_explicit_feedback_workspace_path(
    workspace_path: str,
    *,
    container: AppContainer,
) -> str:
    known_workspace_path = _known_feedback_workspace_path(
        workspace_path,
        container=container,
    )
    if known_workspace_path:
        return known_workspace_path

    try:
        candidate = Path(workspace_path).expanduser()
        if not candidate.is_absolute():
            candidate = Path(container.settings.projects_root).expanduser() / candidate
        resolved_workspace_path = str(candidate.resolve())
    except (OSError, RuntimeError):
        return workspace_path

    known_workspace_path = _known_feedback_workspace_path(
        resolved_workspace_path,
        container=container,
    )
    return known_workspace_path or workspace_path


def _known_feedback_workspace_path(
    workspace_path: str,
    *,
    container: AppContainer,
) -> str | None:
    workspaces = container.message_service.list_workspaces()
    for workspace in workspaces:
        if workspace.path == workspace_path:
            return workspace.path

    try:
        candidate = Path(workspace_path).expanduser()
        if not candidate.is_absolute():
            candidate = Path(container.settings.projects_root).expanduser() / candidate
        resolved = candidate.resolve()
    except (OSError, RuntimeError):
        return None

    for workspace in workspaces:
        try:
            if Path(workspace.path).resolve() == resolved:
                return workspace.path
        except (OSError, RuntimeError):
            continue
    return None


def _feedback_target_instruction(target_mode: str) -> str:
    if target_mode == "generator_only":
        return (
            "Generator only. Run the implementation generator for this feedback; "
            "do not run a reviewer unless the user asks later."
        )
    return (
        "Generator + Reviewer. Run the implementation generator for this "
        "feedback and then run the reviewer on the generator result."
    )


def _feedback_release_instruction(*, includes_reviewer: bool) -> str:
    if includes_reviewer:
        return (
            "\nRelease instruction: when the reviewer finishes and approves the "
            "implementation, publish the required release for the target app. "
            "Do not publish if review requests changes or validation fails. "
            "A release request does not expand existing environment permissions; "
            "verify authorization for the exact target and environment."
        )
    return (
        "\nRelease instruction: after implementation and validation complete, "
        "publish the required release for the target app. Do not publish if "
        "validation fails. A release request does not expand existing environment "
        "permissions; verify authorization for the exact target and environment."
    )


def _feedback_audio_note(item) -> str:
    if item.audio_mime_type or item.audio_duration_ms or item.audio_byte_length:
        return (
            "\nAudio attached: "
            f"{item.audio_mime_type or 'unknown type'}, "
            f"{item.audio_duration_ms or 0} ms, "
            f"{item.audio_byte_length or 0} bytes."
        )
    return ""


def _feedback_context_note(context_metadata: dict[str, Any] | None) -> str:
    if not context_metadata:
        return ""
    return f"\nScreen/context metadata: {context_metadata}"


_FEEDBACK_PROMPT_BINARY_KEYS = {
    "audiobase64",
    "audio_base64",
    "base64",
    "bytesbase64",
    "bytes_base64",
    "dataurl",
    "data_url",
    "screenshotpngbase64",
    "screenshot_png_base64",
}
_FEEDBACK_PROMPT_MAX_LIST_ITEMS = 50
_FEEDBACK_PROMPT_MAX_STRING_CHARS = 2000


def _feedback_prompt_safe_value(value: Any) -> Any:
    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for key, nested_value in value.items():
            key_text = str(key)
            normalized_key = key_text.replace("-", "_").lower()
            if normalized_key in _FEEDBACK_PROMPT_BINARY_KEYS:
                safe[key_text] = (
                    f"<omitted binary payload; "
                    f"{len(str(nested_value or ''))} encoded chars>"
                )
                continue
            safe[key_text] = _feedback_prompt_safe_value(nested_value)
        return safe
    if isinstance(value, list):
        safe_items = [
            _feedback_prompt_safe_value(item)
            for item in value[:_FEEDBACK_PROMPT_MAX_LIST_ITEMS]
        ]
        omitted_count = len(value) - len(safe_items)
        if omitted_count > 0:
            safe_items.append({"omittedItems": omitted_count})
        return safe_items
    if isinstance(value, str) and len(value) > _FEEDBACK_PROMPT_MAX_STRING_CHARS:
        return (
            value[:_FEEDBACK_PROMPT_MAX_STRING_CHARS]
            + f"... <truncated; {len(value)} chars total>"
        )
    return value


def _feedback_live_feedback_note(item) -> str:
    parts: list[str] = []
    if item.feedback_kind:
        parts.append(f"Feedback contract: {item.feedback_kind}")
    if item.image_capture:
        parts.append(
            "Image capture schema: "
            + json.dumps(
                _feedback_prompt_safe_value(item.image_capture),
                ensure_ascii=False,
                default=str,
            )
        )
    if item.guided_trace:
        parts.append(
            "Guided trace schema: "
            + json.dumps(
                _feedback_prompt_safe_value(item.guided_trace),
                ensure_ascii=False,
                default=str,
            )
        )
    if not parts:
        return ""
    return "\n" + "\n".join(parts)


async def _feedback_audio_prompt_note(
    item,
    *,
    container: AppContainer,
) -> str:
    audio_note = _feedback_audio_note(item)
    if not item.audio_file:
        return audio_note

    try:
        transcript = (
            await run_in_threadpool(
                container.audio_transcriber.transcribe,
                Path(item.audio_file),
                filename=Path(item.audio_file).name,
                content_type=item.audio_mime_type,
            )
        ).strip()
    except AudioTranscriptionUnavailableError:
        return f"{audio_note}\nAudio transcript unavailable; using audio metadata only."
    except AudioTranscriptionError as exc:
        return (
            f"{audio_note}\nAudio transcript failed: {exc}; using audio metadata only."
        )

    if not transcript:
        return (
            f"{audio_note}\nAudio transcript unavailable; "
            "transcriber returned empty text."
        )

    await run_in_threadpool(
        container.feedback_queue_service.set_audio_transcript,
        item.id,
        transcript,
    )
    item.audio_transcript = transcript
    return f"{audio_note}\nAudio transcript: {transcript}"


async def _feedback_batch_status_response(
    record,
    *,
    container: AppContainer,
) -> FeedbackBatchStatusResponse:
    job = None
    if record.job_id:
        job = await run_in_threadpool(container.message_service.get_job, record.job_id)

    status, status_detail = _feedback_batch_status_from_job(record, job)
    if status in {"completed", "failed"} and not (record.summary or "").strip():
        summary = _build_feedback_final_summary(
            record,
            job=job,
            status=status,
            status_detail=status_detail,
        )
        record = await run_in_threadpool(
            container.feedback_queue_service.set_batch_summary,
            record.id,
            summary,
        )
    if status in {"completed", "failed"} and not record.notification_created_at:
        record = await run_in_threadpool(
            container.feedback_queue_service.ensure_batch_notification,
            record.id,
        )
    summary = (record.summary or "").strip() or None
    notification_unread = bool(
        record.notification_created_at and not record.notification_read_at
    )
    resolution = {}
    if container.pipeline_quality_service is not None:
        resolution = await run_in_threadpool(
            container.pipeline_quality_service.feedback_resolution,
            source_app=record.source_app,
            item_ids=record.item_ids,
            workspace=record.workspace_path,
        )
    improvements = resolution.get("improvements", [])
    if improvements and status in {"completed", "failed"}:
        verified = sum(item["verified"] for item in improvements)
        labels = {
            "fulfilled": "comprobada en las pruebas",
            "partial": "parcial; falta completar",
            "not_fulfilled": "no corregida según la evidencia",
            "insufficient_evidence": "pendiente de comprobación",
        }
        lines = [f"Validación de mejoras: {verified}/{len(improvements)} comprobadas."]
        for index, item in enumerate(improvements, start=1):
            label = labels[item["verdict"]]
            lines.append(f"Mejora {index} ({item['item_id']}): {label}.")
        # Put the independent result first; a generator's 'done' must not obscure it.
        summary = "\n".join(lines) + ("\n\n" + summary if summary else "")
    return FeedbackBatchStatusResponse(
        batch_id=record.id,
        batchId=record.id,
        source_app=record.source_app,
        source_display_name=record.source_display_name,
        status=status,
        workflowStatus=status,
        status_detail=status_detail,
        workflow_preset_id=record.workflow_preset_id,
        workflowPresetId=record.workflow_preset_id,
        release_when_complete=record.release_when_complete,
        releaseWhenComplete=record.release_when_complete,
        item_count=record.item_count,
        itemCount=record.item_count,
        item_ids=record.item_ids,
        job_id=record.job_id,
        jobId=record.job_id,
        session_id=record.session_id,
        sessionId=record.session_id,
        run_id=job.run_id if job else None,
        runId=job.run_id if job else None,
        workspace_path=record.workspace_path,
        release_target=record.release_target,
        releaseTarget=record.release_target,
        quick_ask_id=record.quick_ask_id,
        quickAskId=record.quick_ask_id,
        job_status=job.status if job else None,
        summary=summary,
        finalSummary=summary,
        summary_generated_at=record.summary_generated_at,
        summary_line_count=_non_empty_line_count(summary),
        notification_created_at=record.notification_created_at,
        notification_read_at=record.notification_read_at,
        notification_unread=notification_unread,
        notificationUnread=notification_unread,
        created_at=record.created_at,
        submitted_at=record.submitted_at,
        resolution=resolution,
    )


def _feedback_batch_status_from_job(record, job: Job | None) -> tuple[str, str | None]:
    if record.job_id and job is None:
        return "failed", "Linked job was not found."
    if job is None:
        return _normalize_feedback_batch_status(record.status), None
    if job.status == JobStatus.PENDING:
        return "pending", job.latest_activity
    if job.status == JobStatus.RUNNING:
        return "running", job.latest_activity
    if job.status == JobStatus.COMPLETED:
        return "completed", job.latest_activity
    return "failed", job.error or job.latest_activity


def _normalize_feedback_batch_status(status: str) -> str:
    normalized = (status or "").strip().lower()
    if normalized in {"pending", "running", "review", "release", "completed", "failed"}:
        return normalized
    if normalized in {"submitted", "started"}:
        return "running"
    return "pending"


def _build_feedback_final_summary(
    record,
    *,
    job: Job | None,
    status: str,
    status_detail: str | None,
) -> str:
    result = "completed successfully" if status == "completed" else "failed"
    reviewer = (
        "Reviewer was requested by the selected workflow."
        if "reviewer" in record.workflow_preset_id
        else "Reviewer was not requested by the selected workflow."
    )
    release = (
        "Release was requested after validation."
        if record.release_when_complete
        else "Release was not requested for this batch."
    )
    validation = (
        "Validation details should be read from the completed Codex response."
        if job and job.response
        else "Validation details were not reported by a completed response."
    )
    failure = status_detail or (job.error if job else None) or "No failure detail."
    return "\n".join(
        [
            f"1. Request: process developer feedback batch {record.id}.",
            f"2. Source app: {record.source_app}.",
            f"3. Source display name: {record.source_display_name or 'not provided'}.",
            f"4. Screenshots/comments used: {record.item_count} item(s).",
            f"5. Feedback item ids: {', '.join(record.item_ids) or 'none recorded'}.",
            "6. Selected areas and bounds are recorded in the batch prompt.",
            f"7. Workflow preset: {record.workflow_preset_id}.",
            f"8. Reviewer: {reviewer}",
            f"9. Release: {release}",
            "10. Implementation: see the linked Codex job response for changed areas.",
            f"11. Validation: {validation}",
            f"12. Final result: workflow {result}.",
            f"13. Remaining risk or next step: {failure if status == 'failed' else 'review the app build before publishing.'}",
        ]
    )


def _quick_ask_implementation_comment(record) -> str:
    answer = (record.answer or "").strip()
    lines = [
        f"Act from quick ask {record.id}.",
        f"Question: {record.question}",
    ]
    if answer:
        lines.append(f"Prior quick ask answer: {answer}")
    return "\n".join(lines)


def _quick_ask_batch_context(record) -> str:
    answer = (record.answer or "").strip() or "not answered yet"
    return (
        "Quick ask provenance for this implementation batch:\n"
        f"- Quick ask id: {record.id}\n"
        f"- Original question: {record.question}\n"
        f"- Prior answer: {answer}\n"
        f"- Original selection bounds: {record.selection_bounds}\n"
        f"- Original screen/context metadata: {record.context_metadata}\n\n"
    )


def _non_empty_line_count(value: str | None) -> int:
    return len([line for line in (value or "").splitlines() if line.strip()])


def _validate_feedback_base64(value: str, *, field_name: str, item_index: int) -> None:
    try:
        base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Feedback batch item {item_index} has invalid {field_name}.",
        ) from exc


def _feedback_image_value(payload: dict[str, Any], *keys: str) -> str:
    current: Any = payload
    for key in keys:
        if not isinstance(current, dict):
            return ""
        current = current.get(key)
    return str(current or "").strip()


def _feedback_trace_frame_image(payload: dict[str, Any]) -> str:
    trace = payload.get("guidedTrace") or payload.get("guided_trace") or {}
    if not isinstance(trace, dict):
        return ""
    frames = trace.get("frames") or []
    if not isinstance(frames, list):
        return ""
    for frame in reversed(frames):
        if not isinstance(frame, dict):
            continue
        screenshot = str(
            frame.get("screenshotPngBase64") or frame.get("screenshot_png_base64") or ""
        ).strip()
        if screenshot:
            return screenshot
    return ""


def _ensure_feedback_batch_image(payload: dict[str, Any], *, item_index: int) -> None:
    screenshot = str(
        payload.get("screenshotPngBase64") or payload.get("screenshot_png_base64") or ""
    ).strip()
    if screenshot:
        _validate_feedback_base64(
            screenshot,
            field_name="screenshotPngBase64",
            item_index=item_index,
        )
        payload["screenshotPngBase64"] = screenshot
        return

    derived_screenshot = (
        _feedback_image_value(payload, "imageCapture", "screenshotPngBase64")
        or _feedback_image_value(payload, "image_capture", "screenshot_png_base64")
        or _feedback_image_value(
            payload,
            "imageCapture",
            "screenshot",
            "screenshotPngBase64",
        )
        or _feedback_image_value(
            payload,
            "image_capture",
            "screenshot",
            "screenshot_png_base64",
        )
        or _feedback_trace_frame_image(payload)
    )
    if derived_screenshot:
        _validate_feedback_base64(
            derived_screenshot,
            field_name="derived screenshot",
            item_index=item_index,
        )
        payload["screenshotPngBase64"] = derived_screenshot
        payload.setdefault("screenshotMimeType", "image/png")
        return

    payload["screenshotPngBase64"] = _TRANSPARENT_PNG_BASE64
    payload.setdefault("screenshotMimeType", "image/png")


@router.get(
    "/feedback-workflow-presets",
    response_model=FeedbackWorkflowPresetsResponse,
)
async def list_feedback_workflow_presets(
    service: MessageService = Depends(get_message_service),
) -> FeedbackWorkflowPresetsResponse:
    presets = _feedback_workflow_presets(service)
    default_preset = next(
        (preset for preset in presets if preset.default),
        presets[0],
    )
    return FeedbackWorkflowPresetsResponse(
        default_preset_id=default_preset.id,
        presets=presets,
    )


@router.get("/feedback-queue", response_model=list[FeedbackQueueItemResponse])
async def list_feedback_queue(
    include_images: bool = False,
    container: AppContainer = Depends(get_container),
) -> list[FeedbackQueueItemResponse]:
    items = await run_in_threadpool(
        container.feedback_queue_service.list_items,
        include_images=include_images,
    )
    return [
        _feedback_item_response(item, include_image=include_images) for item in items
    ]


@router.post(
    "/feedback-queue",
    response_model=FeedbackQueueItemResponse,
    status_code=201,
)
async def create_feedback_queue_item(
    payload: FeedbackQueueItemRequest,
    container: AppContainer = Depends(get_container),
) -> FeedbackQueueItemResponse:
    try:
        item = await run_in_threadpool(
            container.feedback_queue_service.create_item,
            payload.model_dump(by_alias=False, exclude_none=True),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _feedback_item_response(item, include_image=True)


@router.delete("/feedback-queue/{item_id}", status_code=204)
async def delete_feedback_queue_item(
    item_id: str,
    container: AppContainer = Depends(get_container),
) -> Response:
    try:
        await run_in_threadpool(container.feedback_queue_service.delete_item, item_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Feedback item not found.") from exc
    return Response(status_code=204)


@router.delete("/feedback-queue", status_code=204)
async def clear_feedback_queue(
    container: AppContainer = Depends(get_container),
) -> Response:
    await run_in_threadpool(container.feedback_queue_service.clear)
    return Response(status_code=204)


@router.post(
    "/feedback-queue/{item_id}/start-session",
    response_model=ImageMessageAcceptedResponse,
    status_code=202,
)
async def start_feedback_queue_session(
    item_id: str,
    payload: FeedbackQueueStartRequest,
    container: AppContainer = Depends(get_container),
) -> ImageMessageAcceptedResponse:
    try:
        item = await run_in_threadpool(
            container.feedback_queue_service.get_item,
            item_id,
            include_image=False,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Feedback item not found.") from exc

    if item.screenshot_file is None:
        raise HTTPException(status_code=422, detail="Feedback item has no screenshot.")
    source_image_path = Path(item.screenshot_file)
    if not source_image_path.exists():
        raise HTTPException(status_code=422, detail="Feedback screenshot is missing.")
    with NamedTemporaryFile(delete=False, suffix=".png") as temp_image:
        temp_image.write(source_image_path.read_bytes())
        temp_image_path = Path(temp_image.name)

    codex_options = await _validate_codex_options(
        payload.codex_options.to_domain()
        if payload.codex_options is not None
        else None,
        container=container,
    )
    audio_note = _feedback_audio_note(item)
    target_instruction = _feedback_target_instruction(payload.target_mode)
    source_label = _feedback_source_label(
        source_display_name=item.source_display_name,
        source_app=item.source_app,
        workspace_path=payload.workspace_path,
    )
    message = payload.message or (
        f"Use this {source_label} feedback screenshot and note to make "
        "the requested UI/app change.\n\n"
        f"Run target: {target_instruction}\n"
        f"Feedback: {item.comment}\n"
        f"Selection bounds: {item.selection_bounds}"
        f"{_feedback_context_note(item.context_metadata)}"
        f"{_feedback_live_feedback_note(item)}"
        f"{audio_note}"
    )
    should_cleanup_temp_image = True
    try:
        submission = await run_in_threadpool(
            container.message_service.submit_image_message,
            str(temp_image_path),
            filename=f"{item.id}.png",
            content_type=item.screenshot_mime_type,
            message=message,
            session_id=payload.session_id,
            workspace_path=payload.workspace_path,
            codex_options=codex_options,
        )
        should_cleanup_temp_image = False
        await run_in_threadpool(
            container.feedback_queue_service.mark_submitted, item_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    finally:
        if should_cleanup_temp_image:
            temp_image_path.unlink(missing_ok=True)

    return ImageMessageAcceptedResponse.from_domain(
        submission.job,
        attached_image_name=submission.attached_image_name,
    )


@router.post(
    "/feedback-batches/start-session",
    response_model=MessageAcceptedResponse,
    status_code=202,
)
async def start_feedback_batch_session(
    payload: FeedbackBatchStartRequest,
    container: AppContainer = Depends(get_container),
) -> MessageAcceptedResponse:
    if payload.execution_mode == "backlog":
        from backend.app.api.work_routes import enqueue_feedback
        return await enqueue_feedback(payload, container)
    ledger = FeedbackSubmissions(Path(container.settings.feedback_queue_path).with_suffix(".submissions.sqlite3"))
    try:
        reservation = await run_in_threadpool(ledger.reserve, payload.model_dump(mode="json", exclude_none=True))
    except SubmissionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if reservation["state"] == "accepted":
        return MessageAcceptedResponse.model_validate(reservation["receipt"])
    if reservation["state"] != "new":
        raise HTTPException(status_code=409, detail={"code": "feedback_submission_uncertain", "batchId": reservation["id"], "statusPath": f"/feedback-submissions/{reservation['id']}"})
    try:
        result = await _start_feedback_batch_session(payload, container)
    except BaseException:
        await run_in_threadpool(ledger.finish, reservation["id"], reservation["owner"], None)
        raise
    await run_in_threadpool(ledger.finish, reservation["id"], reservation["owner"], result.model_dump(mode="json"))
    return result


@router.get("/feedback-contract")
async def feedback_contract():
    return {
        "kind": "codex.feedbackContract", "version": 1,
        "supportedBatchVersions": [1, 3], "canonicalBatchVersion": 3,
        "submissionPath": "/feedback-batches/start-session",
        "idempotentSubmissions": True,
        "submissionStatusPath": "/feedback-submissions/{batchId}",
        "releaseRequestExpandsAuthority": False,
        "supportedExecutionModes": ["execute", "backlog"],
        "backlogReceiptField": "backlogId",
    }


@router.get("/feedback-submissions/{batch_id}")
async def feedback_submission_status(batch_id: str, container: AppContainer = Depends(get_container)):
    ledger = FeedbackSubmissions(Path(container.settings.feedback_queue_path).with_suffix(".submissions.sqlite3"))
    result = await run_in_threadpool(ledger.status, batch_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Feedback submission not found")
    return result


async def _start_feedback_batch_session(
    payload: FeedbackBatchStartRequest,
    container: AppContainer,
) -> MessageAcceptedResponse:
    quick_ask_record = None
    if payload.quick_ask_id:
        try:
            quick_ask_record = await run_in_threadpool(
                container.feedback_queue_service.get_quick_ask,
                payload.quick_ask_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Quick ask not found.") from exc
    quick_ask_item_payload = None
    if quick_ask_record is not None and not payload.items:
        screenshot_base64 = _quick_ask_screenshot_base64(quick_ask_record)
        if not screenshot_base64:
            raise HTTPException(
                status_code=422,
                detail="Quick ask screenshot is missing.",
            )
        quick_ask_item_payload = {
            "id": f"{quick_ask_record.id}-implementation",
            "sourceApp": quick_ask_record.source_app,
            "sourceDisplayName": quick_ask_record.source_display_name,
            "comment": _quick_ask_implementation_comment(quick_ask_record),
            "screenshotMimeType": quick_ask_record.screenshot_mime_type,
            "screenshotPngBase64": screenshot_base64,
            "selectionPoints": quick_ask_record.selection_points,
            "selectionBounds": quick_ask_record.selection_bounds,
            "contextMetadata": quick_ask_record.context_metadata,
        }
    if not payload.items:
        if quick_ask_item_payload is None:
            raise HTTPException(status_code=422, detail="Feedback batch has no items.")
    preset = _feedback_preset_by_id(
        payload.workflow_preset_id,
        service=container.message_service,
    )
    if preset is None:
        raise HTTPException(status_code=422, detail="Unknown feedback workflow preset.")

    item_payloads = []
    raw_item_payloads = (
        [quick_ask_item_payload]
        if quick_ask_item_payload is not None
        else [
            item.model_dump(by_alias=False, exclude_none=True) for item in payload.items
        ]
    )
    for index, item_payload in enumerate(raw_item_payloads, start=1):
        _ensure_feedback_batch_image(item_payload, item_index=index)
        if str(item_payload.get("audioBase64") or "").strip():
            _validate_feedback_base64(
                str(item_payload["audioBase64"]),
                field_name="audioBase64",
                item_index=index,
            )
        source_app = str(item_payload.get("sourceApp") or "").strip().lower()
        if not source_app or source_app == "unknown":
            item_payload["sourceApp"] = payload.sourceApp
        if (
            not str(item_payload.get("sourceDisplayName") or "").strip()
            and payload.sourceDisplayName
        ):
            item_payload["sourceDisplayName"] = payload.sourceDisplayName
        item_payloads.append(item_payload)
    workspace_path = _feedback_batch_workspace_path(
        payload,
        item_payloads=item_payloads,
        container=container,
    )
    release_target = _feedback_batch_release_target(
        payload,
        item_payloads=item_payloads,
        workspace_path=workspace_path,
        container=container,
    )

    stored_items = []
    try:
        for item_payload in item_payloads:
            stored_items.append(
                await run_in_threadpool(
                    container.feedback_queue_service.create_item,
                    item_payload,
                )
            )
    except ValueError as exc:
        for item in stored_items:
            await run_in_threadpool(
                container.feedback_queue_service.delete_item, item.id
            )
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    temp_image_paths: list[Path] = []
    attachments: list[AttachmentInput] = []
    try:
        for index, item in enumerate(stored_items, start=1):
            if item.screenshot_file is None:
                raise HTTPException(
                    status_code=422,
                    detail="Feedback item has no screenshot.",
                )
            source_image_path = Path(item.screenshot_file)
            if not source_image_path.exists():
                raise HTTPException(
                    status_code=422,
                    detail="Feedback screenshot is missing.",
                )
            suffix = _IMAGE_CONTENT_TYPE_SUFFIXES.get(item.screenshot_mime_type, ".png")
            with NamedTemporaryFile(delete=False, suffix=suffix) as temp_image:
                temp_image.write(source_image_path.read_bytes())
                temp_image_path = Path(temp_image.name)
            temp_image_paths.append(temp_image_path)
            attachments.append(
                AttachmentInput(
                    path=str(temp_image_path),
                    filename=f"{index:02d}-{item.id}{suffix}",
                    content_type=item.screenshot_mime_type,
                )
            )
    except HTTPException:
        for temp_image_path in temp_image_paths:
            temp_image_path.unlink(missing_ok=True)
        for item in stored_items:
            await run_in_threadpool(
                container.feedback_queue_service.delete_item, item.id
            )
        raise

    should_keep_stored_items = False
    should_cleanup_temp_images = True
    try:
        codex_options = await _validate_codex_options(
            payload.codex_options.to_domain()
            if payload.codex_options is not None
            else None,
            container=container,
        )
        first_item = stored_items[0]
        source_label = _feedback_source_label(
            source_display_name=payload.sourceDisplayName
            or first_item.source_display_name,
            source_app=payload.sourceApp or first_item.source_app,
            workspace_path=workspace_path,
        )
        target_session_id = payload.session_id
        if target_session_id is None and preset.agent_profile_id:
            try:
                session = await run_in_threadpool(
                    container.message_service.create_session,
                    title=f"{source_label} feedback",
                    workspace_path=workspace_path,
                    agent_profile_id=preset.agent_profile_id,
                    title_is_placeholder=False,
                )
            except ValueError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            target_session_id = session.id
        item_sections = []
        for index, item in enumerate(stored_items, start=1):
            audio_note = await _feedback_audio_prompt_note(item, container=container)
            item_sections.append(
                f"Item {index} ({item.id}):\n"
                f"Feedback: {item.comment}\n"
                f"Selection bounds: {item.selection_bounds}"
                f"{_feedback_context_note(item.context_metadata)}"
                f"{_feedback_live_feedback_note(item)}"
                f"{audio_note}"
            )
        release_note = (
            _feedback_release_instruction(includes_reviewer=preset.includes_reviewer)
            if payload.release_when_complete
            else ""
        )
        release_target_note = _feedback_release_target_note(release_target)
        quick_ask_context = (
            _quick_ask_batch_context(quick_ask_record)
            if quick_ask_record is not None
            else ""
        )
        message = payload.message or (
            f"Use these {source_label} feedback screenshots and notes as one "
            "batch to make the requested UI/app changes.\n\n"
            f"Run target: {_feedback_target_instruction(preset.target_mode)}\n"
            f"Workflow preset: {preset.name}\n"
            f"Batch size: {len(stored_items)} feedback items.\n\n"
            f"{release_target_note}"
            f"{quick_ask_context}" + "\n\n".join(item_sections) + release_note
        )
        if (
            container.pipeline_quality_service is not None
            and container.settings.bridge_environment == "dev"
            and workspace_path
        ):
            await run_in_threadpool(
                container.pipeline_quality_service.capture_feedback,
                workspace=workspace_path,
                source_app=payload.sourceApp or first_item.source_app,
                items=[
                    {
                        "id": item.id,
                        "comment": item.comment,
                        "audio_transcript": item.audio_transcript,
                        "context_metadata": item.context_metadata,
                        "has_image": bool(item.screenshot_file),
                        "has_audio": bool(item.audio_file),
                    }
                    for item in stored_items
                ],
            )
            context = await run_in_threadpool(
                container.pipeline_quality_service.feedback_validation_context,
                workspace_path,
            )
            if context:
                message += "\n\n" + context
        job = await run_in_threadpool(
            container.message_service.submit_attachment_message,
            attachments,
            message=message,
            session_id=target_session_id,
            workspace_path=workspace_path,
            codex_options=codex_options,
        )
        should_cleanup_temp_images = False
        for item in stored_items:
            await run_in_threadpool(
                container.feedback_queue_service.mark_submitted,
                item.id,
            )
        batch_record = await run_in_threadpool(
            container.feedback_queue_service.create_batch_record,
            batch_id=payload.batch_id,
            source_app=payload.sourceApp or first_item.source_app,
            source_display_name=payload.sourceDisplayName
            or first_item.source_display_name,
            workflow_preset_id=payload.workflow_preset_id,
            release_when_complete=payload.release_when_complete,
            items=stored_items,
            job_id=job.id,
            session_id=job.session_id,
            workspace_path=workspace_path,
            release_target=release_target,
            message=message,
            quick_ask_id=payload.quick_ask_id,
        )
        should_keep_stored_items = True
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    finally:
        if should_cleanup_temp_images:
            for temp_image_path in temp_image_paths:
                temp_image_path.unlink(missing_ok=True)
        if not should_keep_stored_items:
            for item in stored_items:
                await run_in_threadpool(
                    container.feedback_queue_service.delete_item,
                    item.id,
                )

    return MessageAcceptedResponse.from_domain(
        job,
        feedback_batch_id=batch_record.id,
        source_app=batch_record.source_app,
    )


@router.get(
    "/feedback-batches",
    response_model=list[FeedbackBatchStatusResponse],
)
async def list_feedback_batches(
    source_app: str | None = Query(default=None, alias="sourceApp"),
    container: AppContainer = Depends(get_container),
) -> list[FeedbackBatchStatusResponse]:
    records = await run_in_threadpool(
        container.feedback_queue_service.list_batches,
        source_app=source_app,
    )
    return [
        await _feedback_batch_status_response(record, container=container)
        for record in records
    ]


@router.get(
    "/feedback-batches/{batch_id}",
    response_model=FeedbackBatchStatusResponse,
)
async def get_feedback_batch_status(
    batch_id: str,
    container: AppContainer = Depends(get_container),
) -> FeedbackBatchStatusResponse:
    try:
        record = await run_in_threadpool(
            container.feedback_queue_service.get_batch,
            batch_id,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail="Feedback batch not found."
        ) from exc

    return await _feedback_batch_status_response(record, container=container)


@router.patch(
    "/feedback-batches/{batch_id}/notification",
    response_model=FeedbackBatchStatusResponse,
)
async def update_feedback_batch_notification(
    batch_id: str,
    read: bool = True,
    container: AppContainer = Depends(get_container),
) -> FeedbackBatchStatusResponse:
    try:
        record = await run_in_threadpool(
            container.feedback_queue_service.mark_batch_notification_read,
            batch_id,
            read=read,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail="Feedback batch not found."
        ) from exc

    return await _feedback_batch_status_response(record, container=container)


@router.post(
    "/feedback-quick-asks/ask",
    response_model=FeedbackQuickAskAcceptedResponse,
    status_code=202,
)
async def ask_feedback_quick_question(
    payload: FeedbackQuickAskRequest,
    container: AppContainer = Depends(get_container),
) -> FeedbackQuickAskAcceptedResponse:
    _validate_feedback_base64(
        payload.screenshotPngBase64,
        field_name="screenshotPngBase64",
        item_index=1,
    )
    workspace_path = _feedback_workspace_path_for_source(
        source_app=payload.sourceApp,
        source_display_name=payload.sourceDisplayName,
        workspace_path=payload.workspace_path,
        item_payloads=[],
        container=container,
    )
    source_label = _feedback_source_label(
        source_display_name=payload.sourceDisplayName,
        source_app=payload.sourceApp,
        workspace_path=workspace_path,
    )
    message = _feedback_quick_ask_prompt(
        source_label=source_label,
        question=payload.question,
        selection_bounds=payload.selectionBounds,
        context_metadata=payload.contextMetadata,
    )
    suffix = _IMAGE_CONTENT_TYPE_SUFFIXES.get(payload.screenshotMimeType, ".png")
    temp_image_path: Path | None = None
    should_cleanup_temp_image = True
    try:
        with NamedTemporaryFile(delete=False, suffix=suffix) as temp_image:
            temp_image.write(base64.b64decode(payload.screenshotPngBase64))
            temp_image_path = Path(temp_image.name)
        codex_options = await _validate_codex_options(
            payload.codex_options.to_domain()
            if payload.codex_options is not None
            else None,
            container=container,
        )
        job = await run_in_threadpool(
            container.message_service.submit_attachment_message,
            [
                AttachmentInput(
                    path=str(temp_image_path),
                    filename=f"quick-ask{suffix}",
                    content_type=payload.screenshotMimeType,
                )
            ],
            message=message,
            session_id=payload.session_id,
            workspace_path=workspace_path,
            codex_options=codex_options,
        )
        should_cleanup_temp_image = False
        record = await run_in_threadpool(
            container.feedback_queue_service.create_quick_ask_record,
            quick_ask_id=None,
            source_app=payload.sourceApp,
            source_display_name=payload.sourceDisplayName,
            question=payload.question,
            screenshot_mime_type=payload.screenshotMimeType,
            screenshot_png_base64=payload.screenshotPngBase64,
            selection_points=[point.model_dump() for point in payload.selectionPoints],
            selection_bounds=payload.selectionBounds,
            context_metadata=payload.contextMetadata,
            job_id=job.id,
            session_id=job.session_id,
            workspace_path=workspace_path,
            message=message,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    finally:
        if should_cleanup_temp_image and temp_image_path is not None:
            temp_image_path.unlink(missing_ok=True)

    return FeedbackQuickAskAcceptedResponse.from_domain(
        job,
        quick_ask_id=record.id,
    )


@router.get(
    "/feedback-quick-asks",
    response_model=list[FeedbackQuickAskResponse],
)
async def list_feedback_quick_asks(
    source_app: str | None = Query(default=None, alias="sourceApp"),
    container: AppContainer = Depends(get_container),
) -> list[FeedbackQuickAskResponse]:
    records = await run_in_threadpool(
        container.feedback_queue_service.list_quick_asks,
        source_app=source_app,
    )
    return [
        await _feedback_quick_ask_response(record, container=container)
        for record in records
    ]


@router.get(
    "/feedback-quick-asks/{quick_ask_id}",
    response_model=FeedbackQuickAskResponse,
)
async def get_feedback_quick_ask(
    quick_ask_id: str,
    container: AppContainer = Depends(get_container),
) -> FeedbackQuickAskResponse:
    try:
        record = await run_in_threadpool(
            container.feedback_queue_service.get_quick_ask,
            quick_ask_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Quick ask not found.") from exc

    return await _feedback_quick_ask_response(
        record,
        container=container,
        include_screenshot=True,
    )


def _feedback_quick_ask_prompt(
    *,
    source_label: str,
    question: str,
    selection_bounds: dict[str, float],
    context_metadata: dict[str, Any],
) -> str:
    return (
        f"Quick ask about a selected {source_label} screen area.\n\n"
        "Answer-only instructions:\n"
        "- Do not edit files.\n"
        "- Do not implement changes.\n"
        "- Do not run commands or tools that modify files.\n"
        "- Explain what may be happening.\n"
        "- Be concise but useful.\n"
        "- Suggest likely causes.\n"
        "- Suggest possible next steps without executing them.\n\n"
        f"Question: {question}\n"
        f"Selection bounds: {selection_bounds}"
        f"{_feedback_context_note(context_metadata)}"
    )


async def _feedback_quick_ask_response(
    record,
    *,
    container: AppContainer,
    include_screenshot: bool = False,
) -> FeedbackQuickAskResponse:
    job: Job | None = None
    status = "pending"
    status_detail: str | None = None
    answer = record.answer
    answered_at = record.answered_at
    run_id: str | None = None
    if record.job_id:
        job = await run_in_threadpool(container.message_service.get_job, record.job_id)
        if job is None:
            status = "failed"
            status_detail = "Linked job was not found."
        elif job.status == JobStatus.COMPLETED:
            status = "completed"
            answer = job.response or answer
            run_id = job.run_id
            if answer and answer != record.answer:
                record = await run_in_threadpool(
                    container.feedback_queue_service.set_quick_ask_answer,
                    record.id,
                    answer,
                )
                answered_at = record.answered_at
        elif job.status == JobStatus.FAILED:
            status = "failed"
            status_detail = job.error or "Quick ask failed."
            run_id = job.run_id
        else:
            status = "running"
            run_id = job.run_id
    return FeedbackQuickAskResponse(
        quick_ask_id=record.id,
        quickAskId=record.id,
        source_app=record.source_app,
        source_display_name=record.source_display_name,
        question=record.question,
        status=status,
        status_detail=status_detail,
        answer=answer,
        answered_at=answered_at,
        screenshot_mime_type=record.screenshot_mime_type,
        has_screenshot=record.screenshot_file is not None,
        screenshot_png_base64=_quick_ask_screenshot_base64(record)
        if include_screenshot
        else None,
        selection_points=record.selection_points,
        selection_bounds=record.selection_bounds,
        context_metadata=record.context_metadata,
        job_id=record.job_id,
        jobId=record.job_id,
        session_id=record.session_id,
        sessionId=record.session_id,
        run_id=run_id,
        runId=run_id,
        workspace_path=record.workspace_path,
        provenance={
            "quickAskId": record.id,
            "sourceApp": record.source_app,
            "sourceDisplayName": record.source_display_name,
            "selectionPoints": record.selection_points,
            "selectionBounds": record.selection_bounds,
            "contextMetadata": record.context_metadata,
            "jobId": record.job_id,
            "sessionId": record.session_id,
            "runId": run_id,
            "createdAt": record.created_at,
        },
        created_at=record.created_at,
    )


def _quick_ask_screenshot_base64(record) -> str | None:
    if not record.screenshot_file:
        return None
    path = Path(record.screenshot_file)
    if not path.exists():
        return None
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _feedback_release_target_note(release_target: dict[str, Any]) -> str:
    if not release_target:
        return ""
    source_app = str(release_target.get("sourceApp") or "").strip()
    workspace_path = str(release_target.get("workspacePath") or "").strip()
    workspace_label = str(release_target.get("workspaceLabel") or "").strip()
    if not source_app and not workspace_path and not workspace_label:
        return ""
    lines = ["Delivery/release target context:"]
    if source_app:
        lines.append(f"- source_app: {source_app}")
    if workspace_label:
        lines.append(f"- workspace_label: {workspace_label}")
    if workspace_path:
        lines.append(f"- workspace_path: {workspace_path}")
    lines.append(
        "- Use this as the app/repo that should consume shared Workbench changes "
        "and receive any requested release; executionTarget/workspace_path only "
        "selects where Codex runs."
    )
    return "\n".join(lines) + "\n\n"


def _feedback_source_label(
    *,
    source_display_name: str | None,
    source_app: str | None,
    workspace_path: str | None,
) -> str:
    display_name = (source_display_name or "").strip()
    if display_name:
        return display_name
    source_value = (source_app or "").strip()
    if source_value and source_value.lower() != "unknown":
        return _humanize_feedback_source(source_value)
    if workspace_path:
        path_name = Path(workspace_path).name.strip()
        if path_name:
            return _humanize_feedback_source(path_name)
    return "app"


def _humanize_feedback_source(value: str) -> str:
    return " ".join(part.capitalize() for part in value.replace("_", "-").split("-"))


@router.get("/ai/runtime")
async def ai_runtime(container: AppContainer = Depends(get_container)) -> dict:
    from backend.app.container import _ai_policy
    policy = _ai_policy(container.settings)
    return {
        "provider": policy.engine, "routing": policy.provider,
        "model": policy.resolve_model(), "effort": policy.effort,
        "backend_owned": policy.provider != "auto",
        "limitations": (["Codex profiles/plugins/MCP selections need Claude configuration",
                         "Read-only uses a Claude tool allowlist, not Codex OS sandbox",
                         "Lambda Claude execution is not supported"] if policy.engine == "claude" else []),
    }


@router.get("/codex/tooling", response_model=CodexToolingResponse)
async def codex_tooling(
    workspace_path: str | None = None,
    container: AppContainer = Depends(get_container),
) -> CodexToolingResponse:
    repo_root = (
        Path(workspace_path).resolve()
        if workspace_path
        else Path(container.settings.codex_workdir).resolve()
    )
    from backend.app.container import _ai_policy
    if _ai_policy(container.settings).engine == "claude":
        from backend.app.infrastructure.execution.claude_tooling import inspect_claude_tooling
        return await run_in_threadpool(inspect_claude_tooling, container.settings.claude_command, repo_root)
    snapshot = await run_in_threadpool(
        inspect_codex_tooling,
        container.settings.codex_command,
        repo_root=repo_root,
        apps_repo_root=Path(container.settings.codex_workdir).resolve(),
        projects_root=container.settings.projects_root,
    )
    return CodexToolingResponse(
        status=CodexStatusResponse(
            cli_available=snapshot.status.cli_available,
            command=snapshot.status.command,
            version=snapshot.status.version,
            logged_in=snapshot.status.logged_in,
            auth_mode=snapshot.status.auth_mode,
            status_summary=snapshot.status.status_summary,
            raw_status=snapshot.status.raw_status,
            usage_available=snapshot.status.usage_available,
            usage_label=snapshot.status.usage_label,
            usage_summary=snapshot.status.usage_summary,
            error=snapshot.status.error,
        ),
        profiles=[
            CodexConfigProfileResponse(name=profile.name)
            for profile in snapshot.profiles
        ],
        skills=[
            CodexSkillResponse(
                skill_id=skill.skill_id,
                name=skill.name,
                description=skill.description,
                source=skill.source,
                path=skill.path,
            )
            for skill in snapshot.skills
        ],
        mcp_servers=[
            CodexMcpServerResponse(
                server_id=server.server_id,
                summary=server.summary,
                source=server.source,
                backing_app_id=server.backing_app_id,
                status=server.status,
                selectable=server.selectable,
                selectable_reason=server.selectable_reason,
                disabled_reason=server.disabled_reason,
                lookup_error=server.lookup_error,
            )
            for server in snapshot.mcp_servers
        ],
        mcp_apps=[
            CodexMcpAppResponse(
                app_id=app.app_id,
                name=app.name,
                description=app.description,
                recommended_server_id=app.recommended_server_id,
                transport=app.transport,
                command=app.command,
                args=list(app.args),
                env=dict(app.env),
                tags=list(app.tags),
                supports_ui_extension=app.supports_ui_extension,
                ui_entry_uri=app.ui_entry_uri,
                spec_path=app.spec_path,
                installed=app.installed,
                install_state=app.install_state,
                server_present=app.server_present,
                server_presence_known=app.server_presence_known,
                config_matches=app.config_matches,
                tools=[
                    CodexMcpAppToolResponse(
                        name=tool.name,
                        title=tool.title,
                        description=tool.description,
                        read_only=tool.read_only,
                        destructive=tool.destructive,
                        idempotent=tool.idempotent,
                        open_world=tool.open_world,
                        input_schema=tool.input_schema,
                    )
                    for tool in app.tools
                ],
                resources=[
                    CodexMcpAppResourceResponse(
                        name=resource.name,
                        title=resource.title,
                        uri=resource.uri,
                        description=resource.description,
                        mime_type=resource.mime_type,
                    )
                    for resource in app.resources
                ],
                prompts=[
                    CodexMcpAppPromptResponse(
                        name=prompt.name,
                        title=prompt.title,
                        description=prompt.description,
                        arguments=[
                            CodexMcpAppPromptArgumentResponse(
                                name=argument.name,
                                description=argument.description,
                                required=argument.required,
                            )
                            for argument in prompt.arguments
                        ],
                    )
                    for prompt in app.prompts
                ],
                preview=(
                    CodexMcpAppPreviewResponse(
                        tool_name=app.preview.tool_name,
                        arguments=app.preview.arguments,
                        result=app.preview.result,
                        is_error=app.preview.is_error,
                        error=app.preview.error,
                    )
                    if app.preview is not None
                    else None
                ),
                drift_summary=app.drift_summary,
                disabled_reason=app.disabled_reason,
                lookup_error=app.lookup_error,
                validation_error=app.validation_error,
                protocol_error=app.protocol_error,
            )
            for app in snapshot.mcp_apps
        ],
        mcp_server_inventory_complete=snapshot.mcp_server_inventory_complete,
        mcp_raw_output=snapshot.mcp_raw_output,
        mcp_error=snapshot.mcp_error,
        config_path=snapshot.config_path,
    )


@router.post(
    "/codex/mcp-apps/{app_id}/install",
    response_model=CodexMcpAppInstallResponse,
)
async def install_codex_mcp_app(
    app_id: str,
    container: AppContainer = Depends(get_container),
) -> CodexMcpAppInstallResponse:
    from backend.app.container import _ai_policy
    if _ai_policy(container.settings).engine == "claude":
        raise HTTPException(status_code=422, detail="This installer configures Codex MCP apps. Configure the server in Claude before using it with the active provider.")
    try:
        result = await run_in_threadpool(
            install_repo_mcp_app,
            container.settings.codex_command,
            repo_root=Path(container.settings.codex_workdir).resolve(),
            projects_root=container.settings.projects_root,
            app_id=app_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return CodexMcpAppInstallResponse(
        app_id=result.app_id,
        server_id=result.server_id,
        already_installed=result.already_installed,
        reconciled=result.reconciled,
        command=result.command,
        summary=result.summary,
    )


@router.post(
    "/message/audio", response_model=AudioMessageAcceptedResponse, status_code=202
)
async def post_audio_message(
    audio: UploadFile = File(...),
    message: str | None = Form(default=None),
    session_id: str | None = Form(default=None),
    workspace_path: str | None = Form(default=None),
    language: str | None = Form(default=None),
    codex_options_json: str | None = Form(default=None),
    container: AppContainer = Depends(get_container),
) -> AudioMessageAcceptedResponse:
    await not_an_agent_to_a_role(container, session_id)
    temp_path = await _store_uploaded_audio(
        audio,
        max_bytes=container.settings.audio_max_upload_bytes,
    )

    try:
        codex_options = await _parse_and_validate_codex_options_json(
            codex_options_json,
            container=container,
        )
        submission = await run_in_threadpool(
            container.message_service.submit_audio_message,
            str(temp_path),
            filename=audio.filename or temp_path.name,
            content_type=audio.content_type,
            message=message,
            session_id=session_id,
            workspace_path=workspace_path,
            language=language,
            codex_options=codex_options,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AudioTranscriptionUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AudioTranscriptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        temp_path.unlink(missing_ok=True)
        await audio.close()

    return AudioMessageAcceptedResponse.from_domain(
        submission.job,
        transcript=submission.transcript,
    )


@router.post(
    "/message/image", response_model=ImageMessageAcceptedResponse, status_code=202
)
async def post_image_message(
    image: UploadFile = File(...),
    message: str | None = Form(default=None),
    session_id: str | None = Form(default=None),
    workspace_path: str | None = Form(default=None),
    codex_options_json: str | None = Form(default=None),
    container: AppContainer = Depends(get_container),
) -> ImageMessageAcceptedResponse:
    await not_an_agent_to_a_role(container, session_id)
    temp_path = await _store_uploaded_file(
        image,
        max_bytes=container.settings.image_max_upload_bytes,
        default_filename="image-upload.bin",
        size_limit_label="Image",
    )
    should_cleanup_immediately = True

    try:
        codex_options = await _parse_and_validate_codex_options_json(
            codex_options_json,
            container=container,
        )
        submission = await run_in_threadpool(
            container.message_service.submit_image_message,
            str(temp_path),
            filename=image.filename or temp_path.name,
            content_type=image.content_type,
            message=message,
            session_id=session_id,
            workspace_path=workspace_path,
            codex_options=codex_options,
        )
        should_cleanup_immediately = False
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    finally:
        if should_cleanup_immediately:
            temp_path.unlink(missing_ok=True)
        await image.close()

    return ImageMessageAcceptedResponse.from_domain(
        submission.job,
        attached_image_name=submission.attached_image_name,
    )


@router.post(
    "/message/document", response_model=DocumentMessageAcceptedResponse, status_code=202
)
async def post_document_message(
    document: UploadFile = File(...),
    message: str | None = Form(default=None),
    session_id: str | None = Form(default=None),
    workspace_path: str | None = Form(default=None),
    language: str | None = Form(default=None),
    codex_options_json: str | None = Form(default=None),
    container: AppContainer = Depends(get_container),
) -> DocumentMessageAcceptedResponse:
    await not_an_agent_to_a_role(container, session_id)
    temp_path = await _store_uploaded_file(
        document,
        max_bytes=container.settings.document_max_upload_bytes,
        default_filename="document-upload.bin",
        size_limit_label="Document",
    )
    should_cleanup_immediately = True

    try:
        codex_options = await _parse_and_validate_codex_options_json(
            codex_options_json,
            container=container,
        )
        submission = await run_in_threadpool(
            container.message_service.submit_document_message,
            str(temp_path),
            filename=document.filename or temp_path.name,
            content_type=document.content_type,
            message=message,
            session_id=session_id,
            workspace_path=workspace_path,
            language=language,
            codex_options=codex_options,
        )
        should_cleanup_immediately = False
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except AudioTranscriptionUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (AudioTranscriptionError, DocumentProcessingError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if should_cleanup_immediately:
            temp_path.unlink(missing_ok=True)
        await document.close()

    return DocumentMessageAcceptedResponse.from_domain(
        submission.job,
        attached_document_name=submission.attached_document_name,
        document_kind=submission.document_kind,
        transcript=submission.transcript,
        extracted_text_preview=submission.extracted_text_preview,
    )


@router.post(
    "/message/attachments", response_model=MessageAcceptedResponse, status_code=202
)
async def post_attachment_message(
    attachments: list[UploadFile] = File(...),
    message: str | None = Form(default=None),
    session_id: str | None = Form(default=None),
    workspace_path: str | None = Form(default=None),
    language: str | None = Form(default=None),
    codex_options_json: str | None = Form(default=None),
    container: AppContainer = Depends(get_container),
) -> MessageAcceptedResponse:
    await not_an_agent_to_a_role(container, session_id)
    stored_files = await _store_uploaded_files(
        attachments,
        max_bytes=container.settings.document_max_upload_bytes,
        default_filename="attachment-upload.bin",
        size_limit_label="Attachment",
    )
    should_cleanup_immediately = True

    try:
        codex_options = await _parse_and_validate_codex_options_json(
            codex_options_json,
            container=container,
        )
        job = await run_in_threadpool(
            container.message_service.submit_attachment_message,
            [
                AttachmentInput(
                    path=str(stored.path),
                    filename=stored.filename,
                    content_type=stored.content_type,
                )
                for stored in stored_files
            ],
            message=message,
            session_id=session_id,
            workspace_path=workspace_path,
            language=language,
            codex_options=codex_options,
        )
        should_cleanup_immediately = False
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except AudioTranscriptionUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (AudioTranscriptionError, DocumentProcessingError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if should_cleanup_immediately:
            _cleanup_stored_uploads(stored_files)
        for attachment in attachments:
            await attachment.close()

    return MessageAcceptedResponse.from_domain(job)


@router.get("/workspaces", response_model=list[WorkspaceResponse])
async def list_workspaces(
    service: MessageService = Depends(get_message_service),
    order: str = Query(default="name", pattern="^(name|last_execution)$"),
    include_copies: bool = Query(default=False),
) -> list[WorkspaceResponse]:
    workspaces = selectable_workspaces(
        service.list_workspaces(), include_copies=include_copies
    )
    if order == "last_execution":
        ordered = workspaces_by_execution(workspaces, service.list_sessions(), service.list_summary_jobs())
        return [WorkspaceResponse(name=w.name, path=w.path, last_execution_at=stamp)
                for w, stamp in ordered]
    return [WorkspaceResponse(name=w.name, path=w.path) for w in workspaces]


@router.get("/agent-profiles", response_model=list[AgentProfileResponse])
async def list_agent_profiles(
    service: MessageService = Depends(get_message_service),
) -> list[AgentProfileResponse]:
    return [
        AgentProfileResponse.from_domain(profile)
        for profile in service.list_agent_profiles()
    ]


@router.post("/agent-profiles", response_model=AgentProfileResponse, status_code=201)
async def create_agent_profile(
    payload: AgentProfileCreateRequest,
    service: MessageService = Depends(get_message_service),
) -> AgentProfileResponse:
    try:
        profile = await run_in_threadpool(
            service.create_agent_profile,
            name=payload.name,
            description=payload.description,
            color_hex=payload.color_hex,
            configuration=payload.configuration.to_domain(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return AgentProfileResponse.from_domain(profile)


@router.get("/agent-profiles/export", response_model=list[AgentProfileResponse])
async def export_agent_profiles(
    service: MessageService = Depends(get_message_service),
) -> list[AgentProfileResponse]:
    return [
        AgentProfileResponse.from_domain(profile)
        for profile in service.export_agent_profiles()
    ]


@router.post("/agent-profiles/import", response_model=list[AgentProfileResponse])
async def import_agent_profiles(
    payload: AgentProfileImportRequest,
    service: MessageService = Depends(get_message_service),
) -> list[AgentProfileResponse]:
    try:
        profiles = await run_in_threadpool(
            service.import_agent_profiles,
            profiles=[item.to_domain() for item in payload.profiles],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return [AgentProfileResponse.from_domain(profile) for profile in profiles]


def _jobs_by_id_for_messages(
    service: MessageService,
    messages: list[ChatMessage],
    *,
    sync_jobs: bool = True,
) -> dict[str, Job]:
    jobs_by_id: dict[str, Job] = {}
    terminal_sync_seen = False
    for message in messages:
        if not message.job_id:
            continue
        synced_job = (
            service.get_job(message.job_id)
            if sync_jobs
            else service.get_stored_job(message.job_id)
        )
        if synced_job is not None:
            jobs_by_id[message.job_id] = synced_job
            if synced_job.status.is_terminal:
                terminal_sync_seen = True
    if sync_jobs and terminal_sync_seen and messages:
        messages[:] = service.list_messages(messages[0].session_id)
    return jobs_by_id


def _run_configurations_by_id_for_session(
    service: MessageService,
    session_id: str,
) -> dict[str, object]:
    return {
        agent_run.run_id: agent_run.configuration
        for agent_run in service.list_agent_runs(session_id)
    }


# Register static paths before /sessions/{session_id}.
router.include_router(build_session_list_router(get_message_service))


@router.get("/sessions", response_model=list[SessionSummaryResponse])
def list_sessions(
    service: MessageService = Depends(get_message_service),
    compact: bool = Query(default=False),
) -> list[SessionSummaryResponse] | JSONResponse:
    inputs = (service.list_session_summary_inputs()
              if hasattr(service, "list_session_summary_inputs") else
              [(s, service.list_messages(s.id), len(service.list_turn_summaries(s.id)))
               for s in service.list_sessions()])
    responses: list[SessionSummaryResponse] = []

    jobs_by_session_id: dict[str, dict[str, Job]] = {}
    for job in service.list_summary_jobs():
        jobs_by_session_id.setdefault(job.session_id, {})[job.id] = job

    for session, messages, summary_count in inputs:
        responses.append(
            SessionSummaryResponse.from_domain(
                session,
                messages=messages,
                turn_summary_count=summary_count,
                jobs_by_id=jobs_by_session_id.get(session.id, {}),
            )
        )

    responses.sort(key=lambda response: (response.updated_at, response.created_at, response.id), reverse=True)
    if compact:
        # The mobile sidebar needs configuration metadata, not editable prompts.
        # Full prompts remain available through the session detail endpoint.
        return JSONResponse([
            {**response.model_dump(mode="json", exclude={
                "auto_reviewer_prompt": True,
                "agent_configuration": {"agents": {"__all__": {"prompt"}}},
            }), "has_full_agent_configuration": False}
            for response in responses
        ])
    return responses


@router.post("/sessions", response_model=SessionDetailResponse, status_code=201)
async def create_session(
    payload: CreateSessionRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = service.create_session(
            title=payload.title,
            workspace_path=payload.workspace_path,
            agent_profile_id=payload.agent_profile_id,
            turn_summaries_enabled=payload.turn_summaries_enabled,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return SessionDetailResponse.from_domain(
        session,
        messages=[],
        turn_summaries=[],
    )


@router.get("/sessions/{session_id}", response_model=SessionDetailResponse)
def get_session(
    session_id: str,
    before: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=200),
    transcript: str = Query(default="full"),
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    session = service.refresh_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    messages = service.list_messages(session_id)
    stored_jobs = service.list_stored_jobs_for_session(session_id)
    jobs_requiring_sync = [
        job
        for job in stored_jobs
        if not job.status.is_terminal or not job.auto_chain_processed
    ]
    for job in jobs_requiring_sync:
        service.get_job(job.id)

    if jobs_requiring_sync:
        messages = service.list_messages(session_id)
        stored_jobs = service.list_stored_jobs_for_session(session_id)
    jobs_by_id = {job.id: job for job in stored_jobs}

    refreshed_session = service.refresh_session(session_id) or session
    try:
        transcript_window = service.get_transcript_window(
            session_id,
            before=before,
            limit=limit,
            full=transcript == "full" and before is None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return SessionDetailResponse.from_domain(
        refreshed_session,
        messages=transcript_window.messages,
        metadata_messages=messages,
        transcript_window=transcript_window,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=jobs_by_id,
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.put("/sessions/{session_id}/archive", response_model=SessionDetailResponse)
async def update_session_archive_state(
    session_id: str,
    payload: ArchiveSessionRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = await run_in_threadpool(
            service.set_session_archived,
            session_id=session_id,
            archived=payload.archived,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.put("/sessions/{session_id}/title", response_model=SessionDetailResponse)
async def rename_session(
    session_id: str,
    payload: RenameSessionRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = await run_in_threadpool(
            service.rename_session,
            session_id=session_id,
            title=payload.title,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.post(
    "/sessions/{session_id}/title/generate", response_model=SessionDetailResponse
)
async def generate_session_title(
    session_id: str,
    payload: GenerateSessionTitleRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = await run_in_threadpool(
            service.generate_session_title,
            session_id=session_id,
            instructions=payload.instructions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.post(
    "/sessions/{session_id}/title/generate/audio",
    response_model=SessionDetailResponse,
)
async def generate_session_title_from_audio(
    session_id: str,
    audio: UploadFile = File(...),
    instructions: str | None = Form(default=None),
    language: str | None = Form(default=None),
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> SessionDetailResponse:
    temp_path = await _store_uploaded_audio(
        audio,
        max_bytes=container.settings.audio_max_upload_bytes,
    )

    try:
        session, _transcript = await run_in_threadpool(
            service.generate_session_title_from_audio,
            str(temp_path),
            session_id=session_id,
            filename=audio.filename or temp_path.name,
            content_type=audio.content_type,
            instructions=instructions,
            language=language,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AudioTranscriptionUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AudioTranscriptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        temp_path.unlink(missing_ok=True)
        await audio.close()

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.post(
    "/sessions/{session_id}/messages",
    response_model=MessageAcceptedResponse,
    status_code=202,
)
async def post_session_message(
    session_id: str,
    payload: MessageRequest,
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> MessageAcceptedResponse:
    await not_an_agent_to_a_role(container, session_id)
    codex_options = await _validate_codex_options(
        payload.codex_options.to_domain()
        if payload.codex_options is not None
        else None,
        container=container,
    )
    try:
        container.dev_pipeline_service.validate_stage_session_execution(
            session_id=session_id,
            workspace_path=payload.workspace_path,
            backend_url=container.settings.api_base_url,
        )
    except DevPipelineError as exc:
        _raise_dev_pipeline_error(exc)
    try:
        job = await run_in_threadpool(
            service.submit_message,
            payload.message,
            session_id=session_id,
            workspace_path=payload.workspace_path,
            codex_options=codex_options,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return MessageAcceptedResponse.from_domain(job)


@router.post(
    "/sessions/{session_id}/domain-factory/start",
    response_model=DomainFactoryStartResponse,
)
async def start_domain_factory_mode(
    session_id: str,
    payload: DomainFactoryStartRequest,
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> DomainFactoryStartResponse:
    try:
        result = await run_in_threadpool(
            container.domain_factory_service.start,
            session_id=session_id,
            workspace_path=payload.workspace_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    payload_data = result.to_payload()
    return DomainFactoryStartResponse(
        **payload_data,
        session=SessionDetailResponse.from_domain(
            result.session,
            messages=messages,
            turn_summaries=service.list_turn_summaries(session_id),
            jobs_by_id=_jobs_by_id_for_messages(service, messages),
            run_configurations_by_id=_run_configurations_by_id_for_session(
                service, session_id
            ),
        ),
    )


@router.post(
    "/sessions/{session_id}/domain-factory/intake",
    response_model=DomainFactoryIntakeResponse,
)
async def submit_domain_factory_intake(
    session_id: str,
    payload: DomainFactoryIntakeRequest,
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> DomainFactoryIntakeResponse:
    try:
        result = await run_in_threadpool(
            container.domain_factory_service.submit_intake,
            session_id=session_id,
            brief=payload.brief,
            media_references=tuple(
                item.model_dump(by_alias=True, exclude_none=True)
                for item in payload.media_references
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return DomainFactoryIntakeResponse(
        **result.to_payload(),
        session=SessionDetailResponse.from_domain(
            result.session,
            messages=messages,
            turn_summaries=service.list_turn_summaries(session_id),
            jobs_by_id=_jobs_by_id_for_messages(service, messages),
            run_configurations_by_id=_run_configurations_by_id_for_session(
                service, session_id
            ),
        ),
    )


@router.post(
    "/sessions/{session_id}/domain-factory/implementation/confirm",
    response_model=DomainFactoryImplementationResponse,
)
async def confirm_domain_factory_implementation(
    session_id: str,
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> DomainFactoryImplementationResponse:
    try:
        result = await run_in_threadpool(
            container.domain_factory_service.confirm_implementation,
            session_id=session_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return DomainFactoryImplementationResponse(
        **result.to_payload(),
        session=SessionDetailResponse.from_domain(
            result.session,
            messages=messages,
            turn_summaries=service.list_turn_summaries(session_id),
            jobs_by_id=_jobs_by_id_for_messages(service, messages),
            run_configurations_by_id=_run_configurations_by_id_for_session(
                service, session_id
            ),
        ),
    )


@router.get(
    "/sessions/{session_id}/domain-factory/completion-evidence",
    response_model=DomainFactoryCompletionEvidenceResponse,
)
async def domain_factory_completion_evidence(
    session_id: str,
    container: AppContainer = Depends(get_container),
) -> DomainFactoryCompletionEvidenceResponse:
    try:
        payload = await run_in_threadpool(
            container.domain_factory_service.validate_completion_evidence,
            session_id=session_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return DomainFactoryCompletionEvidenceResponse(**payload)


@router.post(
    "/domain-factory/release-evidence/validate",
    response_model=DomainFactoryReleaseEvidenceValidationResponse,
)
async def validate_domain_factory_release_evidence(
    payload: DomainFactoryReleaseEvidenceValidationRequest,
    container: AppContainer = Depends(get_container),
) -> DomainFactoryReleaseEvidenceValidationResponse:
    result = await run_in_threadpool(
        container.domain_factory_service.validate_release_evidence,
        source_app=payload.source_app,
        evidence=payload.evidence,
        initial_build=payload.initial_build,
    )
    return DomainFactoryReleaseEvidenceValidationResponse(**result)


@router.post(
    "/sessions/{session_id}/domain-factory/release-evidence",
    response_model=DomainFactoryReleaseEvidencePersistResponse,
)
async def persist_domain_factory_release_evidence(
    session_id: str,
    payload: DomainFactoryReleaseEvidencePersistRequest,
    container: AppContainer = Depends(get_container),
) -> DomainFactoryReleaseEvidencePersistResponse:
    try:
        result = await run_in_threadpool(
            container.domain_factory_service.persist_release_evidence,
            session_id=session_id,
            evidence=payload.evidence,
            initial_build=payload.initial_build,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return DomainFactoryReleaseEvidencePersistResponse(**result)


@router.put("/sessions/{session_id}/auto-mode", response_model=SessionDetailResponse)
async def update_auto_mode(
    session_id: str,
    payload: AutoModeConfigRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = await run_in_threadpool(
            service.update_auto_mode,
            session_id=session_id,
            enabled=payload.enabled,
            max_turns=payload.max_turns,
            reviewer_prompt=payload.reviewer_prompt,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.put("/sessions/{session_id}/agents", response_model=SessionDetailResponse)
async def update_agent_configuration(
    session_id: str,
    payload: AgentConfigurationRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = await run_in_threadpool(
            service.update_agent_configuration,
            session_id=session_id,
            configuration=payload.to_domain(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.put(
    "/sessions/{session_id}/agent-profile", response_model=SessionDetailResponse
)
async def apply_agent_profile_to_session(
    session_id: str,
    payload: AgentProfileSelectionRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = await run_in_threadpool(
            service.apply_agent_profile_to_session,
            session_id=session_id,
            profile_id=payload.profile_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.put(
    "/sessions/{session_id}/turn-summaries", response_model=SessionDetailResponse
)
async def update_turn_summaries(
    session_id: str,
    payload: TurnSummaryConfigRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = await run_in_threadpool(
            service.update_turn_summaries,
            session_id=session_id,
            enabled=payload.enabled,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


@router.post(
    "/sessions/{session_id}/messages/{message_id}/recovery",
    response_model=SessionDetailResponse,
)
async def recover_message(
    session_id: str,
    message_id: str,
    payload: MessageRecoveryRequest,
    service: MessageService = Depends(get_message_service),
) -> SessionDetailResponse:
    try:
        session = await run_in_threadpool(
            service.recover_submission_unknown_message,
            session_id=session_id,
            message_id=message_id,
            action=payload.action,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MaintenanceModeError:
        raise
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    messages = service.list_messages(session_id)
    return SessionDetailResponse.from_domain(
        session,
        messages=messages,
        turn_summaries=service.list_turn_summaries(session_id),
        jobs_by_id=_jobs_by_id_for_messages(service, messages),
        run_configurations_by_id=_run_configurations_by_id_for_session(
            service, session_id
        ),
    )


async def _session_file_workspace(session_id: str, service: MessageService) -> str:
    session = await run_in_threadpool(service.get_session, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Chat no encontrado.")
    return session.workspace_path


def _linked_file_workspace(
    session_id: str, targets: list[str | None], service: MessageService
) -> tuple[str, bool]:
    """Workspace of the file a chat links to and whether it is another project.

    The roles of Equipo investigate every project of the Bridge, so their
    replies may link a report of any of them (absolute path). Every other chat
    only opens files of its own project.
    """
    session = service.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Chat no encontrado.")
    own = session.workspace_path
    if (session.title or "") not in {session_title(role.name) for role in VOICE_ROLES}:
        return own, False
    for target in targets:
        # The document on screen decides; then the link itself.
        path = unquote(urlsplit(target).path) if target else ""
        if not path.startswith("/"):
            continue
        owners = [
            root
            for root in (own, *(w.path for w in service.list_workspaces()))
            if Path(path).is_relative_to(root)
        ]
        if owners:
            root = max(owners, key=len)
            return root, root != own
    return own, False


@router.get("/sessions/{session_id}/permissions")
async def get_session_permissions(
    session_id: str,
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> dict:
    """Agent permission modes and Claude's remembered rules for this project."""
    from backend.app.application.services import project_permissions

    workspace = await _session_file_workspace(session_id, service)
    try:
        return await run_in_threadpool(
            project_permissions.describe,
            workspace,
            claude_mode=container.settings.claude_permission_mode,
            codex_exec_args=container.settings.codex_exec_args,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class PermissionModeRequest(BaseModel):
    # None goes back to the server default.
    mode: Literal["bypassPermissions", "acceptEdits", "default", "auto", "plan"] | None = None


@router.post("/sessions/{session_id}/permissions/mode", dependencies=[Depends(only_bruno)])
async def set_session_permission_mode(
    session_id: str,
    payload: PermissionModeRequest,
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> dict:
    """Choose how Claude asks for permission in this project (next runs)."""
    from backend.app.application.services import project_permissions

    workspace = await _session_file_workspace(session_id, service)
    try:
        await run_in_threadpool(project_permissions.set_mode, workspace, payload.mode)
        return await run_in_threadpool(
            project_permissions.describe,
            workspace,
            claude_mode=container.settings.claude_permission_mode,
            codex_exec_args=container.settings.codex_exec_args,
        )
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class RemovePermissionRuleRequest(BaseModel):
    list: Literal["allow", "ask", "deny"]
    rule: str = Field(..., min_length=1, max_length=2000)


@router.post("/sessions/{session_id}/permissions/remove")
async def remove_session_permission_rule(
    session_id: str,
    payload: RemovePermissionRuleRequest,
    service: MessageService = Depends(get_message_service),
) -> dict:
    """Forget one remembered Claude rule (project-local settings only)."""
    from backend.app.application.services import project_permissions

    workspace = await _session_file_workspace(session_id, service)
    try:
        removed = await run_in_threadpool(
            project_permissions.remove_rule, workspace, payload.list, payload.rule
        )
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not removed:
        raise HTTPException(status_code=404, detail="Esa regla ya no existe.")
    return {"removed": True}


@router.get("/sessions/{session_id}/subagents")
async def get_session_subagents(
    session_id: str,
    service: MessageService = Depends(get_message_service),
) -> dict:
    """Subagents available to launch in this chat's project."""
    from backend.app.application.services import subagent_catalog

    workspace = await _session_file_workspace(session_id, service)
    return {"subagents": await run_in_threadpool(subagent_catalog.catalog, workspace)}


@router.get("/sessions/{session_id}/files")
async def get_session_file(
    session_id: str,
    path: str,
    relative_to: str | None = None,
    service: MessageService = Depends(get_message_service),
) -> dict:
    workspace, other = await run_in_threadpool(
        _linked_file_workspace, session_id, [relative_to, path], service
    )
    try:
        metadata = await run_in_threadpool(
            session_file_metadata, workspace, path, relative_to
        )
        if other:
            # Outside the chat's own project a relative path means nothing.
            root = Path(workspace)
            metadata["path"] = str(root / metadata["path"])
            for entry in metadata["entries"]:
                entry["path"] = str(root / entry["path"])
        return metadata
    except SessionFileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/files/content")
async def download_session_file(
    session_id: str,
    path: str,
    relative_to: str | None = None,
    service: MessageService = Depends(get_message_service),
) -> FileResponse:
    workspace, _ = await run_in_threadpool(
        _linked_file_workspace, session_id, [relative_to, path], service
    )
    try:
        file = await run_in_threadpool(resolve_session_file, workspace, path, relative_to)
        if file.is_dir():
            raise SessionFileError("Seleccioná un archivo dentro de la carpeta.", 422)
    except SessionFileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return FileResponse(
        file,
        filename=file.name,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/response/{job_id}", response_model=JobResponse)
async def get_response(
    job_id: str,
    service: MessageService = Depends(get_message_service),
) -> JobResponse:
    job = await run_in_threadpool(service.get_job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    return JobResponse.from_domain(job)


@router.get("/jobs/{job_id}/attachments/{attachment_index}")
async def get_job_attachment(
    job_id: str,
    attachment_index: int,
    service: MessageService = Depends(get_message_service),
) -> FileResponse:
    attachment = await run_in_threadpool(
        service.get_job_image_attachment_file,
        job_id,
        attachment_index,
    )
    if attachment is None:
        raise HTTPException(status_code=404, detail="Attachment not found.")

    return FileResponse(
        attachment.path,
        media_type=attachment.media_type,
    )


@router.post("/jobs/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(
    job_id: str,
    service: MessageService = Depends(get_message_service),
) -> JobResponse:
    try:
        job = service.cancel_job(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return JobResponse.from_domain(job)


class SteerJobRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=20000)
    client_submission_id: str | None = Field(default=None, max_length=200)


@router.post("/jobs/{job_id}/steer")
async def steer_job(
    job_id: str,
    payload: SteerJobRequest,
    service: MessageService = Depends(get_message_service),
    container: AppContainer = Depends(get_container),
) -> dict[str, object]:
    """Inject an instruction into a running job without stopping it.

    Claude takes it at the next pause between tools; Codex through
    ``turn/steer`` (app-server). 409 means the caller must send it as the
    next turn instead: the running work is never cancelled here.
    """
    job = await run_in_threadpool(service.get_job, job_id)
    await not_an_agent_to_a_role(container, job.session_id if job else None)
    try:
        steered = await run_in_threadpool(
            lambda: service.steer_job(
                job_id,
                payload.message,
                client_submission_id=payload.client_submission_id,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if steered is None:
        raise HTTPException(
            status_code=409,
            detail="This job cannot be redirected while it runs.",
        )
    return {"job_id": job_id, "steered": True, "message_id": steered.id}


@router.get("/runs/overview")
async def runs_overview(
    service: MessageService = Depends(get_message_service),
) -> dict[str, object]:
    """Everything running, waiting for the user or recently finished."""
    return await run_in_threadpool(service.runs_overview)


class InteractionDecisionRequest(BaseModel):
    action: Literal["allow", "allow_always", "deny"]
    message: str | None = Field(default=None, max_length=20000)
    answers: dict[str, str] | None = None
    mode: Literal["bypassPermissions", "acceptEdits", "default", "auto"] | None = None
    interrupt: bool = False


@router.post("/jobs/{job_id}/interactions/{request_id}", dependencies=[Depends(only_bruno)])
async def respond_job_interaction(
    job_id: str,
    request_id: str,
    payload: InteractionDecisionRequest,
    service: MessageService = Depends(get_message_service),
) -> dict[str, object]:
    """Approve/deny a tool, answer a question or approve a plan (Claude)."""
    try:
        answered = await run_in_threadpool(
            service.respond_interaction,
            job_id,
            request_id,
            payload.model_dump(exclude_none=True),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not answered:
        raise HTTPException(
            status_code=409,
            detail="This request is no longer waiting for an answer.",
        )
    return {"job_id": job_id, "request_id": request_id, "answered": True}


@router.post("/jobs/{job_id}/retry", response_model=JobResponse, status_code=202)
async def retry_job(
    job_id: str,
    service: MessageService = Depends(get_message_service),
) -> JobResponse:
    try:
        job = service.retry_job(job_id)
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MaintenanceModeError:
        raise
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return JobResponse.from_domain(job)


@router.websocket("/ws/sessions/{session_id}")
async def session_updates(
    websocket: WebSocket,
    session_id: str,
    container: AppContainer = Depends(get_container),
) -> None:
    await container.job_stream_hub.stream_session(
        websocket,
        session_id=session_id,
        service=container.message_service,
    )


@router.websocket("/ws/runs")
async def runs_updates(
    websocket: WebSocket,
    container: AppContainer = Depends(get_container),
) -> None:
    await container.job_stream_hub.stream_runs(
        websocket, service=container.message_service
    )


@router.websocket("/ws/jobs/{job_id}")
async def job_updates(
    websocket: WebSocket,
    job_id: str,
    container: AppContainer = Depends(get_container),
) -> None:
    await container.job_stream_hub.stream_job(
        websocket,
        job_id=job_id,
        service=container.message_service,
    )


def _app_update_response(
    result: AppUpdateResult,
    *,
    apk_url: str | None = None,
) -> AppUpdateResponse:
    return AppUpdateResponse(
        source_app=result.source_app,
        display_name=result.display_name,
        platform=result.platform,
        current_version=result.current_version,
        current_build=result.current_build,
        latest_version=result.latest_version,
        latest_build=result.latest_build,
        release_tag=result.release_tag,
        release_url=result.release_url,
        apk_url=apk_url if apk_url is not None else result.apk_url,
        apk_asset_name=result.apk_asset_name,
        sha256=result.sha256,
        size_bytes=result.size_bytes,
        release_notes=result.release_notes,
        release_channel=result.release_channel,
        release_prerelease=result.release_prerelease,
        private_install=result.private_install,
        package_id=result.package_id,
        required=result.required,
        available=result.available,
    )


async def _installable_app_for_config(
    *,
    request: Request,
    config: AppUpdateConfig,
    platform: str,
    channel: str,
    container: AppContainer,
) -> InstallableAppResponse:
    if not config.enabled:
        return _installable_app_response_from_config(
            config,
            enabled=False,
            install_status_hint="disabled",
        )
    try:
        result = await run_in_threadpool(
            container.app_update_service.check_update,
            source_app=config.source_app,
            platform=platform,
            current_version="0.0.0",
            current_build=0,
            channel=channel,
        )
    except AppDisabledError:
        return _installable_app_response_from_config(
            config,
            enabled=False,
            install_status_hint="disabled",
        )
    except GitHubReleaseError:
        return _installable_app_response_from_config(
            config,
            enabled=True,
            install_status_hint="release_metadata_unavailable",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    apk_url = None
    install_status_hint = "available" if result.available else "no_release_available"
    response_channel = result.release_channel or channel
    if result.available and result.release_tag and result.apk_asset_name:
        apk_url = _app_update_apk_proxy_url(
            request=request,
            container=container,
            source_app=result.source_app,
            release_tag=result.release_tag,
            asset_name=result.apk_asset_name,
            platform=platform,
            channel=response_channel,
            preview_url=config.preview_url,
        )
    elif result.release_tag and not result.apk_asset_name:
        install_status_hint = "missing_apk_asset"

    return InstallableAppResponse(
        source_app=result.source_app,
        display_name=result.display_name or config.display_name,
        repo=config.repo,
        release_channel=result.release_channel,
        release_tag_pattern=config.release_tag_pattern,
        apk_asset_pattern=config.apk_asset_pattern,
        latest_asset_name=config.latest_asset_name,
        latest_version=result.latest_version,
        latest_build=result.latest_build,
        release_tag=result.release_tag,
        apk_url=apk_url,
        apk_asset_name=result.apk_asset_name,
        size_bytes=result.size_bytes,
        sha256=result.sha256,
        available=bool(apk_url),
        enabled=True,
        package_id=result.package_id or config.expected_package_id,
        install_status_hint=install_status_hint,
        preview_url=config.preview_url,
        runtime_profile=config.runtime_profile,
        production_ready=config.production_ready,
        mock_or_demo=config.mock_or_demo,
        release_metadata=config.release_metadata or {},
        aliases=list(config.aliases),
    )


def _installable_app_response_from_config(
    config: AppUpdateConfig,
    *,
    enabled: bool,
    install_status_hint: str,
) -> InstallableAppResponse:
    return InstallableAppResponse(
        source_app=config.source_app,
        display_name=config.display_name,
        repo=config.repo,
        release_channel=config.release_channel,
        release_tag_pattern=config.release_tag_pattern,
        apk_asset_pattern=config.apk_asset_pattern,
        latest_asset_name=config.latest_asset_name,
        latest_version=None,
        latest_build=None,
        release_tag=None,
        apk_url=None,
        apk_asset_name=None,
        size_bytes=None,
        sha256=None,
        available=False,
        enabled=enabled,
        package_id=config.expected_package_id,
        install_status_hint=install_status_hint,
        preview_url=config.preview_url,
        runtime_profile=config.runtime_profile,
        production_ready=config.production_ready,
        mock_or_demo=config.mock_or_demo,
        release_metadata=config.release_metadata or {},
        aliases=list(config.aliases),
    )


def _authorize_installable_app_registration(
    *,
    container: AppContainer,
    authorization: str | None,
    registration_token: str | None,
) -> None:
    expected = (container.settings.installable_apps_registration_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "installable_app_registration_disabled",
                "message": "Installable app registration token is not configured.",
            },
        )
    provided = (registration_token or "").strip()
    if not provided and authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer":
            provided = value.strip()
    if not provided:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "missing_registration_token",
                "message": "Registration token is required.",
            },
        )
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "invalid_registration_token",
                "message": "Registration token is invalid.",
            },
        )


def _web_preview_http_error(exc: WebPreviewError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={
            "code": exc.code,
            "message": exc.message,
        },
    )


def _web_preview_invite_http_error(exc: WebPreviewInviteError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={
            "code": exc.code,
            "message": exc.message,
        },
    )


async def _web_preview_response(
    payload: dict[str, Any],
    container: AppContainer,
) -> WebPreviewResponse:
    email_preflight = await run_in_threadpool(
        container.web_preview_invite_service.email_delivery_preflight,
    )
    return WebPreviewResponse(**{**payload, "invite_email_delivery": email_preflight})


def _preserve_api_v1_prefix(request: Request, url: str) -> str:
    if not request.url.path.startswith("/api/v1/"):
        return url
    origin = str(request.base_url).rstrip("/")
    root_path = f"{origin}/app-updates/"
    if url.startswith(root_path):
        return f"{origin}/api/v1/app-updates/{url[len(root_path) :]}"
    return url


def _app_update_apk_proxy_url(
    *,
    request: Request,
    container: AppContainer,
    source_app: str,
    release_tag: str,
    asset_name: str,
    platform: str,
    channel: str,
    preview_url: str | None = None,
) -> str:
    # Explicit opt-in for public releases: Android's system downloader can fetch
    # and resume independently of the app's private Bridge/VPN connection.
    config = container.app_update_service.get_config(source_app)
    if (
        (config.release_metadata or {}).get("apkDownloadMode") == "public-github"
        and config.release_channel != "private-install"
    ):
        from urllib.parse import quote
        from backend.app.application.services.app_update_service import _validate_repo
        repo = _validate_repo(config.repo)
        return (
            f"https://github.com/{repo}/releases/download/"
            f"{quote(release_tag, safe='')}/{quote(asset_name, safe='')}"
        )
    generated_apk_url = request.url_for(
        "download_app_update_apk",
        source_app=source_app,
        release_tag=release_tag,
        asset_name=asset_name,
    ).include_query_params(platform=platform, channel=channel)
    apk_url = _preserve_api_v1_prefix(request, str(generated_apk_url))
    public_base_url = (container.settings.app_update_public_base_url or "").strip()
    if not public_base_url or not _should_use_public_app_update_base(request):
        if public_base_url:
            public_host_url = _public_app_update_url_for_matching_host(
                apk_url,
                public_base_url,
                preview_url,
            )
            if public_host_url is not None:
                return public_host_url
        return _prefix_public_app_update_url(apk_url, preview_url)
    public_path_prefix = _public_app_update_path_prefix(public_base_url, preview_url)
    return _replace_url_origin(
        apk_url,
        public_base_url,
        path_prefix=public_path_prefix,
    )


def _prefix_public_app_update_url(url: str, preview_url: str | None) -> str:
    public_path_prefix = _public_app_update_path_prefix(url, preview_url)
    if not public_path_prefix:
        return url
    return _replace_url_origin(
        url,
        url,
        path_prefix=public_path_prefix,
    )


def _public_app_update_url_for_matching_host(
    url: str,
    public_base_url: str,
    preview_url: str | None,
) -> str | None:
    parsed_url = urlsplit(url)
    parsed_base = urlsplit(public_base_url)
    parsed_preview = urlsplit(preview_url or "")
    if not parsed_base.scheme or not parsed_base.netloc:
        return None
    if parsed_url.netloc not in {parsed_base.netloc, parsed_preview.netloc}:
        return None
    return _replace_url_origin(
        url,
        public_base_url,
        path_prefix=_public_app_update_path_prefix(public_base_url, preview_url),
    )


def _app_update_preview_url(
    container: AppContainer,
    source_app: str,
) -> str | None:
    with suppress(Exception):
        for config in container.app_update_service.list_apps():
            if config.source_app == source_app:
                return config.preview_url
    return None


def _public_app_update_path_prefix(
    public_base_url: str,
    preview_url: str | None,
) -> str:
    if not preview_url:
        return ""
    parsed_base = urlsplit(public_base_url)
    parsed_preview = urlsplit(preview_url)
    if (
        not parsed_base.scheme
        or not parsed_base.netloc
        or parsed_base.scheme != parsed_preview.scheme
        or parsed_base.netloc != parsed_preview.netloc
    ):
        return ""
    return parsed_preview.path.rstrip("/")


def _should_use_public_app_update_base(request: Request) -> bool:
    host = (request.url.hostname or "").strip().lower()
    return host in {
        "",
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
        "10.0.2.2",
        "::1",
        "testserver",
    }


def _replace_url_origin(
    url: str,
    public_base_url: str,
    *,
    path_prefix: str = "",
) -> str:
    parsed_url = urlsplit(url)
    parsed_base = urlsplit(public_base_url)
    if not parsed_base.scheme or not parsed_base.netloc:
        return url
    path = parsed_url.path
    prefix = f"/{path_prefix.strip('/')}" if path_prefix.strip("/") else ""
    if prefix and path != prefix and not path.startswith(f"{prefix}/"):
        path = f"{prefix}{path}"
    return urlunsplit(
        (
            parsed_base.scheme,
            parsed_base.netloc,
            path,
            parsed_url.query,
            parsed_url.fragment,
        )
    )


def _apk_download_headers(
    file_name: str,
    *,
    content_length: int | None,
) -> dict[str, str]:
    headers = {
        "Content-Disposition": f'attachment; filename="{file_name}"',
        "Cache-Control": "private, max-age=300",
    }
    if content_length is not None:
        headers["Content-Length"] = str(content_length)
    return headers


def _prime_apk_stream(iterator: Iterator[bytes]) -> list[bytes]:
    chunks: list[bytes] = []
    sample = b""
    for chunk in iterator:
        if not chunk:
            continue
        chunks.append(chunk)
        sample += chunk
        if len(sample) >= 4:
            break
    if not sample.startswith(b"PK\x03\x04"):
        raise GitHubReleaseError("Downloaded asset is not an APK archive.")
    return chunks


def _stream_apk_body(
    initial_chunks: list[bytes],
    iterator: Iterator[bytes],
    stream,
) -> Iterator[bytes]:
    try:
        yield from initial_chunks
        yield from iterator
    finally:
        stream.close()


async def _store_uploaded_audio(
    audio: UploadFile,
    *,
    max_bytes: int,
) -> Path:
    return await _store_uploaded_file(
        audio,
        max_bytes=max_bytes,
        default_filename="voice-note.m4a",
        size_limit_label="Audio",
    )


async def _store_uploaded_file(
    upload: UploadFile,
    *,
    max_bytes: int,
    default_filename: str,
    size_limit_label: str,
) -> Path:
    suffix = _safe_upload_suffix(upload, default_filename=default_filename)
    total_bytes = 0

    with NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                Path(temp_file.name).unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413,
                    detail=f"{size_limit_label} upload exceeds the {max_bytes} byte limit.",
                )
            temp_file.write(chunk)

    return Path(temp_file.name)


def _safe_upload_suffix(upload: UploadFile, *, default_filename: str) -> str:
    suffix = Path(upload.filename or "").suffix or Path(default_filename).suffix
    normalized_content_type = (
        (upload.content_type or "").split(";", maxsplit=1)[0].strip().lower()
    )
    if (not suffix or suffix.lower() == ".bin") and normalized_content_type:
        image_suffix = _IMAGE_CONTENT_TYPE_SUFFIXES.get(normalized_content_type)
        if image_suffix is not None:
            return image_suffix
    return suffix or ".bin"


def _project_factory_manifest_input(
    request: ProjectFactoryDraftRequest,
) -> ProjectFactoryManifestInput:
    return ProjectFactoryManifestInput(
        name=request.name,
        business_type=request.business_type,
        primary_goal=request.primary_goal,
        slug=request.slug,
        platforms=tuple(request.platforms),
        backend=request.backend,
        frontend_strategy=request.frontend_strategy,
        logo_mode=request.logo_mode,
        first_release_mode=request.first_release_mode,
        initial_admin_emails=tuple(request.initial_admin_emails),
        visual_reference_paths=tuple(request.visual_reference_paths),
        guided_intake_enabled=request.guided_intake_enabled,
        creation_mode=CreationMode(request.creation_mode),
        mobile_provider=request.mobile_provider,
        web_provider=request.web_provider,
        api_provider=request.api_provider,
        cloudflare_mode=CloudflareMode(request.cloudflare_mode),
        aws_mode=AwsReadinessMode(request.aws_readiness_mode),
        stack_preset=request.stack_preset,
    )


def _project_scaffold_draft_input(
    request: ProjectScaffoldDraftRequest,
) -> ScaffoldDraftInput:
    return ScaffoldDraftInput(
        name=request.name,
        slug=request.slug,
        stack_preset=request.stack_preset,
        mobile_provider=request.mobile_provider,
        web_provider=request.web_provider,
        api_provider=request.api_provider,
        cloudflare_mode=CloudflareMode(request.cloudflare_mode),
        aws_mode=AwsReadinessMode(request.aws_readiness_mode),
        github_owner=request.github_owner,
        github_visibility=request.github_visibility,
        github_mode=request.github_mode,
        preview_protected=request.preview_protected,
        initial_admin_email=request.initial_admin_email,
    )


def _require_project_scaffold_enabled(container: AppContainer) -> None:
    if not container.settings.project_scaffold_enabled:
        raise HTTPException(
            status_code=403,
            detail=(
                "Composable Scaffold is disabled by the staged rollout flag. "
                "The existing Product flow remains the default."
            ),
        )


class _StoredUpload:
    def __init__(
        self,
        *,
        path: Path,
        filename: str,
        content_type: str | None,
    ) -> None:
        self.path = path
        self.filename = filename
        self.content_type = content_type


async def _store_uploaded_files(
    uploads: list[UploadFile],
    *,
    max_bytes: int,
    default_filename: str,
    size_limit_label: str,
) -> list[_StoredUpload]:
    stored_uploads: list[_StoredUpload] = []
    try:
        for upload in uploads:
            path = await _store_uploaded_file(
                upload,
                max_bytes=max_bytes,
                default_filename=default_filename,
                size_limit_label=size_limit_label,
            )
            stored_uploads.append(
                _StoredUpload(
                    path=path,
                    filename=upload.filename or path.name,
                    content_type=upload.content_type,
                )
            )
    except Exception:
        _cleanup_stored_uploads(stored_uploads)
        raise
    return stored_uploads


def _cleanup_stored_uploads(stored_uploads: list[_StoredUpload]) -> None:
    for stored in stored_uploads:
        stored.path.unlink(missing_ok=True)


def _project_factory_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "new-project"


def _parse_codex_options_json(raw_json: str | None):
    if raw_json is None or not raw_json.strip():
        return None
    try:
        return CodexRunOptionsRequest.model_validate_json(raw_json).to_domain()
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=f"Invalid codex_options_json: {exc}"
        ) from exc


async def _parse_and_validate_codex_options_json(
    raw_json: str | None,
    *,
    container: AppContainer,
):
    codex_options = _parse_codex_options_json(raw_json)
    return await _validate_codex_options(
        codex_options,
        container=container,
    )


async def _validate_codex_options(
    codex_options,
    *,
    container: AppContainer,
):
    if codex_options is None or not codex_options.mcp_server_ids:
        return codex_options

    selection_snapshot = await run_in_threadpool(
        inspect_codex_mcp_server_selection,
        container.settings.codex_command,
        repo_root=Path(container.settings.codex_workdir).resolve(),
        projects_root=container.settings.projects_root,
    )
    if selection_snapshot.error is not None:
        raise HTTPException(
            status_code=422,
            detail=(
                "Cannot validate requested MCP server selections because "
                f"`codex mcp list` failed. {selection_snapshot.error}"
            ),
        )

    issues = validate_requested_mcp_server_ids(
        selection_snapshot,
        codex_options.mcp_server_ids,
    )
    if issues:
        joined = "; ".join(f"`{issue.server_id}` {issue.reason}" for issue in issues)
        raise HTTPException(
            status_code=422,
            detail=f"Rejected MCP server selections: {joined}",
        )
    return codex_options


from backend.app.api.message_outbox_routes import build_message_outbox_router
router.include_router(build_message_outbox_router(get_container, _validate_codex_options, not_an_agent_to_a_role))


# With its container: while it is held here, its id() is not reused by another.
_VOICE_MODE_SERVICES: dict[int, tuple[AppContainer, VoiceModeService]] = {}
_VOICE_MODE_DEFAULT_PROJECTS = {
    "encargado": "nienfos-platform",
    "vendedora": "nienfos-platform",
    "tesorero": "nienfos-gestion",
    "ingeniera": "nienfos-platform",
}


def _voice_mode_role_workspaces(settings) -> dict[str, str]:
    """Explicit settings win; otherwise use the Nienfos repos when present."""
    if settings.voice_mode_role_workspaces:
        return dict(settings.voice_mode_role_workspaces)
    projects_root = Path(settings.projects_root).expanduser()
    resolved: dict[str, str] = {}
    for role_id, project in _VOICE_MODE_DEFAULT_PROJECTS.items():
        candidate = projects_root / project
        if candidate.is_dir():
            resolved[role_id] = str(candidate)
    return resolved


def _voice_mode_service(container: AppContainer) -> VoiceModeService:
    if not container.settings.voice_mode_enabled:
        raise HTTPException(status_code=404, detail="Voice mode is disabled.")
    known = _VOICE_MODE_SERVICES.get(id(container))
    service = known[1] if known is not None else None
    if service is None:
        settings = container.settings
        role_workspaces = _voice_mode_role_workspaces(settings)
        summary_model = _voice_summary_model(settings)
        delegation = None
        if settings.voice_mode_delegation_enabled:
            delegation = DelegationService(
                message_service=container.message_service,
                state_path=settings.voice_mode_delegation_state_path,
                project_aliases=settings.voice_mode_project_aliases,
                platform_workspace=role_workspaces.get("ingeniera"),
                quick_model=summary_model,
                briefing_model=_voice_summary_model(settings, effort="low"),  # Bruno lo está esperando.
                owners=Owners(lambda: read_news_config(NEWS_CONFIG.expanduser()).get("duenos") or {}),
            )
        team_sync: list[TeamSourceSync] = []
        connectors = build_connectors(
            delegation=delegation,
            state_dir=Path(settings.voice_mode_state_path).parent,
            board_path=settings.voice_mode_delegation_state_path,
            sources=lambda: team_sync[0].health() if team_sync else [],
        )
        service = VoiceModeService(
            message_service=container.message_service,
            transcribe=container.audio_transcriber.transcribe,
            state_path=settings.voice_mode_state_path,
            role_workspaces=role_workspaces,
            language=settings.voice_mode_language,
            summary_model=summary_model,
            idle_rotation=timedelta(
                minutes=settings.voice_mode_idle_rotation_minutes
            ),
            delegation=delegation,
            connectors=connectors,
            mails=_mail_desk(settings),
            bridge_url=f"http://127.0.0.1:{settings.api_port}",
            speech_detector=(
                analyze_audio_file if settings.voice_mode_speech_guard else None
            ),
        )
        if drop_log_path() is None:
            configure_drop_log(
                Path(settings.voice_mode_state_path).parent / "logs" / "voice-drops.jsonl"
            )
        _VOICE_MODE_SERVICES[id(container)] = (container, service)
        _start_voice_rotation_loop(service)
        if delegation is not None:
            try:
                moved = delegation.settle_owners()
                service.settle_talks(moved)
            except Exception:
                logging.getLogger(__name__).exception("no pude repartir lo abierto")
            else:
                if moved:
                    logging.getLogger(__name__).warning("dueños: %s", ", ".join(f"{m['id']} {m['from']}→{m['to']}" for m in moved))
            if NEWS_CONFIG.expanduser().exists():
                _start_news(container, service, delegation)
            _attach_space(container, delegation)
            _start_permissions(container, service, delegation, lambda: team_sync[0].asking() if team_sync else team_sources())
            _start_voice_delegation_loop(service, delegation)
            team_sync.append(_start_team_source_loop(service, delegation))
    return service


def _mail_desk(settings) -> MailDesk | None:
    try:
        config = load_config() if config_path().exists() else {}
    except ConnectorError:
        return None
    return build_mail_desk(config, Path(settings.voice_mode_state_path).parent / "logs" / "correos-enviados.jsonl")


def _voice_summary_model(settings, effort: str | None = None):
    model = (settings.voice_mode_summary_model or "").strip()
    if not model:
        return None
    return ClaudeQuickModel(command=settings.claude_command, model=model, effort=effort).complete


def _start_voice_rotation_loop(service: VoiceModeService) -> None:
    def loop() -> None:
        while True:
            _voice_time.sleep(600)
            try:
                service.rotate_idle_sessions()
            except Exception:
                logging.getLogger(__name__).exception("voice session rotation failed")

    Thread(target=loop, name="voice-rotation", daemon=True).start()


def _start_voice_delegation_loop(
    service: VoiceModeService, delegation: DelegationService
) -> None:
    """Pins: watch every running execution chat, even with the app closed.

    Also compacts a role's session in the background once it launched an
    execution (the detail now lives in the execution chat).
    """

    def loop() -> None:
        while True:
            _voice_time.sleep(5)
            try:
                delegation.refresh()
            except Exception:
                logging.getLogger(__name__).exception("voice execution refresh failed")
            try:
                delegation.place_held()
            except Exception:
                logging.getLogger(__name__).exception("placing queued executions failed")
            try:
                service.compact_pending_sessions()
            except Exception:
                logging.getLogger(__name__).exception("voice session compaction failed")

    Thread(target=loop, name="voice-delegations", daemon=True).start()


def _start_news(container: AppContainer, service: VoiceModeService, delegation: DelegationService) -> None:
    """Sólo donde se configuró: los demás Bridges siguen igual que antes."""
    settings = container.settings
    desk = NoveltyDesk(
        path=Path(settings.voice_mode_state_path).parent / "novedades.sqlite3",
        delegation=delegation,
        push=push_event(settings.chat_store_path, service.any_role_session),
    )
    desk.budget = _start_budget(container, desk, delegation)
    if delegation is not None:
        # Con qué se comprueba si una decisión ya está resuelta (docs/resumen.md). «hechos»: comandos de sólo lectura de esta máquina.
        budget, settled = desk.budget, delegation.briefing.settled
        settled.facts.append(lambda: "" if not budget.active else "Lo automático (los trabajos que corren solos) está "
                             + ("en pausa: no arranca ninguno." if budget.paused else "activo, sin pausa: los trabajos automáticos están arrancando solos."))
        settled.outside = lambda: read_news_config(NEWS_CONFIG.expanduser()).get("hechos") or []
    desk.radar = _start_radar(container, desk)
    desk.hunt = _start_hunt(container, desk)
    desk.fixes = _start_fixes(container, desk, delegation)
    desk.cases = _start_cases(container, desk, delegation, service)
    others = desk.budget.waits
    desk.budget.waits = lambda item: desk.radar.waits(item) or others(item)
    held = desk.budget.holds
    try:
        desk.cloud = _start_cloud(container, desk, delegation)
    except Exception:  # Sin la nube el resto tiene que andar igual, y lo suyo espera en la cola.
        logging.getLogger(__name__).exception("cloud reviews did not start")
        desk.budget.runners.pop(CLOUD, None)
        desk.budget.away = None
        desk.budget.holds = lambda source: source in (CLOUD, JOIN) or held(source)
    desk.agenda = _start_agenda(container, desk)
    desk.reels = _start_reels(container, desk, service)
    service.attach_news(desk)

    def loop() -> None:
        while True:
            _voice_time.sleep(20)
            try:
                desk.tick()
            except Exception:
                logging.getLogger(__name__).exception("news tick failed")

    Thread(target=loop, name="voice-news", daemon=True).start()


def _start_agenda(container: AppContainer, desk: NoveltyDesk) -> PendingCalendar:
    """Los compromisos con fecha en Google Calendar. Sin «calendario_pendientes» en la configuración no hace nada. Va en su propio hilo:
    si Google tarda o se corta, la memoria y los avisos siguen."""
    agenda = PendingCalendar(memory=desk.memory, state=Path(container.settings.voice_mode_state_path).parent / "calendario-pendientes.json",
                             config=desk._config, notify=desk.inbox.receive, now=desk._now)

    def loop() -> None:
        while True:
            _voice_time.sleep(20)
            try:
                if done := agenda.tick():
                    logging.getLogger("novedades").info("calendario pendientes: %s", done)
            except Exception:
                logging.getLogger(__name__).exception("pending calendar tick failed")

    Thread(target=loop, name="pending-calendar", daemon=True).start()
    return agenda


def _start_radar(container: AppContainer, desk: NoveltyDesk) -> Radar:
    """El radar tecnológico. Sin «radar» en la configuración no lee nada. Lo que hay que pensar va a la cola del regulador."""
    url = f"http://127.0.0.1:{container.settings.api_port}"
    radar = Radar(path=Path(container.settings.voice_mode_state_path).parent / "radar.sqlite3", config=desk._config, now=desk._now, queue=desk.budget.add, state=desk.budget.state,
                  notify=desk.inbox.receive, url=url)
    desk.budget.guides["radar"] = RADAR_GUIDE.format(url=url)
    desk.budget.quiet, radar.used = radar.quiet, desk.budget.used
    platform = Path(container.settings.projects_root) / "nienfos-platform"
    # Lo que arma el radar mismo ya está entre sus fichas.
    radar.have = lambda: [*catalog_titles(platform), *(t for t in desk.budget.titles() if not t.startswith("Radar: "))]

    def loop() -> None:
        while True:
            _voice_time.sleep(300)
            try:
                radar.tick()
            except Exception:
                logging.getLogger(__name__).exception("radar tick failed")

    Thread(target=loop, name="tech-radar", daemon=True).start()
    return radar


def _start_hunt(container: AppContainer, desk: NoveltyDesk) -> Hunt:
    """La búsqueda propia. Sin «busqueda» en la configuración no hace nada. Buscar y armar son trabajos de la cola del regulador."""
    url, budget = f"http://127.0.0.1:{container.settings.api_port}", desk.budget
    hunt = Hunt(path=Path(container.settings.voice_mode_state_path).parent / "busqueda.sqlite3", config=desk._config, now=desk._now, governor=budget, memory=desk.memory,
                notify=desk.inbox.receive, radar_titles=desk.radar.titles, signals=desk.signals, radar_queries=desk.radar.queries, add_source=desk.radar.add_source,
                home=lambda: Path(container.settings.projects_root) / "nienfos-platform")
    hunt.owners = desk.owners
    hunt.factory = budget.runners[CANNED] = Factory(host=lambda: str(hunt.rule()["equipo_fabrica"]), brief=hunt.order)
    desk.radar.explored = lambda: hunt.active
    budget.apps |= {"radar": lambda _i: "plataforma", SEARCH: lambda _i: "plataforma", IDEA: hunt.app_of}
    budget.guides[SEARCH] = HUNT_GUIDE.format(url=url, canned=CANNED_SUPPORTS)
    budget.guides[IDEA] = HUNT_BUILD.format(url=url, excluded=", ".join(hunt.rule()["excluidos"]) or "los clientes")
    budget.silent, budget.holds, budget.seeks = {SEARCH, IDEA, CANNED}, hunt.holds, lambda: hunt.active

    def loop() -> None:
        while True:
            _voice_time.sleep(120)
            try:
                hunt.tick()
            except Exception:
                logging.getLogger(__name__).exception("hunt tick failed")

    Thread(target=loop, name="own-search", daemon=True).start()
    return hunt


def _start_fixes(container: AppContainer, desk: NoveltyDesk, delegation: DelegationService) -> Fixes:
    """Las fallas claras se corrigen solas en dev. Sin «correcciones» en la configuración no hace nada."""
    url, budget = f"http://127.0.0.1:{container.settings.api_port}", desk.budget
    fixes = Fixes(path=Path(container.settings.voice_mode_state_path).parent / "correcciones.sqlite3", config=desk._config, now=desk._now, governor=budget, delegation=delegation,
                  notify=desk.inbox.receive, home=lambda: Path(container.settings.projects_root) / "nienfos-platform", url=url)
    budget.apps[FIX] = fixes.app_of
    budget.guides[FIX], budget.waits = FIX_GUIDE.format(url=url), fixes.waits
    budget.silent, budget.guarded = {*budget.silent, FIX}, {FIX}
    delegation.work_rules, delegation.unfixed = fixes.work_rules, fixes.unfixed

    def loop() -> None:
        while True:
            _voice_time.sleep(30)
            try:
                fixes.tick()
            except Exception:
                logging.getLogger(__name__).exception("fixes tick failed")

    Thread(target=loop, name="own-fixes", daemon=True).start()
    return fixes


def _start_cases(container: AppContainer, desk: NoveltyDesk, delegation: DelegationService, service: VoiceModeService) -> GroupCases:
    """Lo que piden los clientes en sus grupos (docs/grupos-clientes.md). Sin «grupos» en la configuración no lee nada."""
    settings, state = container.settings, Path(container.settings.voice_mode_state_path).parent
    section = desk._config().get("grupos")
    section = section if isinstance(section, dict) else {}

    def published(worker: str) -> list[dict]:
        connectors = service.connectors
        return connectors.read("cloudflare", {"ver": "servicio", "servicio": worker})["datos"]["publicaciones"]

    def around(client: dict) -> list[str]:
        """Lo que el equipo ya hizo o está haciendo ahí, para no relevar como nuevo algo que ya está en marcha."""
        names, since = {str(client.get("proyecto")).casefold(), str(client.get("app")).casefold()}, (desk._now() - timedelta(days=14)).isoformat()
        works = [d for d in delegation.board() if (d.get("updated_at") or "") >= since and ((d.get("app") or "").casefold() in names or d["project"].casefold() in names and not d.get("app"))]
        lines = [f"- {d['updated_at'][:16]} · {d['status']}: {clean(d.get('request'), 220)} → {clean(d.get('question') or d.get('summary'), 220)}" for d in works[:12]]
        faults = [f for rows in ("en_curso", "preguntas", "corregidas") for f in desk.fixes.view()[rows] if f["app"].casefold() in names]
        return lines + [f"- falla {f['estado'].replace('_', ' ')}: {f['falla']}" for f in faults[:8]]

    minds = Minds(command=settings.claude_command, rule=lambda: cases.rule(), home=Path(section.get("copias") or "~/.cache/nienfos-grupos"),
                  transcribe=lambda path: container.audio_transcriber.transcribe(path, filename=path.name, language=settings.voice_mode_language),
                  video=getattr(container.audio_transcriber, "transcribe_video", None))
    cases = GroupCases(path=state / "casos-grupos.sqlite3", config=desk._config, now=desk._now, source=GroupSource(section), minds=minds, delegation=delegation, notify=desk.inbox.receive,
                       whatsapp=ReplyDesk(section), published=published, context=around, url=f"http://127.0.0.1:{settings.api_port}", near=lambda name: Path(settings.projects_root) / name)
    cases.done = desk.settle
    fixes, nudge = desk.fixes, delegation.unfixed
    fixes.cases = cases
    delegation.unfixed = lambda execution, content: cases.unfixed(execution, content) or nudge(execution, content)

    def loop() -> None:
        while True:
            _voice_time.sleep(20)
            try:
                cases.tick()
            except Exception:
                logging.getLogger(__name__).exception("group cases tick failed")

    Thread(target=loop, name="group-cases", daemon=True).start()
    return cases


def _start_cloud(container: AppContainer, desk: NoveltyDesk, delegation: DelegationService) -> Cloud:
    """Las revisiones del SDK en la nube de Claude Code. Sin «nube» en la configuración no manda nada (docs/nube.md)."""
    settings, budget = container.settings, desk.budget
    cloud = Cloud(path=Path(settings.voice_mode_state_path).parent / "nube.sqlite3", config=desk._config, now=desk._now, governor=budget, delegation=delegation, notify=desk.inbox.receive,
                  sessions=CloudSessions(command=settings.claude_command, mode=settings.claude_permission_mode), mirror=Mirror(Path.home() / ".cache/nienfos-nube/sdk.git"))
    cloud.url, cloud.names = f"http://127.0.0.1:{settings.api_port}", desk.owners.names
    budget.runners[CLOUD], budget.ordered, budget.away = cloud, cloud.ordered, cloud
    desk.hunt.cloud = desk.fixes.cloud = cloud.take  # Lo que arma la búsqueda y las fallas del SDK se programan allá, si está habilitado.
    waits = budget.waits
    budget.waits = lambda item: waits(item) or cloud.one_copy(item)
    budget.apps |= {CLOUD: lambda _i: "plataforma", JOIN: lambda _i: "plataforma"}
    budget.guides[JOIN] = JOIN_GUIDE.format(url=f"http://127.0.0.1:{settings.api_port}")
    budget.silent, budget.guarded = {*budget.silent, JOIN}, {*budget.guarded, JOIN}
    held = budget.holds
    budget.holds = lambda source: not cloud.active if source == CLOUD else held(source)

    def loop() -> None:
        while True:
            _voice_time.sleep(60)
            try:
                cloud.tick()
            except Exception:
                logging.getLogger(__name__).exception("cloud tick failed")

    Thread(target=loop, name="cloud-reviews", daemon=True).start()
    return cloud


def _start_reels(container: AppContainer, desk: NoveltyDesk, service: VoiceModeService) -> Reels:
    """Los reels para analizar con la Ingeniera. Sin «reels» en la configuración no hace nada (docs/reels.md)."""
    reels = Reels(path=Path(container.settings.voice_mode_state_path).parent / "reels.sqlite3", config=desk._config, now=desk._now, governor=desk.budget, voice=service,
                  notify=desk.inbox.receive, home=lambda: Path(container.settings.projects_root) / "nienfos-platform", push=team_push(container.settings.chat_store_path))

    def loop() -> None:
        while True:
            _voice_time.sleep(20)
            try:
                reels.tick()
            except Exception:
                logging.getLogger(__name__).exception("reels tick failed")

    Thread(target=loop, name="team-reels", daemon=True).start()
    return reels


def _start_budget(container: AppContainer, desk: NoveltyDesk, delegation: DelegationService) -> Governor:
    """El regulador de cupo. Sin «presupuesto» en la configuración queda apagado y no lanza nada."""
    messages, store = container.message_service, container.settings.chat_store_path

    def provider(session_id: str) -> str | None:
        session = messages.get_session(session_id)
        return ((session.provider_session_id if session else None) or "").rpartition(":")[2] or None

    def last_chat(skip: set[str]) -> datetime | None:
        """El último mensaje que mandó Bruno, sin contar los chats automáticos."""
        with sqlite3.connect(f"file:{store}?mode=ro", uri=True, timeout=10) as db:
            rows = db.execute("SELECT session_id, MAX(created_at) FROM messages WHERE role='user' AND author_type='human' "
                              "AND content NOT LIKE 'Aviso automático%' AND content NOT LIKE 'Llegó lo que esperaba:%' GROUP BY session_id ORDER BY 2 DESC LIMIT 60").fetchall()
        return next((datetime.fromisoformat(at) for session, at in rows if session not in skip), None)

    budget = Governor(
        path=Path(container.settings.voice_mode_state_path).parent / "presupuesto.sqlite3", delegation=delegation, config=desk._config,
        now=desk._now, notify=desk.inbox.receive, last_chat=last_chat, provider=provider,
        opportunities=desk.memory.opportunities, decide=desk.memory.decide,
        restarting=lambda: 999 if messages.backend_drain_status().requested else restart_waiting())

    def loop() -> None:
        while True:
            _voice_time.sleep(60)
            try:
                budget.tick()
            except Exception:
                logging.getLogger(__name__).exception("budget tick failed")

    Thread(target=loop, name="claude-budget", daemon=True).start()
    claude_usage_routes.budget_view = lambda: budget.view(short=True) if budget.active else None
    return budget


def _attach_space(container: AppContainer, delegation: DelegationService) -> None:
    """Falta lugar: lo nuevo va a otra máquina o espera. Terminó: se borran sus copias (docs/espacio.md)."""
    messages = container.message_service

    def finished(record: dict) -> None:
        session = messages.get_session(record["session_id"])
        close_copies(str(getattr(session, "provider_session_id", None) or "").rsplit(":", 1)[-1])

    def fleet() -> tuple[dict, dict, str | None]:
        hosts, rules = load_fleet_config()
        return hosts, rules, self_host(hosts)

    delegation.on_finished = finished
    try:
        alone = len(fleet()[0]) < 2
    except (OSError, ValueError, KeyError):
        return
    if team_declaration()["home"] and not alone:
        delegation.placement = Placement(
            fleet=fleet, team=remote_team, config=lambda: read_news_config(NEWS_CONFIG.expanduser()).get("ejecuciones") or {})


def _start_permissions(container: AppContainer, service: VoiceModeService, delegation: DelegationService, sources: Callable[[], list]) -> None:
    """Lo que un agente le pide a Bruno: avisa en el momento y se contesta desde Pendientes, también lo de las otras máquinas."""
    messages, settings = container.message_service, container.settings

    def about(session_id: str) -> dict:
        d = next((d for d in delegation.board() if d["session_id"] == session_id and not d["origin_host"]), None)
        return {"project": d["project_name"], "role_id": d["role"], "automatic": d["automatic"]} if d else {}

    home = team_declaration()["home"]
    # Avisa un solo Bridge, el que tiene a Equipo. Los demás llevan la cuenta de lo suyo para que él la lea.
    ring = {"notify": permission_push(settings.chat_store_path, service.any_role_session), "forget": permission_push_off(settings.chat_store_path)} if home else {}
    desk = PermissionDesk(
        path=Path(settings.voice_mode_state_path).parent / "permisos.sqlite3", waiting=messages.waiting_cards, respond=messages.respond_interaction,
        about=about, sources=sources, quiet=is_quiet, **ring)
    delegation.on_unanswered = desk.skipped
    service.permissions = desk

    def loop() -> None:
        while True:
            _voice_time.sleep(5)
            try:
                desk.tick()
            except Exception:
                logging.getLogger(__name__).exception("permission desk tick failed")

    Thread(target=loop, name="voice-permissions", daemon=True).start()


def _permission_desk(container: AppContainer) -> PermissionDesk:
    desk = getattr(_voice_mode_service(container), "permissions", None)
    if desk is None:
        raise HTTPException(status_code=404, detail="Los permisos no se juntan en esta máquina.")
    return desk


@router.get("/voice/permissions")
async def list_permissions(container: AppContainer = Depends(get_container)) -> dict:
    """What waits for Bruno (permissions, questions, plans) on every machine, and what went on without an answer."""
    return await run_in_threadpool(_permission_desk(container).view)


@router.post("/voice/permissions/{ask_id}", dependencies=[Depends(only_bruno)])
async def answer_permission(ask_id: str, payload: InteractionDecisionRequest, container: AppContainer = Depends(get_container)) -> dict:
    """Bruno's tap, delivered to the machine where the agent runs."""
    desk = _permission_desk(container)
    try:
        answered = await run_in_threadpool(desk.answer, ask_id, payload.model_dump(exclude_none=True))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Ese pedido no existe.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not answered:
        raise HTTPException(status_code=409, detail="Ese pedido ya no estaba esperando respuesta.")
    return {"id": ask_id, "answered": True}


def _start_team_source_loop(
    service: VoiceModeService, delegation: DelegationService
) -> TeamSourceSync:
    """Equipo vive en un solo Bridge: ése trae los pendientes de los otros."""
    sync = TeamSourceSync(delegation=delegation, voice=service)

    def loop() -> None:
        while True:
            _voice_time.sleep(10)
            try:
                sync.run()
            except Exception:
                logging.getLogger(__name__).exception("team sources sync failed")

    Thread(target=loop, name="voice-team-sources", daemon=True).start()
    return sync


def start_team_home(container: AppContainer) -> None:
    """The home of Equipo brings what other machines have pending from the start,
    before anybody opens the app. Elsewhere voice mode starts on first use."""
    if container.settings.voice_mode_enabled and team_sources():
        _voice_mode_service(container)


def _voice_delegation(container: AppContainer) -> DelegationService:
    delegation = _voice_mode_service(container).delegation
    if delegation is None:
        raise HTTPException(status_code=404, detail="Delegation is disabled.")
    return delegation


def _voice_turn_response(turn) -> VoiceTurnResponse:
    return VoiceTurnResponse(
        role_id=turn.role.id,
        role_name=turn.role.name,
        role_source=turn.role_source,
        voice=turn.role.voice,
        color_hex=turn.role.color_hex,
        transcript=turn.transcript,
        message=turn.message,
        session_id=turn.session_id,
        job_id=turn.job_id,
        delegation_action=turn.delegation_action,
        delegation_id=turn.delegation_id,
        replaces_job_id=getattr(turn, "replaces_job_id", None),
        steered=turn.steered,
        message_id=turn.message_id,
        attachments=turn.attachments,
    )


@router.get("/voice/team")
async def get_voice_team(container: AppContainer = Depends(get_container)) -> dict:
    """Whether Equipo lives on this Bridge, and which machine this is."""
    if not container.settings.voice_mode_enabled:
        raise HTTPException(status_code=404, detail="Voice mode is disabled.")
    return await run_in_threadpool(team_declaration)


@router.get("/voice/roles", response_model=list[VoiceRoleResponse])
async def list_voice_roles(
    container: AppContainer = Depends(get_container),
) -> list[VoiceRoleResponse]:
    service = _voice_mode_service(container)
    roles = await run_in_threadpool(service.roles)
    return [
        VoiceRoleResponse(**role, features=["attachments", "steering", "rich", "heard"])
        for role in roles
    ]


@router.get("/voice/history", response_model=VoiceHistoryResponse)
async def get_voice_history(
    role: str | None = None,
    limit: int = Query(default=40, ge=1, le=80),
    rich: bool = False,
    container: AppContainer = Depends(get_container),
) -> VoiceHistoryResponse:
    """The last lines of each role's chat (or only [role]'s), newest last."""
    service = _voice_mode_service(container)
    if role is not None and role_by_id(role) is None:
        raise HTTPException(status_code=422, detail="Rol desconocido.")
    chats = await run_in_threadpool(lambda: service.history(role_id=role, limit=limit, rich=rich))
    return VoiceHistoryResponse(roles=chats)


@router.post("/voice/turn", response_model=VoiceTurnResponse, status_code=202, dependencies=[Depends(only_bruno)])
async def post_voice_turn(
    audio: UploadFile = File(...),
    role_id: str | None = Form(default=None),
    output: str | None = Form(default=None),
    continues: str | None = Form(default=None),
    voiced_ms: int | None = Form(default=None),
    own_chat: bool = Form(default=False),
    rich: bool = Form(default=False),
    client_id: str | None = Form(default=None, max_length=200),
    container: AppContainer = Depends(get_container),
) -> VoiceTurnResponse:
    service = _voice_mode_service(container)
    temp_path = await _store_uploaded_audio(
        audio,
        max_bytes=container.settings.audio_max_upload_bytes,
    )
    try:
        turn = await run_in_threadpool(
            service.submit_audio,
            str(temp_path),
            filename=audio.filename or temp_path.name,
            content_type=audio.content_type,
            forced_role_id=role_id,
            output=output,
            continues=continues,
            client_voiced_ms=voiced_ms,
            own_chat=own_chat,
            rich=rich,
            client_id=client_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AudioTranscriptionUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AudioTranscriptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        temp_path.unlink(missing_ok=True)
        await audio.close()
    return _voice_turn_response(turn)


@router.post(
    "/voice/turn/attachments", response_model=VoiceTurnResponse, status_code=202,
    dependencies=[Depends(only_bruno)],
)
async def post_voice_turn_attachments(
    attachments: list[UploadFile] = File(default=[]),
    voice_note: UploadFile | None = File(default=None),
    text: str | None = Form(default=None),
    role_id: str | None = Form(default=None),
    output: str | None = Form(default=None),
    own_chat: bool = Form(default=False),
    rich: bool = Form(default=False),
    steer: bool = Form(default=False),
    client_id: str | None = Form(default=None, max_length=200),
    container: AppContainer = Depends(get_container),
) -> VoiceTurnResponse:
    """What Bruno sends from the composer of a role's chat: photos, files and a
    voice note. The note is Bruno talking; an audio among [attachments] is only
    a file (its words are never an order)."""
    service = _voice_mode_service(container)
    settings = container.settings
    stored: list[_StoredUpload] = []
    note_path: Path | None = None
    options = {
        "forced_role_id": role_id,
        "output": output,
        "own_chat": own_chat,
        "rich": rich,
        "steer": steer,
        "client_id": client_id,
    }
    try:
        if attachments:
            stored = await _store_uploaded_files(
                attachments,
                max_bytes=settings.document_max_upload_bytes,
                default_filename="attachment-upload.bin",
                size_limit_label="Attachment",
            )
        files = [
            AttachmentInput(
                path=str(item.path), filename=item.filename, content_type=item.content_type
            )
            for item in stored
        ]
        if voice_note is not None:
            note_path = await _store_uploaded_audio(
                voice_note, max_bytes=settings.audio_max_upload_bytes
            )
            turn = await run_in_threadpool(
                service.submit_audio,
                str(note_path),
                filename=voice_note.filename or note_path.name,
                content_type=voice_note.content_type,
                text=text,
                attachments=files,
                **options,
            )
        else:
            turn = await run_in_threadpool(
                service.submit_text, text or "", attachments=files, **options
            )
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except AudioTranscriptionUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (AudioTranscriptionError, DocumentProcessingError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if note_path is not None:
            note_path.unlink(missing_ok=True)
        # The turn keeps its own copies (they stay readable in the history).
        _cleanup_stored_uploads(stored)
        for upload in [*attachments, *([voice_note] if voice_note else [])]:
            await upload.close()
    return _voice_turn_response(turn)


_VOICE_STREAMS: dict[int, VoiceStreamService] = {}


def _voice_stream_service(container: AppContainer) -> VoiceStreamService:
    _voice_mode_service(container)  # 404 when voice mode is disabled
    service = _VOICE_STREAMS.get(id(container))
    if service is None:
        service = VoiceStreamService(
            transcribe=container.audio_transcriber.transcribe,
            language=container.settings.voice_mode_language,
            speech_detector=(
                analyze_pcm if container.settings.voice_mode_speech_guard else None
            ),
        )
        _VOICE_STREAMS[id(container)] = service
    return service


async def _voice_stream_body(request: Request, container: AppContainer) -> bytes:
    body = await request.body()
    if len(body) > container.settings.audio_max_upload_bytes:
        raise HTTPException(status_code=413, detail="Audio chunk too large.")
    return body


@router.post("/voice/stream", status_code=201)
async def open_voice_stream(
    container: AppContainer = Depends(get_container),
) -> dict:
    """Start streaming one utterance as raw PCM16 mono 16 kHz."""
    service = _voice_stream_service(container)
    return {"stream_id": service.open(), "sample_rate": VOICE_STREAM_SAMPLE_RATE}


@router.post("/voice/stream/{stream_id}/audio")
async def append_voice_stream(
    stream_id: str,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> dict:
    service = _voice_stream_service(container)
    body = await _voice_stream_body(request, container)
    try:
        return service.append(stream_id, body)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Voice stream not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/voice/stream/{stream_id}/finish",
    response_model=VoiceTurnResponse,
    status_code=202,
    dependencies=[Depends(only_bruno)],
)
async def finish_voice_stream(
    stream_id: str,
    request: Request,
    role_id: str | None = None,
    output: str | None = None,
    continues: str | None = None,
    voiced_ms: int | None = None,
    own_chat: bool = False,
    rich: bool = False,
    client_id: str | None = Query(default=None, max_length=200),
    container: AppContainer = Depends(get_container),
) -> VoiceTurnResponse:
    voice = _voice_mode_service(container)
    service = _voice_stream_service(container)
    body = await _voice_stream_body(request, container)
    try:
        transcript = await run_in_threadpool(
            lambda: service.finish(stream_id, body, client_voiced_ms=voiced_ms)
        )
        from_owner = await _owner_said(request, voice, transcript)
        turn = await run_in_threadpool(
            lambda: voice.submit_text(
                transcript, forced_role_id=role_id, output=output, continues=continues,
                own_chat=own_chat, rich=rich, client_id=client_id, from_owner=from_owner,
            )
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Voice stream not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AudioTranscriptionUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AudioTranscriptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _voice_turn_response(turn)


@router.delete("/voice/stream/{stream_id}", status_code=204)
async def cancel_voice_stream(
    stream_id: str,
    container: AppContainer = Depends(get_container),
) -> Response:
    _voice_stream_service(container).cancel(stream_id)
    return Response(status_code=204)


@router.get("/voice/jobs/{job_id}", response_model=VoiceJobResponse)
async def get_voice_job(
    job_id: str,
    rich: bool = False,
    known_activities: str | None = None,
    container: AppContainer = Depends(get_container),
) -> VoiceJobResponse:
    service = _voice_mode_service(container)
    view = await run_in_threadpool(
        lambda: service.job_view(job_id, rich=rich, known_activities=known_activities)
    )
    if view is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return VoiceJobResponse(**view)


@router.post("/voice/jobs/{job_id}/heard", status_code=204)
async def post_voice_job_heard(
    job_id: str,
    payload: VoiceHeardRequest,
    container: AppContainer = Depends(get_container),
) -> Response:
    """Hasta dónde escuchó Bruno el resumen: lo que se cortó antes de terminar sigue pendiente."""
    delegation = _voice_delegation(container)
    await run_in_threadpool(lambda: delegation.briefing.heard(job_id, payload.letters, done=payload.done))
    return Response(status_code=204)


async def _owner_said(request: Request, service: VoiceModeService, text: str) -> bool:
    """Si lo mandó el teléfono de Bruno. Sólo importa para un sí o un no debajo de un correo o de un caso; al resto no se le suma espera."""
    if service.mails is None or len(text) >= 40:
        return False
    return await run_in_threadpool(from_owner_phone, request.scope, service.mails.phones) and not await request.is_disconnected()


@router.post("/voice/turn/text", response_model=VoiceTurnResponse, status_code=202, dependencies=[Depends(only_bruno)])
async def post_voice_turn_text(
    payload: VoiceTextTurnRequest,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> VoiceTurnResponse:
    service = _voice_mode_service(container)
    from_owner = await _owner_said(request, service, payload.text)
    try:
        turn = await run_in_threadpool(
            service.submit_text,
            payload.text,
            forced_role_id=payload.role_id,
            output=payload.output,
            origin=payload.origin,
            continues=payload.continues,
            own_chat=payload.own_chat,
            rich=payload.rich,
            steer=payload.steer,
            client_id=payload.client_id,
            from_owner=from_owner,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _voice_turn_response(turn)


class RoleMailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_id: str
    # Con «novedad», lo que no se manda sale del correo que ya traía ese aviso.
    novedad: str | None = None
    para: list[str] = []
    cc: list[str] = []
    cco: list[str] = []
    asunto: str = ""
    texto: str = ""
    adjuntos: list[str] = []


@router.post("/voice/mails", status_code=201)
async def prepare_role_mail(
    payload: RoleMailRequest, request: Request, container: AppContainer = Depends(get_container),
) -> dict:
    """A role prepares a mail. There is no endpoint to send it: only Bruno's «Sí, envialo» does."""
    _only_this_machine(request)
    service = _voice_mode_service(container)
    fields = payload.model_dump()
    try:
        return await run_in_threadpool(lambda: service.prepare_mail(fields.pop("role_id"), **fields))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except MailRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class RoleExpenseAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_id: str = "tesorero"
    que: str
    de: str


@router.post("/voice/gastos")
async def answer_role_expense(
    payload: RoleExpenseAnswer, request: Request, container: AppContainer = Depends(get_container),
) -> dict:
    """«Nienfos» o «mío», only right after Bruno said so."""
    _only_this_machine(request)
    service = _voice_mode_service(container)
    try:
        return {"ok": await run_in_threadpool(service.expense_answer, payload.role_id, payload.que, payload.de)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BadQuery as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/voice/drops", status_code=204)
async def post_voice_drop(
    payload: VoiceDropReport,
    container: AppContainer = Depends(get_container),
) -> Response:
    """The phone discarded (or lost) something Bruno said: metrics only, no audio."""
    _voice_mode_service(container)  # 404 when voice mode is disabled
    log_drop(
        payload.reason,
        source="phone",
        dropped=payload.dropped,
        recorded_ms=payload.recorded_ms,
        voiced_ms=payload.voiced_ms,
        level_db=payload.level_db,
        noise_floor_db=payload.noise_floor_db,
        app_build=payload.app_build,
        mode=payload.mode,
        detail=payload.detail,
    )
    return Response(status_code=204)


@router.get("/voice/board")
async def get_voice_board(
    container: AppContainer = Depends(get_container),
) -> dict:
    delegation = _voice_delegation(container)
    items = await run_in_threadpool(delegation.board)
    cloud = _voice_mode_service(container).news.cloud if _voice_mode_service(container).news is not None else None
    # Lo que corre en la nube no es una ejecución de este Bridge (no tiene chat): va aparte, con la misma forma.
    return {"items": items} | ({"nube": await run_in_threadpool(cloud.work)} if cloud is not None and cloud.configured else {})


def _role_connectors(container: AppContainer) -> RoleConnectors:
    connectors = _voice_mode_service(container).connectors
    if connectors is None:
        raise HTTPException(status_code=404, detail="Los conectores no están configurados en esta máquina.")
    return connectors


@router.get("/voice/connectors")
async def list_role_connectors(
    probar: str | None = None,
    container: AppContainer = Depends(get_container),
) -> dict:
    """Read-only data sources of the roles: works, fails or about to expire, and why."""
    connectors = _role_connectors(container)
    items = await run_in_threadpool(connectors.check if probar == "si" else connectors.status)
    return {"conectores": items}


@router.get("/voice/connectors/{connector_id}")
async def read_role_connector(
    connector_id: str,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> JSONResponse:
    """One read. 503 with the reason when it could not be read, never an empty list."""
    connectors = _role_connectors(container)
    if connector_id not in connectors.ids:
        raise HTTPException(status_code=404, detail=f"Conectores: {', '.join(connectors.ids)}.")
    try:
        answer = await run_in_threadpool(connectors.read, connector_id, dict(request.query_params))
    except BadQuery as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return JSONResponse(answer, status_code=200 if answer["ok"] else 503,
                        headers={"Cache-Control": "no-store"})


def _news_desk(container: AppContainer) -> NoveltyDesk:
    desk = _voice_mode_service(container).news
    if desk is None:
        raise HTTPException(status_code=404, detail="Las novedades no están activadas en esta máquina.")
    return desk


def _only_this_machine(request: Request) -> None:
    """Lo entrega el detector de esta misma máquina; por la red privada no se puede."""
    host = request.client.host if request.client else ""
    if host not in {"127.0.0.1", "::1"} or request.headers.get("x-forwarded-for"):
        raise HTTPException(status_code=403, detail="Sólo desde esta máquina.")


@router.post("/voice/novelties")
async def receive_novelties(
    payload: dict, request: Request, container: AppContainer = Depends(get_container),
) -> dict:
    _only_this_machine(request)
    try:
        return await run_in_threadpool(_news_desk(container).inbox.receive, payload)
    except (BadNews, KeyError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="Formato de novedades inválido.") from exc


@router.post("/voice/novelties/estado")
async def report_novelties(
    payload: dict, request: Request, container: AppContainer = Depends(get_container),
) -> dict:
    _only_this_machine(request)
    _news_desk(container).report(payload)
    return {"ok": True}


@router.get("/voice/novelties/estado")
async def get_novelties_status(container: AppContainer = Depends(get_container)) -> dict:
    """Which sources are being watched, which one fails and what the model spent today."""
    return _news_desk(container).status()


@router.get("/voice/novelties")
async def list_novelties(
    rol: str | None = None, horas: int = Query(24, ge=1, le=720), registro: str | None = None,
    container: AppContainer = Depends(get_container),
) -> dict:
    """What happened, what is missing and what comes next, already told or not."""
    if rol is not None and rol not in VOICE_DELEGATION_ROLES:
        raise HTTPException(status_code=422, detail="Rol desconocido.")
    desk = _news_desk(container)
    out = await run_in_threadpool(lambda: desk.inbox.view(role=rol, hours=horas, log=registro == "si"))
    return {"nota": EXTERNAL_NOTE, "detector": desk.status()["detector"], **out}


@router.put("/voice/novelties/temas")
async def prefer_novelties(payload: NoveltyTopicRequest, container: AppContainer = Depends(get_container)) -> dict:
    """«De esto no me avises más» / «avisame siempre»: only when Bruno asked for it."""
    desk = _news_desk(container)
    try:
        await run_in_threadpool(_voice_mode_service(container).news_preference, payload.role)
        return {"preferencias": await run_in_threadpool(desk.inbox.prefer, payload.tema, payload.valor)}
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc


@router.post("/voice/novelties/{novelty_id}/{action}")
async def answer_novelty(
    novelty_id: str, action: Literal["confirmar", "deshacer", "descartar"], payload: NoveltyAnswerRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    """Closed list of actions. Confirming or undoing needs Bruno's explicit order (409 otherwise)."""
    desk = _news_desk(container)

    def run() -> dict:
        if desk.is_closing(novelty_id):
            # Cerrar o reabrir un pendiente pide las mismas palabras que en la memoria: un «sí» suelto no alcanza.
            if words := desk.closing_order(novelty_id, action):
                _voice_mode_service(container).memory_order(payload.role, words)
            return desk.answer_closing(novelty_id, done=action == "confirmar")
        if action == "descartar":
            return desk.discard(novelty_id)
        _voice_mode_service(container).news_order(payload.role, novelty_id if action == "confirmar" else None)
        if action == "deshacer":
            return desk.undo(novelty_id)
        return desk.confirm(novelty_id, start=payload.start, title=payload.title)

    try:
        return await run_in_threadpool(run)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Esa novedad ya no está.") from exc
    except ConnectorError as exc:
        raise HTTPException(status_code=503, detail=exc.reason) from exc
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc


def _commitment_view(c: dict) -> dict:
    return {"id": c["id"], "quien": c["who"], "a_quien": c["to_whom"], "que": c["what"], "cuando": c["due"], "tipo": c["kind"],
            "nuestro": c["mine"], "estado": c["state"], "de_donde": c["origin"], "fuente": c["source"], "paso": c["step"],
            "evidencia": c["evidence"], "anotado": c["created"]}


def _memory_call(run):
    try:
        return run()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Eso ya no está en la memoria.") from exc
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc


@router.get("/voice/memory")
async def get_memory(sobre: str | None = Query(None, max_length=80), container: AppContainer = Depends(get_container)) -> dict:
    """Commitments, people and preferences about someone (or every open commitment)."""
    memory = _news_desk(container).memory

    def run() -> dict:
        closed = [c for c in memory.commitments(state="cumplido", about=sobre, days=14)][:10]
        seems = _news_desk(container).seems_done()
        return {"nota": EXTERNAL_NOTE, "compromisos": [_commitment_view(c) | {"parece_cumplido": seems.get(c["id"])} for c in memory.commitments(about=sobre)],
                "cumplidos_hace_poco": [_commitment_view(c) for c in closed],
                "personas": [{"nombre": p["name"], "ultimo_contacto": p["last_at"], "por": p["channel"], "en_que_quedaron": p["line"],
                              "nota": p["note"]} for p in memory.people(sobre, 12 if sobre else 30)],
                "preferencias": [{"id": p["id"], "tema": p["topic"], "veredicto": p["verdict"], "motivo": p["reason"]}
                                 for p in memory.preferences(sobre)[:30]]}
    return await run_in_threadpool(run)


@router.get("/voice/commitments")
async def list_commitments(container: AppContainer = Depends(get_container)) -> dict:
    return {"compromisos": await run_in_threadpool(_news_desk(container).memory.commitments)}


@router.get("/voice/commitments/calendario")
async def pending_calendar(container: AppContainer = Depends(get_container)) -> dict:
    """Whether the «Nienfos pendientes» calendar is up to date with the memory."""
    agenda = _news_desk(container).agenda
    if agenda is None:
        raise HTTPException(status_code=404, detail="Este Bridge no tiene el calendario de pendientes.")
    return agenda.status()


@router.post("/voice/commitments", status_code=201)
async def add_commitment(payload: CommitmentRequest, container: AppContainer = Depends(get_container)) -> dict:
    """A role writes down what Bruno said in the talk. Duplicates and deleted ones are not saved again."""
    desk = _news_desk(container)
    if not payload.quien or not payload.que:
        raise HTTPException(status_code=422, detail="Falta quién o qué.")

    def run() -> dict:
        saved = desk.memory.commit(who=payload.quien, to=payload.a_quien or "", what=payload.que, due=payload.cuando, kind=payload.tipo,
                                   source="equipo", origin="charla con el equipo", step=payload.paso or "",
                                   role=payload.role if payload.role in VOICE_DELEGATION_ROLES else "encargado")
        return {"guardado": saved is not None, "compromiso": _commitment_view(saved) if saved else None}
    return await run_in_threadpool(_memory_call, run)


@router.put("/voice/commitments/{commitment_id}")
async def correct_commitment(commitment_id: str, payload: CommitmentRequest, container: AppContainer = Depends(get_container)) -> dict:
    desk = _news_desk(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(payload.role, "corregir")
        changes = {k: v for k, v in (("who", payload.quien), ("to_whom", payload.a_quien), ("what", payload.que), ("step", payload.paso)) if v}
        if "cuando" in payload.model_fields_set:
            changes["due"] = payload.cuando
        done = desk.memory.correct(commitment_id, **changes)
        desk.remind()
        return _commitment_view(done)
    return await run_in_threadpool(_memory_call, run)


@router.post("/voice/commitments/{commitment_id}/{action}")
async def close_commitment(commitment_id: str, action: Literal["cumplir", "reabrir"], payload: CommitmentRequest,
                           container: AppContainer = Depends(get_container)) -> dict:
    desk = _news_desk(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(payload.role, action)
        done = desk.memory.fulfil(commitment_id, payload.evidencia or "Lo dijo Bruno") if action == "cumplir" else desk.memory.reopen(commitment_id)
        desk.remind()
        return _commitment_view(done)
    return await run_in_threadpool(_memory_call, run)


def _said_role(role: str | None, payload: dict | None) -> str | None:
    """El rol que pide borrar puede venir en la dirección o en el cuerpo: los roles lo mandan de las dos formas."""
    return role or (payload.get("role") if isinstance(payload, dict) and isinstance(payload.get("role"), str) else None)


@router.delete("/voice/commitments/{commitment_id}")
async def delete_commitment(commitment_id: str, role: str | None = None, payload: dict | None = Body(None), container: AppContainer = Depends(get_container)) -> dict:
    desk = _news_desk(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(_said_role(role, payload), "borrar")
        desk.memory.forget_commitment(commitment_id)
        desk.remind()
        return {"ok": True, "deshacer": f"POST /voice/commitments/{commitment_id}/reabrir"}
    return await run_in_threadpool(_memory_call, run)


@router.put("/voice/memory/personas")
async def note_person(payload: MemoryPersonRequest, container: AppContainer = Depends(get_container)) -> dict:
    desk = _news_desk(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(payload.role, "recordar")
        saved = desk.memory.note(payload.nombre, payload.nota or "")
        return {"nombre": saved["name"], "nota": saved["note"]}
    return await run_in_threadpool(_memory_call, run)


@router.delete("/voice/memory/personas")
async def forget_person(nombre: str = Query(min_length=2, max_length=60), role: str | None = None, payload: dict | None = Body(None),
                        container: AppContainer = Depends(get_container)) -> dict:
    desk = _news_desk(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(_said_role(role, payload), "borrar")
        return {"borradas": desk.memory.forget_person(nombre), "compromisos_abiertos": len(desk.memory.concerning([nombre]))}
    return await run_in_threadpool(_memory_call, run)


@router.post("/voice/memory/preferencias", status_code=201)
async def save_preference(payload: MemoryPreferenceRequest, container: AppContainer = Depends(get_container)) -> dict:
    desk = _news_desk(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(payload.role, "preferir")
        return desk.memory.prefer(payload.tema, payload.veredicto, payload.motivo)
    return await run_in_threadpool(_memory_call, run)


@router.delete("/voice/memory/preferencias/{preference_id}")
async def forget_preference(preference_id: str, role: str | None = None, payload: dict | None = Body(None), container: AppContainer = Depends(get_container)) -> dict:
    desk = _news_desk(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(_said_role(role, payload), "borrar")
        return {"borradas": desk.memory.forget_preference(preference_id)}
    return await run_in_threadpool(_memory_call, run)


def _opportunity_view(o: dict) -> dict:
    return {"id": o["id"], "titulo": o["title"], "tipo": o["kind"], "por_que": o["why"], "evidencia": o["evidence"], "esfuerzo": o["effort"],
            "primer_paso": o["step"], "rol": o["role"], "estado": o["state"], "motivo": o["reason"], "propuesta": o["created"]}


def _calling_chat(container: AppContainer) -> Callable[[], str | None]:
    """El chat del agente que llama; vacío si es un agente y no se sabe cuál; ``None`` si no es ninguno. Se arma en el pedido y se mira después: tarda."""
    folder, scope = str(agents_folder(container.settings)), CALLER.get()

    def caller() -> str | None:
        line = agent_line(scope, folder)
        job = container.message_service.get_job(agent_job(line, folder)) if line else None
        return None if line is None else job.session_id if job else ""
    return caller


def _budget(container: AppContainer) -> Governor:
    budget = _news_desk(container).budget
    if budget is None:
        raise HTTPException(status_code=404, detail="El regulador de cupo no está en esta máquina.")
    return budget


@router.get("/voice/budget")
async def get_budget(container: AppContainer = Depends(get_container)) -> dict:
    """What is left today for chats and for automatic work, what is running and what comes next."""
    budget, hunt, fixes, cloud = _budget(container), _news_desk(container).hunt, _news_desk(container).fixes, _news_desk(container).cloud
    return await run_in_threadpool(lambda: budget.view() | ({"busqueda": hunt.status()} if hunt is not None else {}) | ({"correcciones": fixes.view()} if fixes is not None else {})
                                   | ({"nube": cloud.view()} if cloud is not None and cloud.configured else {}))


@router.post("/voice/budget/cola", status_code=201)
async def add_budget_work(payload: BudgetWorkRequest, request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """Asked by Bruno to a role, or by an execution he ordered (``origen``)."""
    budget = _budget(container)
    if payload.origen:
        _only_this_machine(request)
    caller = _calling_chat(container)

    def run() -> dict:
        if payload.origen:
            budget.check_origin(payload.origen, caller())
        else:
            _voice_mode_service(container).budget_order(payload.role, "cola")
        return budget.add(title=payload.titulo, why=payload.por_que, evidence=payload.evidencia, size=payload.tamano, done=payload.terminado,
                          project=payload.proyecto, kind=payload.clase)
    return await run_in_threadpool(_memory_call, run)


@router.post("/voice/budget/{action}")
async def switch_budget(action: Literal["pausar", "seguir"], payload: BudgetRequest, container: AppContainer = Depends(get_container)) -> dict:
    """Pausing is always allowed; starting again needs Bruno to ask for it."""
    budget = _budget(container)

    def run() -> dict:
        if action == "pausar":
            budget.pause(stop=payload.frenar)
        else:
            _voice_mode_service(container).budget_order(payload.role, "seguir")
            budget.resume()
        return budget.view(short=True)
    return await run_in_threadpool(_memory_call, run)


@router.post("/voice/budget/cola/{work_id}/{action}")
async def change_budget_work(work_id: str, action: Literal["primero", "sacar", "reintentar"], payload: BudgetRequest,
                             container: AppContainer = Depends(get_container)) -> dict:
    budget = _budget(container)

    def run() -> dict:
        _voice_mode_service(container).budget_order(payload.role, action)
        return budget.change(work_id, action)
    return await run_in_threadpool(_memory_call, run)


def _radar(container: AppContainer) -> Radar:
    radar = _news_desk(container).radar
    if radar is None:
        raise HTTPException(status_code=404, detail="El radar no está en esta máquina.")
    return radar


def _radar_worker(request: Request, container: AppContainer) -> None:
    """Entrega esta máquina, o la otra de la flota mientras corre ahí el trabajo del radar (docs/presupuesto.md)."""
    try:
        _only_this_machine(request)
    except HTTPException:
        if not request.client or request.headers.get("x-forwarded-for") or not _budget(container).runs_from("radar", request.client.host):
            raise


@router.get("/voice/radar")
async def get_radar(todo: bool = False, container: AppContainer = Depends(get_container)) -> dict:
    """What is new in technology: adopted, being tried, watched, and which sources could not be read."""
    radar = _radar(container)
    return await run_in_threadpool(lambda: radar.view(everything=todo))


@router.get("/voice/radar/novedades")
async def get_radar_news(container: AppContainer = Depends(get_container)) -> dict:
    radar = _radar(container)
    return {"novedades": await run_in_threadpool(radar.pending)}


@router.post("/voice/radar/leer")
async def read_radar(request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """The daily read, now. Only from this machine; no model involved."""
    _only_this_machine(request)
    radar = _radar(container)
    return await run_in_threadpool(lambda: radar.read(everything=True))


@router.post("/voice/radar/fichas", status_code=201)
async def deliver_radar(request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    await run_in_threadpool(_radar_worker, request, container)
    radar = _radar(container)
    try:
        return await run_in_threadpool(radar.deliver, payload)
    except (BadCard, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/voice/radar/fichas/{card_id}")
async def settle_radar_card(card_id: str, request: Request, payload: RadarOutcomeRequest, container: AppContainer = Depends(get_container)) -> dict:
    await run_in_threadpool(_radar_worker, request, container)
    radar = _radar(container)
    try:
        return await run_in_threadpool(lambda: radar.settle(card_id, payload.estado, payload.resultado, link=payload.enlace.strip(), lack=payload.falta, lack_link=payload.enlace_falta.strip()))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Esa ficha no existe.") from exc
    except BadCard as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/voice/radar/fuentes")
async def change_radar_source(payload: RadarSourceRequest, container: AppContainer = Depends(get_container)) -> dict:
    radar = _radar(container)

    def run() -> dict:
        _voice_mode_service(container).budget_order(payload.role, "fuente")
        if payload.accion == "sumar":
            return {"fuente": radar.add_source(name=payload.nombre, kind=payload.tipo or "", url=payload.url or "", front=payload.frente or "otros", why="La pidió Bruno.", origin="nombrado")["name"]}
        return radar.silence(payload.nombre, payload.accion == "silenciar")
    return await run_in_threadpool(_memory_call, run)


def _reels(container: AppContainer) -> Reels:
    reels = _news_desk(container).reels
    if reels is None or not reels.active:
        raise HTTPException(status_code=404, detail="Los reels no están activados en esta máquina.")
    return reels


def _reels_call(run: Callable[[], Any]) -> Any:
    try:
        return run()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Ese reel no está en la lista.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/voice/reels")
async def list_reels(container: AppContainer = Depends(get_container)) -> dict:
    """The reels Bruno saved that he and the Ingeniera have not analysed yet."""
    return await run_in_threadpool(_reels(container).view)


@router.post("/voice/reels")
async def receive_reels(payload: dict, request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """What the collection watcher found. Only from this machine; the same reel twice is one."""
    _only_this_machine(request)
    reels = _reels(container)
    return await run_in_threadpool(_reels_call, lambda: reels.receive(payload.get("items")))


@router.post("/voice/reels/revisar")
async def look_for_reels(request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """Look at the collection now, with a minimum between looks."""
    _only_this_machine(request)
    return await run_in_threadpool(_reels(container).look)


@router.post("/voice/reels/esperar")
async def hold_reels(payload: dict, request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """Bruno does not want them now: nothing is analysed on its own for a while."""
    _only_this_machine(request)
    reels = _reels(container)
    return await run_in_threadpool(_reels_call, lambda: reels.hold(payload.get("horas")))


@router.get("/voice/reels/{code}/material")
async def get_reel_material(code: str, request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """Frames, transcript and caption of one reel; prepared now if it is missing."""
    _only_this_machine(request)
    reels = _reels(container)
    return await run_in_threadpool(_reels_call, lambda: reels.material(code))


@router.post("/voice/reels/{code}/analizar", response_model=VoiceTurnResponse, status_code=202, dependencies=[Depends(only_bruno)])
async def open_reel(code: str, payload: VoiceResultOpenRequest | None = None, container: AppContainer = Depends(get_container)) -> VoiceTurnResponse:
    """Bruno picked one in Pendientes: the Ingeniera analyses it now, in her chat."""
    reels, ask = _reels(container), payload or VoiceResultOpenRequest()
    return _voice_turn_response(await run_in_threadpool(
        _reels_call, lambda: reels.open(code, output=ask.output, rich=ask.rich, origin=ask.origin, text=ask.text)))


@router.post("/voice/reels/{code}/reintentar", dependencies=[Depends(only_bruno)])
async def retry_reel(code: str, container: AppContainer = Depends(get_container)) -> dict:
    reels = _reels(container)
    return await run_in_threadpool(_reels_call, lambda: reels.retry(code))


@router.post("/voice/reels/{code}/anotar")
async def note_reel(code: str, payload: dict, request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """What the Ingeniera saw in it and, once he said it, what Bruno decided."""
    _only_this_machine(request)
    reels = _reels(container)
    return await run_in_threadpool(_reels_call, lambda: reels.note(code, payload))


def _hunt(container: AppContainer) -> Hunt:
    hunt = _news_desk(container).hunt
    if hunt is None:
        raise HTTPException(status_code=404, detail="La búsqueda no está en esta máquina.")
    return hunt


def _hunt_call(run: Callable[[], dict]) -> dict:
    try:
        return run()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Esa idea no existe.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (BadHunt, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/voice/busqueda")
async def get_hunt(todo: bool = False, container: AppContainer = Depends(get_container)) -> dict:
    """What the automatic search is looking for, what it found, what is ready to see and why it is not running."""
    hunt = _hunt(container)
    return await run_in_threadpool(lambda: hunt.view(everything=todo))


@router.post("/voice/busqueda/entrega", status_code=201)
async def deliver_hunt(request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    _only_this_machine(request)
    hunt = _hunt(container)
    return await run_in_threadpool(_hunt_call, lambda: hunt.deliver(payload))


@router.post("/voice/busqueda/ideas/{idea_id}")
async def settle_hunt_idea(idea_id: str, request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    _only_this_machine(request)
    hunt = _hunt(container)
    return await run_in_threadpool(_hunt_call, lambda: hunt.settle(idea_id, payload))


@router.post("/voice/busqueda/ideas/{idea_id}/respuesta")
async def answer_hunt_idea(idea_id: str, payload: HuntAnswerRequest, container: AppContainer = Depends(get_container)) -> dict:
    """Bruno's «Sirve» or «No sirve», in his own words in that chat."""
    hunt = _hunt(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(payload.role, "sirve" if payload.sirve else "descartar")
        return hunt.answer(idea_id, payload.sirve, payload.motivo)
    return await run_in_threadpool(_hunt_call, run)


def _fixes(container: AppContainer) -> Fixes:
    fixes = _news_desk(container).fixes
    if fixes is None:
        raise HTTPException(status_code=404, detail="Las correcciones no están en esta máquina.")
    return fixes


def _fix_call(run: Callable[[], dict]) -> dict:
    try:
        return run()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Esa falla no existe.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/voice/fallas")
async def get_faults(rol: str | None = None, container: AppContainer = Depends(get_container)) -> dict:
    """Clear faults that agents found: being fixed, fixed, and the few that wait for Bruno. [rol]: only the ones that role owns."""
    if rol is not None and rol not in VOICE_DELEGATION_ROLES:
        raise HTTPException(status_code=422, detail="Rol desconocido.")
    return await run_in_threadpool(_fixes(container).view, rol)


@router.post("/voice/fallas", status_code=201)
async def report_fault(request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    """A fault an agent reproduced. The server decides whether it is fixed on its own or Bruno is asked."""
    _only_this_machine(request)
    return await run_in_threadpool(_fix_call, lambda: _fixes(container).report(payload))


@router.get("/voice/fallas/{fault_id}")
async def get_fault(fault_id: str, container: AppContainer = Depends(get_container)) -> dict:
    return await run_in_threadpool(_fix_call, lambda: _fixes(container).detail(fault_id))


@router.post("/voice/fallas/{fault_id}/cierre")
async def close_fault(fault_id: str, request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    """How the chat that fixed it checked it, while it still runs."""
    _only_this_machine(request)
    return await run_in_threadpool(_fix_call, lambda: _fixes(container).close(fault_id, payload))


@router.post("/voice/fallas/{fault_id}/respuesta")
async def answer_fault(fault_id: str, payload: FaultAnswerRequest, container: AppContainer = Depends(get_container)) -> dict:
    """Bruno's yes or no to the only question. A yes is an order like any other: same 409."""
    service, role = _voice_mode_service(container), payload.role if payload.role in VOICE_DELEGATION_ROLES else None
    return await run_in_threadpool(_fix_call, lambda: _fixes(container).answer(
        fault_id, payload.hacer, lambda project, brief, app: service.launch_execution(role_id=role, project=project, brief=brief, app=app)))


def _cases(container: AppContainer) -> GroupCases:
    cases = _news_desk(container).cases
    if cases is None:
        raise HTTPException(status_code=404, detail="Los casos de grupos no están en esta máquina.")
    return cases


def _case_call(run: Callable[[], dict]) -> dict:
    try:
        return run()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Ese caso no existe.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/voice/casos")
async def get_cases(omitidos: str | None = None, dias: int = Query(default=14, ge=1, le=60), container: AppContainer = Depends(get_container)) -> dict:
    """What clients asked for in their WhatsApp groups, and how each case is going. [omitidos]: also the messages left out and why."""
    return await run_in_threadpool(lambda: _cases(container).view(omitted=omitidos == "si", days=dias))


@router.post("/voice/casos/grupos")
async def associate_group(request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    """Which project a group belongs to, once Bruno said so to that role."""
    _only_this_machine(request)
    service = _voice_mode_service(container)

    def run() -> dict:
        names = [str(payload.get("app") or ""), str(payload.get("proyecto") or "")] if payload.get("interno") is not True else ["interno", "no es", "nuestro", "nadie"]
        service.check_said(payload.get("role"), names)
        return _cases(container).associate(payload)
    return await run_in_threadpool(_case_call, run)


@router.get("/voice/casos/{case_id}")
async def get_case(case_id: str, container: AppContainer = Depends(get_container)) -> dict:
    return await run_in_threadpool(_case_call, lambda: _cases(container).detail(case_id))


@router.post("/voice/casos/{case_id}/cierre")
async def close_case(case_id: str, request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    """How the execution that fixed it checked it where the client uses it. It does not approve anything."""
    _only_this_machine(request)
    return await run_in_threadpool(_case_call, lambda: _cases(container).close(case_id, payload))


@router.post("/voice/casos/{case_id}/corregir")
async def approve_case(case_id: str, request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    """Bruno gave the order to a role, with his own words. Same 409 as any other execution if he did not."""
    _only_this_machine(request)
    service = _voice_mode_service(container)

    def run() -> dict:
        service.check_order(payload.get("role"))
        return _cases(container).approve(case_id, str(payload.get("indicacion") or ""))
    return await run_in_threadpool(_case_call, run)


@router.post("/voice/casos/{case_id}/dejar")
async def leave_case(case_id: str, request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    _only_this_machine(request)
    service = _voice_mode_service(container)

    def run() -> dict:
        service.check_said(payload.get("role"), ["dejal", "dejar", "descart", "no lo hag", "no hace falta", "olvid"])
        return _cases(container).leave(case_id)
    return await run_in_threadpool(_case_call, run)


def _cloud(container: AppContainer) -> Cloud:
    cloud = _news_desk(container).cloud
    if cloud is None:
        raise HTTPException(status_code=404, detail="La nube no está en esta máquina.")
    return cloud


def _cloud_call(run: Callable[[], dict]) -> dict:
    try:
        return run()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Esa revisión no existe.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CloudDown as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/voice/nube")
async def get_cloud(container: AppContainer = Depends(get_container)) -> dict:
    """SDK reviews in the Claude Code cloud: running there, back and waiting to be checked here, closed."""
    return await run_in_threadpool(_cloud(container).view)


@router.get("/voice/nube/{review_id}")
async def get_cloud_review(review_id: str, container: AppContainer = Depends(get_container)) -> dict:
    return await run_in_threadpool(_cloud_call, lambda: _cloud(container).detail(review_id))


@router.post("/voice/nube", status_code=201)
async def ask_cloud(request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    """A review of SDK packages, or new tests for them: asked by Bruno to a role, or by an execution he ordered."""
    _only_this_machine(request)
    cloud, caller = _cloud(container), _calling_chat(container)

    def run() -> dict:
        if payload.get("origen"):
            return cloud.request_from(str(payload["origen"]), payload, caller=caller())
        mark = _voice_mode_service(container).spend_order(_said_role(None, payload), "mandar_nube", caller=caller())
        return cloud.request_said(mark, payload)
    return await run_in_threadpool(_cloud_call, run)


@router.post("/voice/nube/{action}")
async def switch_cloud(action: Literal["apagar", "prender"], payload: BudgetRequest, container: AppContainer = Depends(get_container)) -> dict:
    """Off is always allowed; on again needs Bruno to ask for it."""
    cloud = _cloud(container)

    def run() -> dict:
        if action == "prender":
            _voice_mode_service(container).budget_order(payload.role, "prender_nube")
        cloud.switch(action == "prender")
        return cloud.view()
    return await run_in_threadpool(_cloud_call, run)


@router.post("/voice/nube/{review_id}/cierre")
async def close_cloud_review(review_id: str, request: Request, payload: dict, container: AppContainer = Depends(get_container)) -> dict:
    """What the chat that checked it here did with it: merged (verified against GitHub) or dropped, with its reason."""
    _only_this_machine(request)
    return await run_in_threadpool(_cloud_call, lambda: _cloud(container).close(review_id, payload))


@router.get("/voice/opportunities")
async def list_opportunities(estado: str | None = Query(None, max_length=20), container: AppContainer = Depends(get_container)) -> dict:
    """The visible queue of what the scout proposed, with evidence, and what Bruno answered."""
    desk = _news_desk(container)
    return {"nota": EXTERNAL_NOTE, "motor": await run_in_threadpool(desk.scout_status),
            "oportunidades": [_opportunity_view(o) for o in await run_in_threadpool(desk.memory.opportunities, estado)]}


@router.post("/voice/opportunities")
async def receive_opportunities(payload: dict, request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """Delivered by the scout of this same machine."""
    _only_this_machine(request)
    try:
        return await run_in_threadpool(_news_desk(container).propose, payload)
    except (BadNews, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Formato de oportunidades inválido.") from exc


@router.post("/voice/closings")
async def receive_closings(payload: dict, request: Request, container: AppContainer = Depends(get_container)) -> dict:
    """Pending things the closing check found already done, each with its proof. Delivered by this same machine."""
    _only_this_machine(request)
    try:
        return await run_in_threadpool(_news_desk(container).close, payload)
    except (BadNews, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Formato de cierres inválido.") from exc


@router.get("/voice/opportunities/senales")
async def opportunity_signals(request: Request, container: AppContainer = Depends(get_container)) -> dict:
    _only_this_machine(request)
    return await run_in_threadpool(_news_desk(container).signals)


@router.post("/voice/opportunities/{opportunity_id}")
async def decide_opportunity(opportunity_id: str, payload: OpportunityDecisionRequest,
                             container: AppContainer = Depends(get_container)) -> dict:
    desk = _news_desk(container)

    def run() -> dict:
        _voice_mode_service(container).memory_order(payload.role, {"descartada": "descartar", "hecha": "cumplir"}.get(payload.estado, "aceptar"))
        return _opportunity_view(desk.memory.decide(opportunity_id, payload.estado, payload.motivo))
    return await run_in_threadpool(_memory_call, run)


@router.get("/voice/notices/next")
async def get_next_voice_notice(
    role: str | None = None,
    container: AppContainer = Depends(get_container),
):
    """Next execution result to announce, worded for the notice mode.

    Optional [role]: only results of executions launched by that role.
    """
    delegation = _voice_delegation(container)
    role = role if role in VOICE_DELEGATION_ROLES else None
    notice = await run_in_threadpool(lambda: delegation.next_notice(role_id=role))
    if notice is None:
        return Response(status_code=204)
    return notice


@router.post("/voice/notices/{notice_id}/ack")
async def ack_voice_notice(
    notice_id: str,
    container: AppContainer = Depends(get_container),
) -> dict:
    delegation = _voice_delegation(container)
    acked = await run_in_threadpool(delegation.ack_notice, notice_id)
    return {"acknowledged": acked}


@router.get("/voice/settings")
async def get_voice_settings(
    container: AppContainer = Depends(get_container),
) -> dict:
    delegation = _voice_delegation(container)
    mode = await run_in_threadpool(delegation.notice_mode)
    return {"notice_mode": mode}


@router.put("/voice/settings")
async def put_voice_settings(
    payload: VoiceSettingsRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    delegation = _voice_delegation(container)
    try:
        mode = await run_in_threadpool(delegation.set_notice_mode, payload.notice_mode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"notice_mode": mode}


@router.get("/voice/results")
async def list_voice_results(
    all: bool = False,
    told: bool = False,
    role: str | None = None,
    container: AppContainer = Depends(get_container),
) -> dict:
    """Execution results: unseen first (the «pendientes» list).

    [told]: also what the summary already told in the last two days.

    Optional [role]: only that role's results. `pending_by_role` always counts
    the unseen results of every role.
    """
    delegation = _voice_delegation(container)
    if role is not None and role not in VOICE_DELEGATION_ROLES:
        raise HTTPException(status_code=422, detail="Rol desconocido.")
    items = await run_in_threadpool(
        lambda: delegation.results(include_seen=all, role_id=role, told=told)
    )
    by_role = await run_in_threadpool(delegation.pending_by_role)
    mode = await run_in_threadpool(delegation.notice_mode)
    return {
        "notice_mode": mode,
        "role": role,
        "pending": sum(1 for item in items if not item["seen_at"]),
        "pending_by_role": by_role,
        "items": items,
    }


@router.post(
    "/voice/results/{result_id}/open",
    response_model=VoiceTurnResponse,
    status_code=202,
    dependencies=[Depends(only_bruno)],
)
async def open_voice_result(
    result_id: str,
    payload: VoiceResultOpenRequest | None = None,
    container: AppContainer = Depends(get_container),
) -> VoiceTurnResponse:
    """The role that launched the execution looks at its result with Bruno."""
    service = _voice_mode_service(container)
    payload = payload or VoiceResultOpenRequest()
    try:
        turn = await run_in_threadpool(
            lambda: service.open_result(
                result_id,
                text=payload.text,
                via=payload.via or "manual",
                output=payload.output,
                origin=payload.origin,
                rich=payload.rich,
            )
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Result not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _voice_turn_response(turn)


@router.post("/voice/results/{result_id}/seen")
async def mark_voice_result_seen(
    result_id: str,
    container: AppContainer = Depends(get_container),
) -> dict:
    """Archive a result without discussing it."""
    delegation = _voice_delegation(container)
    result = await run_in_threadpool(delegation.mark_result_seen, result_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Result not found.")
    return result


def _execution_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


@router.post("/voice/executions")
async def post_voice_execution(
    payload: VoiceExecutionRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    """A role launches an execution, only after Bruno's explicit order."""
    service = _voice_mode_service(container)
    _voice_delegation(container)
    role = payload.role if payload.role in VOICE_DELEGATION_ROLES else None
    try:
        return await run_in_threadpool(
            lambda: service.launch_execution(
                role_id=role, project=payload.project, brief=payload.brief, app=payload.app
            )
        )
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc


@router.post("/voice/handoffs", status_code=201)
async def post_voice_handoff(
    payload: VoiceHandoffRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    """Bruno said «pasáselo a…»: the other role gets the execution, or the talk if nothing was launched. Never launches anything."""
    service = _voice_mode_service(container)
    if payload.role not in VOICE_DELEGATION_ROLES:
        raise HTTPException(status_code=422, detail="Rol desconocido.")
    try:
        return await run_in_threadpool(
            lambda: service.hand_over(
                role_id=payload.role, to=payload.to, execution=payload.execution, project=payload.project, app=payload.app, text=payload.text)
        )
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc


@router.post("/voice/executions/{execution_id}/message")
async def post_voice_execution_message(
    execution_id: str,
    payload: VoiceDelegationMessageRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    service = _voice_mode_service(container)
    _voice_delegation(container)
    role = payload.role if payload.role in VOICE_DELEGATION_ROLES else None
    try:
        return await run_in_threadpool(
            lambda: service.message_execution(execution_id, payload.text, role_id=role)
        )
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc


@router.post("/voice/executions/{execution_id}/cancel")
async def cancel_voice_execution(execution_id: str, payload: VoiceExecutionCancelRequest, container: AppContainer = Depends(get_container)) -> dict:
    """Bruno called off something waiting for his decision: it closes and is not asked again. Never launches anything."""
    service = _voice_mode_service(container)
    _voice_delegation(container)
    if payload.role is not None and payload.role not in VOICE_DELEGATION_ROLES:
        raise HTTPException(status_code=422, detail="Rol desconocido.")
    try:
        return await run_in_threadpool(lambda: service.cancel_execution(execution_id, role_id=payload.role))
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc


@router.post("/voice/delegations", response_model=VoiceDelegationReplyResponse)
async def post_voice_delegation(
    payload: VoiceDelegationRequest,
    container: AppContainer = Depends(get_container),
) -> VoiceDelegationReplyResponse:
    """Old name of POST /voice/executions (same explicit-order rule)."""
    service = _voice_mode_service(container)
    _voice_delegation(container)
    role = payload.role if payload.role in VOICE_DELEGATION_ROLES else None
    try:
        out = await run_in_threadpool(
            lambda: service.launch_execution(
                role_id=role, project=payload.project, brief=payload.request
            )
        )
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc
    return VoiceDelegationReplyResponse(
        action=out["action"], speech=out["speech"],
        session_id=out["session_id"], delegation_id=out["delegation_id"],
    )


@router.post(
    "/voice/delegations/{delegation_id}/message",
    response_model=VoiceDelegationReplyResponse,
)
async def post_voice_delegation_message(
    delegation_id: str,
    payload: VoiceDelegationMessageRequest,
    container: AppContainer = Depends(get_container),
) -> VoiceDelegationReplyResponse:
    service = _voice_mode_service(container)
    _voice_delegation(container)
    try:
        out = await run_in_threadpool(
            lambda: service.message_execution(delegation_id, payload.text, role_id=payload.role)
        )
    except (PermissionError, ValueError) as exc:
        raise _execution_errors(exc) from exc
    return VoiceDelegationReplyResponse(
        action=out["action"], speech=out["speech"],
        session_id=out["session_id"], delegation_id=out["delegation_id"],
    )
