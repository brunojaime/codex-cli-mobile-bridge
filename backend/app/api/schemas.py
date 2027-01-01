from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from backend.app.domain.entities.agent_configuration import (
    AgentConfiguration,
    AgentDisplayMode,
    AgentId,
    AgentPreset,
    AgentTriggerSource,
    AgentType,
    AgentVisibilityMode,
    CONFIGURABLE_AGENT_IDS,
    LEGACY_AGENT_IDS,
    SummaryStrategy,
    SummaryStrategyMode,
    SUPERVISOR_MEMBER_AGENT_IDS,
    TurnBudgetMode,
    normalize_agent_enum_value,
)
from backend.app.domain.entities.agent_profile import AgentProfile
from backend.app.domain.entities.chat_message import (
    ChatMessageAuthorType,
    ChatMessage,
    ChatMessageReasonCode,
    MessageRecoveryAction,
    ChatMessageRole,
    ChatMessageStatus,
)
from backend.app.domain.entities.chat_session import ChatSession
from backend.app.domain.entities.chat_turn_summary import ChatTurnSummary
from backend.app.domain.entities.conversation_product import (
    ConversationProduct,
    derive_conversation_product,
)
from backend.app.domain.entities.codex_options import CodexRunOptions
from backend.app.domain.entities.job import Job, JobConversationKind, JobStatus
from backend.app.domain.entities.current_run import (
    CurrentRunExecution,
    RunStageExecution,
    RunStageId,
    RunStageState,
    derive_current_run_execution,
    derive_recent_run_executions,
)
from backend.app.domain.entities.reviewer_status import (
    ReviewerLifecycleState,
    derive_reviewer_lifecycle_state,
)
from backend.app.domain.entities.text_sanitization import (
    sanitize_image_attachment_error_text,
)
from backend.app.domain.repositories.chat_repository import PersistenceDiagnosticIssue
from backend.app.application.services.message_service import (
    BackendDrainStatus,
    TranscriptWindow,
)


class MessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=10000)
    session_id: str | None = None
    workspace_path: str | None = None
    codex_options: "CodexRunOptionsRequest | None" = None


class DomainFactoryStartRequest(BaseModel):
    workspace_path: str | None = None


class DomainFactoryMediaReferenceRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = Field(default=None, max_length=160)
    role: str | None = Field(default=None, max_length=80)
    kind: str | None = Field(default=None, max_length=80)
    filename: str | None = Field(default=None, max_length=240)
    asset_id: str | None = Field(default=None, alias="assetId", max_length=160)
    path: str | None = Field(default=None, max_length=1000)
    url: str | None = Field(default=None, max_length=1000)
    mime_type: str | None = Field(default=None, alias="mimeType", max_length=120)
    sha256: str | None = Field(default=None, max_length=128)
    source: str | None = Field(default=None, max_length=80)


class DomainFactoryIntakeRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    brief: str = Field(..., min_length=1, max_length=50000)
    media_references: list[DomainFactoryMediaReferenceRequest] = Field(
        default_factory=list,
        alias="mediaReferences",
    )


class DomainFactoryReleaseEvidenceValidationRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    source_app: str = Field(..., alias="sourceApp", min_length=1, max_length=120)
    evidence: dict[str, Any]
    initial_build: int = Field(default=1, alias="initialBuild", ge=1)


class DomainFactoryReleaseEvidencePersistRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    evidence: dict[str, Any]
    initial_build: int = Field(default=1, alias="initialBuild", ge=1)


class DomainFactoryBlockedReasonResponse(BaseModel):
    code: str
    message: str
    nextAction: str


class DomainFactoryContextResponse(BaseModel):
    kind: str
    version: int
    status: str
    sessionId: str
    sourceApp: str | None = None
    sourceDisplayName: str | None = None
    workspacePath: str
    workspaceName: str
    baselineCommit: str | None = None
    git: dict[str, Any] = Field(default_factory=dict)
    preview: dict[str, Any] = Field(default_factory=dict)
    apkStatus: dict[str, Any] = Field(default_factory=dict)
    workbenchStatus: dict[str, Any] = Field(default_factory=dict)
    feedbackStatus: dict[str, Any] = Field(default_factory=dict)
    baselineFiles: list[str] = Field(default_factory=list)
    missingBaselineFiles: list[str] = Field(default_factory=list)
    protectedFoundationAreas: list[str] = Field(default_factory=list)
    allowedDomainModificationAreas: list[str] = Field(default_factory=list)
    destructiveOperationApprovalRequired: list[str] = Field(default_factory=list)
    domainIntakeFields: list[str] = Field(default_factory=list)
    baselineIntakeFieldsToAvoid: list[str] = Field(default_factory=list)
    firstSpecSummary: str | None = None
    blockers: list[DomainFactoryBlockedReasonResponse] = Field(default_factory=list)


class DomainFactoryStartResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    status: str
    context: DomainFactoryContextResponse
    session_id: str = Field(alias="sessionId")
    first_message_id: str | None = Field(default=None, alias="firstMessageId")
    state_path: str | None = Field(default=None, alias="statePath")
    spec_root: str | None = Field(default=None, alias="specRoot")
    session: "SessionDetailResponse"


class DomainFactoryIntakeResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    status: str
    session_id: str = Field(alias="sessionId")
    spec_root: str = Field(alias="specRoot")
    brief_path: str = Field(alias="briefPath")
    media_references_path: str = Field(alias="mediaReferencesPath")
    contract_preview_path: str = Field(alias="contractPreviewPath")
    contract_preview: dict[str, Any] = Field(alias="contractPreview")
    message_id: str = Field(alias="messageId")
    session: "SessionDetailResponse"


class DomainFactoryImplementationResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    status: str
    session_id: str = Field(alias="sessionId")
    spec_root: str = Field(alias="specRoot")
    workflow_evidence_path: str = Field(alias="workflowEvidencePath")
    message_id: str = Field(alias="messageId")
    session: "SessionDetailResponse"


class DomainFactoryCompletionEvidenceResponse(BaseModel):
    kind: str
    version: int
    status: str
    canCompleteTasks: bool
    specRoot: str
    missingEvidence: list[str] = Field(default_factory=list)
    requiredEvidence: dict[str, str] = Field(default_factory=dict)
    blockedReleasePath: str


class DomainFactoryReleaseEvidenceValidationResponse(BaseModel):
    kind: str
    version: int
    status: str
    ok: bool
    errors: list[dict[str, str]] = Field(default_factory=list)
    initialBuild: int
    build: int


class DomainFactoryReleaseEvidencePersistResponse(BaseModel):
    kind: str
    version: int
    status: str
    ok: bool
    sessionId: str
    sourceApp: str | None = None
    specRoot: str
    releaseEvidencePath: str
    statePath: str
    validation: dict[str, Any] = Field(default_factory=dict)
    errors: list[dict[str, str]] = Field(default_factory=list)


class ProjectFactoryDraftRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(..., min_length=1, max_length=80)
    business_type: str = Field(
        ...,
        min_length=1,
        max_length=80,
        alias="businessType",
    )
    primary_goal: str = Field(
        ...,
        min_length=1,
        max_length=500,
        alias="primaryGoal",
    )
    slug: str | None = Field(default=None, max_length=80)
    platforms: list[str] = Field(default_factory=lambda: ["ios", "android", "web"])
    backend: str = "fastapi"
    frontend_strategy: str = Field(default="flutter", alias="frontendStrategy")
    logo_mode: str = Field(default="generate", alias="logoMode")
    first_release_mode: str = Field(default="preview", alias="firstReleaseMode")
    initial_admin_emails: list[str] = Field(
        default_factory=list,
        alias="initialAdminEmails",
    )
    visual_reference_paths: list[str] = Field(
        default_factory=list,
        alias="visualReferencePaths",
    )
    guided_intake_enabled: bool = Field(default=False, alias="guidedIntakeEnabled")
    creation_mode: Literal["product", "scaffold"] = Field(
        default="product",
        alias="creationMode",
    )
    mobile_provider: str | None = Field(default=None, alias="mobileProvider")
    web_provider: str | None = Field(default=None, alias="webProvider")
    api_provider: str | None = Field(default=None, alias="apiProvider")
    cloudflare_mode: Literal[
        "provision_scaffold", "generate_only", "disabled"
    ] = Field(default="provision_scaffold", alias="cloudflareMode")
    aws_readiness_mode: Literal[
        "none", "architecture_docs_only", "terraform_ready"
    ] = Field(default="none", alias="awsReadinessMode")
    stack_preset: str | None = Field(default=None, alias="stackPreset")


class ProjectFactoryOptionsResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    default_platforms: list[str]
    platforms: list[str]
    default_backend: str
    backends: list[str]
    default_frontend_strategy: str = Field(alias="defaultFrontendStrategy")
    frontend_strategies: list[dict[str, Any]] = Field(alias="frontendStrategies")
    logo_modes: list[str]
    business_types: list[str]
    creation_workflow: dict[str, Any]
    default_creation_mode: str = Field(alias="defaultCreationMode")
    creation_modes: list[dict[str, Any]] = Field(alias="creationModes")
    target_providers: dict[str, list[dict[str, Any]]] = Field(alias="targetProviders")
    stack_presets: list[dict[str, Any]] = Field(alias="stackPresets")
    cloudflare_modes: list[str] = Field(alias="cloudflareModes")
    default_cloudflare_mode: str = Field(alias="defaultCloudflareMode")
    aws_readiness_modes: list[str] = Field(alias="awsReadinessModes")
    default_aws_readiness_mode: str = Field(alias="defaultAwsReadinessMode")
    scaffold: dict[str, Any]
    scaffold_enabled: bool = Field(default=False, alias="scaffoldEnabled")


class ProjectFactoryDraftResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    draft_id: str
    created_at: str
    first_release_mode: str = Field(default="preview", alias="firstReleaseMode")
    frontend_strategy: str = Field(default="flutter", alias="frontendStrategy")
    creation_mode: str = Field(default="product", alias="creationMode")
    manifest_plan: dict[str, Any]
    initial_preview_release: dict[str, Any] = Field(
        default_factory=dict,
        alias="initialPreviewRelease",
    )
    guided_intake: dict[str, Any] = Field(default_factory=dict, alias="guidedIntake")


class ProjectFactoryDraftSummaryResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    draft_id: str
    name: str
    slug: str | None = None
    business_type: str
    primary_goal: str
    status: str
    ok: bool
    created_at: str
    target_path: str | None = None
    error: str | None = None
    first_release_mode: str = Field(default="preview", alias="firstReleaseMode")
    frontend_strategy: str = Field(default="flutter", alias="frontendStrategy")
    creation_mode: str = Field(default="product", alias="creationMode")
    initial_preview_release: dict[str, Any] = Field(
        default_factory=dict,
        alias="initialPreviewRelease",
    )
    guided_intake: dict[str, Any] = Field(default_factory=dict, alias="guidedIntake")


class ProjectFactoryDraftsResponse(BaseModel):
    kind: str = "codex.projectFactoryDrafts"
    version: int = 1
    drafts: list[ProjectFactoryDraftSummaryResponse]


class ProjectFactoryDryRunResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    ok: bool
    status: str
    target_path: str | None
    manifest_path: str | None
    first_release_mode: str = Field(default="preview", alias="firstReleaseMode")
    frontend_strategy: str = Field(default="flutter", alias="frontendStrategy")
    creation_mode: str = Field(default="product", alias="creationMode")
    manifest: dict[str, Any]
    errors: list[dict[str, Any]]
    next_actions: list[str]
    initial_preview_release: dict[str, Any] = Field(
        default_factory=dict,
        alias="initialPreviewRelease",
    )


class ProjectFactoryGuidedIntakeAnswerRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    question_id: str = Field(..., min_length=1, max_length=120, alias="questionId")
    value: Any
    source: str = Field(default="user", max_length=40)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ProjectFactoryGuidedIntakeResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    enabled: bool
    status: str
    questions: list[dict[str, Any]]
    answers: list[dict[str, Any]]
    missing_fields: list[dict[str, Any]] = Field(alias="missingFields")
    assumptions: list[dict[str, Any]]
    blockers: list[dict[str, Any]]
    contract_preview: dict[str, Any] | None = Field(
        default=None, alias="contractPreview"
    )
    updated_at: str = Field(alias="updatedAt")
    confirmed_at: str | None = Field(default=None, alias="confirmedAt")
    ready_for_confirmation: bool = Field(alias="readyForConfirmation")
    build_allowed: bool = Field(alias="buildAllowed")


class ProjectFactoryJobResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    job_id: str
    draft_id: str
    created_at: str
    updated_at: str
    status: str
    current_step: str
    current_phase: str
    progress: int
    started_at: str | None = None
    completed_at: str | None = None
    error: str | None = None
    project_path: str | None = None
    message: str
    first_release_mode: str = Field(default="preview", alias="firstReleaseMode")
    frontend_strategy: str = Field(default="flutter", alias="frontendStrategy")
    creation_mode: str = Field(default="product", alias="creationMode")
    manifest_plan: dict[str, Any]
    step_logs: list[dict[str, Any]] = Field(default_factory=list)
    generation_result: dict[str, Any] | None = None
    initial_preview_release: dict[str, Any] = Field(
        default_factory=dict,
        alias="initialPreviewRelease",
    )


class ProjectFactoryJobSummaryResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    job_id: str
    draft_id: str
    name: str | None = None
    slug: str | None = None
    status: str
    current_phase: str
    progress: int
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    project_path: str | None = None
    target_path: str | None = None
    error: str | None = None
    message: str | None = None
    manual_next_step: str | None = None
    first_release_mode: str = Field(default="preview", alias="firstReleaseMode")
    frontend_strategy: str = Field(default="flutter", alias="frontendStrategy")
    creation_mode: str = Field(default="product", alias="creationMode")
    initial_preview_release: dict[str, Any] = Field(
        default_factory=dict,
        alias="initialPreviewRelease",
    )


class ProjectFactoryInitStartRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    chat_session_id: str | None = Field(default=None, alias="chatSessionId")
    workspace_path: str | None = Field(default=None, alias="workspacePath")


class ProjectFactoryInitJobResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    init_job_id: str = Field(alias="initJobId")
    draft_id: str = Field(alias="draftId")
    chat_session_id: str | None = Field(default=None, alias="chatSessionId")
    created_at: str = Field(alias="createdAt")
    updated_at: str = Field(alias="updatedAt")
    status: str
    current_phase: str = Field(alias="currentPhase")
    project_path: str | None = Field(default=None, alias="projectPath")
    workspace_path: str | None = Field(default=None, alias="workspacePath")
    generated_workspace_path: str | None = Field(
        default=None,
        alias="generatedWorkspacePath",
    )
    phases: list[dict[str, Any]]
    remote_resources: list[dict[str, Any]] = Field(alias="remoteResources")
    context_pack: dict[str, Any] | None = Field(default=None, alias="contextPack")
    blockers: list[dict[str, Any]]
    ready_for_business_llm: bool = Field(alias="readyForBusinessLlm")
    can_continue_with_blocked_context: bool = Field(
        alias="canContinueWithBlockedContext",
    )


class ProjectFactoryJobsResponse(BaseModel):
    kind: str = "codex.projectFactoryJobs"
    version: int = 1
    jobs: list[ProjectFactoryJobSummaryResponse]


class ProjectFactoryReferenceAssetResponse(BaseModel):
    id: str
    draft_id: str
    original_filename: str
    content_type: str
    size_bytes: int
    created_at: str
    storage_path: str


class ProjectFactoryReferenceAssetsResponse(BaseModel):
    kind: str = "codex.projectFactoryReferenceAssets"
    version: int = 1
    draft_id: str
    assets: list[ProjectFactoryReferenceAssetResponse]


class ProjectFactoryReferenceAssetDeleteResponse(BaseModel):
    kind: str = "codex.projectFactoryReferenceAssetDelete"
    version: int = 1
    draft_id: str
    asset_id: str
    deleted: bool


class AssetDepotItemResponse(BaseModel):
    asset_id: str
    id: str
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    created_at: str
    storage_path: str
    source: str


class AssetDepotListResponse(BaseModel):
    kind: str = "codex.assetDepotAssets"
    version: int = 1
    assets: list[AssetDepotItemResponse]


class AssetDepotDeleteResponse(BaseModel):
    kind: str = "codex.assetDepotDelete"
    version: int = 1
    asset_id: str
    deleted: bool


class AssetDepotFromJobAttachmentRequest(BaseModel):
    job_id: str
    attachment_index: int = Field(default=0, ge=0)
    source: str = Field(default="chat_upload", max_length=80)


class ProjectFactoryDraftAssetLinkRequest(BaseModel):
    asset_id: str = Field(..., max_length=80)
    role: str = Field(..., max_length=80)
    notes: str = Field(default="", max_length=1000)


class ProjectFactoryDraftAssetResponse(BaseModel):
    draft_id: str
    asset_id: str
    role: str
    notes: str
    linked_at: str
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    storage_path: str
    source: str


class ProjectFactoryDraftAssetsResponse(BaseModel):
    kind: str = "codex.projectFactoryDraftAssets"
    version: int = 1
    draft_id: str
    assets: list[ProjectFactoryDraftAssetResponse]


class ProjectFactoryDoctorResponse(BaseModel):
    kind: str
    version: int
    ok: bool
    status: str
    projects_root: str
    checks: list[dict[str, Any]]
    toolchain: dict[str, dict[str, Any]] = Field(default_factory=dict)
    web_preview: dict[str, Any] = Field(default_factory=dict)


class ProjectScaffoldDraftRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(..., min_length=1, max_length=80)
    slug: str | None = Field(default=None, max_length=80)
    stack_preset: str | None = Field(
        default="expo-sveltekit-fastapi",
        alias="stackPreset",
    )
    mobile_provider: str | None = Field(default=None, alias="mobileProvider")
    web_provider: str | None = Field(default=None, alias="webProvider")
    api_provider: str | None = Field(default=None, alias="apiProvider")
    cloudflare_mode: Literal[
        "provision_scaffold", "generate_only", "disabled"
    ] = Field(default="provision_scaffold", alias="cloudflareMode")
    aws_readiness_mode: Literal[
        "none", "architecture_docs_only", "terraform_ready"
    ] = Field(default="none", alias="awsReadinessMode")
    github_owner: str | None = Field(default=None, alias="githubOwner")
    github_visibility: Literal["private", "public", "internal"] = Field(
        default="private",
        alias="githubVisibility",
    )
    github_mode: Literal["create_or_verify", "disabled"] = Field(
        default="create_or_verify",
        alias="githubMode",
    )
    preview_protected: bool = Field(default=False, alias="previewProtected")
    initial_admin_email: str | None = Field(
        default=None,
        alias="initialAdminEmail",
    )


class ProjectScaffoldConfirmRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    expected_contract_hash: str = Field(
        ...,
        min_length=64,
        max_length=64,
        alias="expectedContractHash",
    )


class ProjectScaffoldStartProductRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    session_id: str = Field(..., min_length=1, alias="sessionId")


class ProjectScaffoldDraftResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    draft_id: str = Field(alias="draftId")
    created_at: str = Field(alias="createdAt")
    updated_at: str = Field(alias="updatedAt")
    creation_mode: str = Field(alias="creationMode")
    status: str
    request: dict[str, Any]
    manifest: dict[str, Any]
    contract_preview: dict[str, Any] = Field(alias="contractPreview")
    contract_hash: str = Field(alias="contractHash")
    confirmed_at: str | None = Field(default=None, alias="confirmedAt")
    ready_for_confirmation: bool = Field(alias="readyForConfirmation")


class ProjectScaffoldJobResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int
    scaffold_job_id: str = Field(alias="scaffoldJobId")
    draft_id: str = Field(alias="draftId")
    creation_mode: str = Field(alias="creationMode")
    created_at: str = Field(alias="createdAt")
    updated_at: str = Field(alias="updatedAt")
    workspace_path: str = Field(alias="workspacePath")
    status: str
    current_phase: str = Field(alias="currentPhase")
    phases: list[dict[str, Any]]
    provider_plans: list[dict[str, Any]] = Field(alias="providerPlans")
    provider_results: list[dict[str, Any]] = Field(alias="providerResults")
    resources: list[dict[str, Any]]
    blockers: list[dict[str, Any]]
    result: dict[str, Any] | None = None
    can_retry: bool = Field(alias="canRetry")
    can_start_product: bool = Field(alias="canStartProduct")
    domain_factory_relationship: dict[str, Any] | None = Field(
        default=None,
        alias="domainFactoryRelationship",
    )
    cancelled: bool = False


class ProjectScaffoldDraftsResponse(BaseModel):
    drafts: list[ProjectScaffoldDraftResponse]


class ProjectScaffoldJobsResponse(BaseModel):
    jobs: list[ProjectScaffoldJobResponse]


class WebPreviewPlanRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    project_path: str | None = Field(default=None, alias="projectPath")
    manifest_path: str | None = Field(default=None, alias="manifestPath")
    source_app: str | None = Field(default=None, alias="sourceApp")


class WebPreviewDeployRequest(WebPreviewPlanRequest):
    confirm_apply: bool = Field(default=False, alias="confirmApply")
    expected_plan_hash: str | None = Field(default=None, alias="expectedPlanHash")


class WebPreviewLifecycleRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    ttl_seconds: int | None = Field(default=None, alias="ttlSeconds", gt=0)
    reason: str | None = Field(default=None, max_length=500)


class WebPreviewResponse(BaseModel):
    kind: str
    version: int
    preview_id: str
    source_app: str
    project_path: str
    manifest_path: str
    status: str
    preview_url: str
    health_url: str | None = None
    plan_hash: str
    planned_resources: list[dict[str, Any]]
    applied_resources: list[dict[str, Any]]
    invite_sync_summary: dict[str, Any] | None = None
    invite_email_delivery: dict[str, Any] | None = None
    error: str | None = None
    logs: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str
    updated_at: str | None = None
    expires_at: str | None = None
    disabled_at: str | None = None
    disabled_reason: str | None = None
    recovery_status: str | None = None
    completed_at: str | None = None
    audit_events: list[dict[str, Any]] = Field(default_factory=list)


class WebPreviewListResponse(BaseModel):
    kind: str = "codex.webPreviews"
    version: int = 1
    previews: list[WebPreviewResponse]


class WebPreviewInviteCreateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    ttl_seconds: int | None = Field(default=None, alias="ttlSeconds", gt=0)
    single_use: bool = Field(default=True, alias="singleUse")
    email: str | None = Field(default=None, max_length=254)
    role: str = "admin"


class WebPreviewInviteResendRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    ttl_seconds: int | None = Field(default=None, alias="ttlSeconds", gt=0)


class WebPreviewInviteResponse(BaseModel):
    kind: str
    version: int
    invite_id: str
    preview_id: str
    source_app: str
    app_slug: str
    audience: str
    scope: str
    created_at: str
    expires_at: str
    email: str | None = None
    role: str = "admin"
    single_use: bool = True
    used_at: str | None = None
    revoked_at: str | None = None
    expired_at: str | None = None
    resend_count: int = 0
    last_sent_at: str | None = None
    email_provider: str | None = None
    email_delivery_preflight: dict[str, Any] | None = None
    email_delivery_status: str = "not_requested"
    email_delivery_error: str | None = None
    email_provider_message_id: str | None = None
    manual_delivery_required: bool = False
    sync_status: str = "not_deployed"
    synced_at: str | None = None
    sync_error: str | None = None
    token_sha256: str
    invite_url: str | None = None
    token: str | None = None


class WebPreviewInviteListResponse(BaseModel):
    kind: str = "codex.webPreviewInvites"
    version: int = 1
    invites: list[WebPreviewInviteResponse]


class FeedbackPointRequest(BaseModel):
    x: float
    y: float


class FeedbackQueueItemRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: Literal["codex.developerFeedback"] = "codex.developerFeedback"
    version: Literal[1, 3] = 3

    id: str | None = Field(default=None, max_length=160)
    sourceApp: str = Field(
        default="unknown",
        max_length=120,
        validation_alias=AliasChoices("sourceApp", "source_app"),
    )
    sourceDisplayName: str | None = Field(
        default=None,
        max_length=160,
        validation_alias=AliasChoices("sourceDisplayName", "source_display_name"),
    )
    comment: str = Field(default="", max_length=10000)
    createdAt: str | None = None
    feedbackKind: str | None = Field(
        default=None,
        max_length=120,
        validation_alias=AliasChoices("feedbackKind", "feedback_kind"),
    )
    screenshotMimeType: str = Field(default="image/png", max_length=80)
    screenshotPngBase64: str | None = None
    selectionPoints: list[FeedbackPointRequest] = Field(default_factory=list)
    selectionBounds: dict[str, float] = Field(default_factory=dict)
    contextMetadata: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("contextMetadata", "context_metadata"),
    )
    audioMimeType: str | None = Field(default=None, max_length=80)
    audioDurationMs: int | None = None
    audioByteLength: int | None = None
    audioBase64: str | None = None
    audioTranscript: str | None = Field(default=None, max_length=20000)
    imageCapture: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("imageCapture", "image_capture"),
    )
    guidedTrace: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("guidedTrace", "guided_trace"),
    )
    specTarget: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("specTarget", "spec_target"),
    )

    @model_validator(mode="after")
    def require_feedback_content(self) -> "FeedbackQueueItemRequest":
        if (
            self.comment.strip()
            or str(self.screenshotPngBase64 or "").strip()
            or str(self.audioBase64 or "").strip()
            or self.imageCapture
            or self.guidedTrace
        ):
            return self
        raise ValueError("Feedback item has no comment, screenshot, audio, or trace.")


class FeedbackQueueItemResponse(BaseModel):
    id: str
    source_app: str
    source_display_name: str | None = None
    comment: str
    created_at: str
    status: str
    screenshot_mime_type: str
    has_screenshot: bool
    screenshot_png_base64: str | None = None
    selection_points: list[dict[str, float]] = Field(default_factory=list)
    selection_bounds: dict[str, float] = Field(default_factory=dict)
    context_metadata: dict[str, Any] = Field(default_factory=dict)
    feedback_kind: str | None = None
    image_capture: dict[str, Any] = Field(default_factory=dict)
    guided_trace: dict[str, Any] = Field(default_factory=dict)
    spec_target: dict[str, Any] = Field(default_factory=dict)
    audio_mime_type: str | None = None
    audio_duration_ms: int | None = None
    audio_byte_length: int | None = None
    has_audio: bool = False
    audio_base64: str | None = None
    audio_transcript: str | None = None


class FeedbackQueueStartRequest(BaseModel):
    message: str | None = Field(default=None, max_length=10000)
    session_id: str | None = None
    workspace_path: str | None = None
    target_mode: Literal["generator_only", "generator_reviewer"] = Field(
        default="generator_only",
        validation_alias=AliasChoices("target_mode", "targetMode"),
    )
    codex_options: "CodexRunOptionsRequest | None" = None


class FeedbackWorkflowPresetResponse(BaseModel):
    id: str
    name: str
    description: str
    target_mode: str = "agent_profile"
    agent_profile_id: str | None = None
    includes_reviewer: bool = False
    default: bool = False


class FeedbackWorkflowPresetsResponse(BaseModel):
    default_preset_id: str
    presets: list[FeedbackWorkflowPresetResponse]


class AppUpdateRegistryItemResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    source_app: str = Field(alias="sourceApp")
    display_name: str = Field(alias="displayName")
    platform: str = "android"
    enabled: bool
    required_minimum_build: int | None = Field(
        default=None,
        alias="requiredMinimumBuild",
    )
    release_channel: str = Field(default="stable", alias="releaseChannel")
    release_tag_pattern: str | None = Field(default=None, alias="releaseTagPattern")
    apk_asset_pattern: str | None = Field(default=None, alias="apkAssetPattern")
    latest_asset_name: str | None = Field(default=None, alias="latestAssetName")
    private_install: bool = Field(default=False, alias="privateInstall")
    expected_package_id: str | None = Field(default=None, alias="expectedPackageId")
    preview_url: str | None = Field(default=None, alias="previewUrl")
    runtime_profile: str | None = Field(default=None, alias="runtimeProfile")
    production_ready: bool | None = Field(default=None, alias="productionReady")
    mock_or_demo: bool | None = Field(default=None, alias="mockOrDemo")
    release_metadata: dict[str, object] = Field(
        default_factory=dict,
        alias="releaseMetadata",
    )
    aliases: list[str] = Field(default_factory=list)


class AppUpdateRegistryResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str = "codex.appUpdateRegistry"
    version: int = 1
    apps: list[AppUpdateRegistryItemResponse]


class AppUpdateResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str = "codex.appUpdate"
    version: int = 1
    source_app: str = Field(alias="sourceApp")
    display_name: str | None = Field(default=None, alias="displayName")
    platform: str
    current_version: str | None = Field(default=None, alias="currentVersion")
    current_build: int | None = Field(default=None, alias="currentBuild")
    latest_version: str | None = Field(default=None, alias="latestVersion")
    latest_build: int | None = Field(default=None, alias="latestBuild")
    release_tag: str | None = Field(default=None, alias="releaseTag")
    release_url: str | None = Field(default=None, alias="releaseUrl")
    apk_url: str | None = Field(default=None, alias="apkUrl")
    apk_asset_name: str | None = Field(default=None, alias="apkAssetName")
    sha256: str | None = None
    size_bytes: int | None = Field(default=None, alias="sizeBytes")
    release_notes: str | None = Field(default=None, alias="releaseNotes")
    release_channel: str = Field(default="stable", alias="releaseChannel")
    release_prerelease: bool = Field(default=False, alias="releasePrerelease")
    private_install: bool = Field(default=False, alias="privateInstall")
    package_id: str | None = Field(default=None, alias="packageId")
    required: bool
    available: bool


class InstallableAppResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str = "codex.installableApp"
    version: int = 1
    source_app: str = Field(alias="sourceApp")
    display_name: str = Field(alias="displayName")
    repo: str
    release_channel: str = Field(default="stable", alias="releaseChannel")
    release_tag_pattern: str | None = Field(default=None, alias="releaseTagPattern")
    apk_asset_pattern: str | None = Field(default=None, alias="apkAssetPattern")
    latest_asset_name: str | None = Field(default=None, alias="latestAssetName")
    latest_version: str | None = Field(default=None, alias="latestVersion")
    latest_build: int | None = Field(default=None, alias="latestBuild")
    release_tag: str | None = Field(default=None, alias="releaseTag")
    apk_url: str | None = Field(default=None, alias="apkUrl")
    apk_asset_name: str | None = Field(default=None, alias="apkAssetName")
    size_bytes: int | None = Field(default=None, alias="sizeBytes")
    sha256: str | None = None
    available: bool
    enabled: bool
    package_id: str | None = Field(default=None, alias="packageId")
    install_status_hint: str = Field(alias="installStatusHint")
    preview_url: str | None = Field(default=None, alias="previewUrl")
    runtime_profile: str | None = Field(default=None, alias="runtimeProfile")
    production_ready: bool | None = Field(default=None, alias="productionReady")
    mock_or_demo: bool | None = Field(default=None, alias="mockOrDemo")
    release_metadata: dict[str, object] = Field(
        default_factory=dict,
        alias="releaseMetadata",
    )
    aliases: list[str] = Field(default_factory=list)


class InstallableAppsResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str = "codex.installableApps"
    version: int = 1
    apps: list[InstallableAppResponse]


class InstallableAppRegistrationRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    source_app: str = Field(..., min_length=1, max_length=120, alias="sourceApp")
    display_name: str = Field(..., min_length=1, max_length=160, alias="displayName")
    repo: str = Field(..., min_length=3, max_length=200)
    release_tag_pattern: str = Field(
        default="android-v*",
        min_length=1,
        max_length=120,
        alias="releaseTagPattern",
    )
    apk_asset_pattern: str = Field(
        default="*.apk",
        min_length=1,
        max_length=160,
        alias="apkAssetPattern",
    )
    latest_asset_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=160,
        alias="latestAssetName",
    )
    required_minimum_build: int | None = Field(
        default=None,
        ge=0,
        alias="requiredMinimumBuild",
    )
    release_channel: str = Field(
        default="stable",
        min_length=1,
        max_length=40,
        alias="releaseChannel",
    )
    expected_package_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        alias="expectedPackageId",
    )
    verified_package_ids: dict[str, str] = Field(
        default_factory=dict,
        alias="verifiedPackageIds",
    )
    preview_url: str | None = Field(
        default=None,
        min_length=1,
        max_length=300,
        alias="previewUrl",
    )
    runtime_profile: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        alias="runtimeProfile",
    )
    production_ready: bool | None = Field(default=None, alias="productionReady")
    mock_or_demo: bool | None = Field(default=None, alias="mockOrDemo")
    release_metadata: dict[str, object] = Field(
        default_factory=dict,
        alias="releaseMetadata",
    )
    enabled: bool = True


class FeedbackBatchStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["codex.developerFeedbackBatch"] = "codex.developerFeedbackBatch"
    # Both are deployed contracts. Unknown versions must fail, not disappear.
    version: Literal[1, 3] = 3
    execution_mode: Literal['execute','backlog'] = Field(default='execute', validation_alias=AliasChoices('execution_mode','executionMode'))
    batch_id: str | None = Field(
        default=None,
        max_length=160,
        validation_alias=AliasChoices("batch_id", "batchId"),
    )
    sourceApp: str = Field(
        default="unknown",
        max_length=120,
        validation_alias=AliasChoices("sourceApp", "source_app"),
    )
    sourceDisplayName: str | None = Field(
        default=None,
        max_length=160,
        validation_alias=AliasChoices("sourceDisplayName", "source_display_name"),
    )
    items: list[FeedbackQueueItemRequest] = Field(default_factory=list)
    workflow_preset_id: str = Field(
        default="generator_only",
        max_length=120,
        validation_alias=AliasChoices("workflow_preset_id", "workflowPresetId"),
    )
    release_when_complete: bool = Field(
        default=False,
        validation_alias=AliasChoices("release_when_complete", "releaseWhenComplete"),
    )
    quick_ask_id: str | None = Field(
        default=None,
        max_length=160,
        validation_alias=AliasChoices("quick_ask_id", "quickAskId"),
    )
    message: str | None = Field(default=None, max_length=10000)
    session_id: str | None = None
    workspace_path: str | None = Field(
        default=None, validation_alias=AliasChoices("workspace_path", "workspacePath")
    )
    release_target: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("release_target", "releaseTarget"),
    )
    codex_options: "CodexRunOptionsRequest | None" = None

    @model_validator(mode="after")
    def coherent_sources(self):
        sources = {item.sourceApp.strip().lower() for item in self.items if item.sourceApp.strip().lower() not in ("", "unknown")}
        if self.sourceApp.strip().lower() not in ("", "unknown"):
            sources.add(self.sourceApp.strip().lower())
        if len(sources) > 1:
            raise ValueError("Feedback batch and items must belong to one sourceApp")
        ids = [item.id for item in self.items if item.id]
        if len(ids) != len(set(ids)):
            raise ValueError("Feedback item IDs must be unique")
        return self


class FeedbackQuickAskRequest(BaseModel):
    sourceApp: str = Field(
        default="unknown",
        max_length=120,
        validation_alias=AliasChoices("sourceApp", "source_app"),
    )
    sourceDisplayName: str | None = Field(
        default=None,
        max_length=160,
        validation_alias=AliasChoices("sourceDisplayName", "source_display_name"),
    )
    question: str = Field(..., min_length=1, max_length=4000)
    screenshotMimeType: str = Field(
        default="image/png",
        max_length=80,
        validation_alias=AliasChoices("screenshotMimeType", "screenshot_mime_type"),
    )
    screenshotPngBase64: str = Field(
        ...,
        validation_alias=AliasChoices("screenshotPngBase64", "screenshot_png_base64"),
    )
    selectionPoints: list[FeedbackPointRequest] = Field(default_factory=list)
    selectionBounds: dict[str, float] = Field(default_factory=dict)
    contextMetadata: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("contextMetadata", "context_metadata"),
    )
    session_id: str | None = None
    workspace_path: str | None = None
    codex_options: "CodexRunOptionsRequest | None" = None


class FeedbackQuickAskAcceptedResponse(BaseModel):
    job_id: str
    jobId: str | None = None
    session_id: str
    sessionId: str | None = None
    status: JobStatus
    provider_session_id: str | None = None
    agent_id: AgentId
    agent_type: AgentType
    quick_ask_id: str
    quickAskId: str | None = None

    @classmethod
    def from_domain(
        cls,
        job: Job,
        *,
        quick_ask_id: str,
    ) -> "FeedbackQuickAskAcceptedResponse":
        return cls(
            job_id=job.id,
            jobId=job.id,
            session_id=job.session_id,
            sessionId=job.session_id,
            status=job.status,
            provider_session_id=job.provider_session_id,
            agent_id=job.agent_id,
            agent_type=job.agent_type,
            quick_ask_id=quick_ask_id,
            quickAskId=quick_ask_id,
        )


class FeedbackQuickAskResponse(BaseModel):
    quick_ask_id: str
    quickAskId: str | None = None
    source_app: str
    source_display_name: str | None = None
    question: str
    status: str
    status_detail: str | None = None
    answer: str | None = None
    answered_at: str | None = None
    screenshot_mime_type: str
    has_screenshot: bool
    screenshot_png_base64: str | None = None
    selection_points: list[dict[str, float]] = Field(default_factory=list)
    selection_bounds: dict[str, float] = Field(default_factory=dict)
    context_metadata: dict[str, Any] = Field(default_factory=dict)
    job_id: str | None = None
    jobId: str | None = None
    session_id: str | None = None
    sessionId: str | None = None
    run_id: str | None = None
    runId: str | None = None
    workspace_path: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class CodexRunOptionsRequest(BaseModel):
    profile: str | None = Field(default=None, max_length=120)
    search_enabled: bool = False
    skill_ids: list[str] = Field(default_factory=list)
    mcp_server_ids: list[str] = Field(default_factory=list)
    config_overrides: list[str] = Field(default_factory=list)

    def to_domain(self) -> CodexRunOptions:
        return CodexRunOptions(
            profile=self.profile,
            search_enabled=self.search_enabled,
            skill_ids=tuple(self.skill_ids),
            mcp_server_ids=tuple(self.mcp_server_ids),
            config_overrides=tuple(self.config_overrides),
        ).normalized()


class CodexSkillResponse(BaseModel):
    skill_id: str
    name: str
    description: str
    source: str
    path: str


class CodexConfigProfileResponse(BaseModel):
    name: str


class CodexMcpServerResponse(BaseModel):
    server_id: str
    summary: str
    source: str = "external"
    backing_app_id: str | None = None
    status: str | None = None
    selectable: bool = True
    selectable_reason: str | None = None
    disabled_reason: str | None = None
    lookup_error: str | None = None


class CodexMcpAppToolResponse(BaseModel):
    name: str
    title: str | None = None
    description: str | None = None
    read_only: bool
    destructive: bool
    idempotent: bool
    open_world: bool
    input_schema: dict[str, Any] = Field(default_factory=dict)


class CodexMcpAppResourceResponse(BaseModel):
    name: str
    title: str | None = None
    uri: str
    description: str | None = None
    mime_type: str | None = None


class CodexMcpAppPromptArgumentResponse(BaseModel):
    name: str
    description: str | None = None
    required: bool


class CodexMcpAppPromptResponse(BaseModel):
    name: str
    title: str | None = None
    description: str | None = None
    arguments: list[CodexMcpAppPromptArgumentResponse] = Field(default_factory=list)


class CodexMcpAppPreviewResponse(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any | None = None
    is_error: bool
    error: str | None = None


class CodexMcpAppResponse(BaseModel):
    app_id: str
    name: str
    description: str
    recommended_server_id: str
    transport: str
    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    supports_ui_extension: bool = False
    ui_entry_uri: str | None = None
    spec_path: str
    installed: bool = False
    install_state: str
    server_present: bool = False
    server_presence_known: bool = False
    config_matches: bool | None = None
    tools: list[CodexMcpAppToolResponse] = Field(default_factory=list)
    resources: list[CodexMcpAppResourceResponse] = Field(default_factory=list)
    prompts: list[CodexMcpAppPromptResponse] = Field(default_factory=list)
    preview: CodexMcpAppPreviewResponse | None = None
    drift_summary: str | None = None
    disabled_reason: str | None = None
    lookup_error: str | None = None
    validation_error: str | None = None
    protocol_error: str | None = None


class SpecTargetRequest(BaseModel):
    mode: Literal["none", "new_spec", "existing_spec"]
    spec_id: str | None = Field(
        default=None,
        max_length=160,
        validation_alias=AliasChoices("spec_id", "specId"),
    )
    artifact: Literal["auto", "spec", "plan", "tasks", "diagram"] = "auto"


class SpecIntakeRegionRequest(BaseModel):
    x: float
    y: float
    width: float
    height: float


class SpecIntakeMediaItemRequest(BaseModel):
    kind: Literal[
        "text",
        "audio",
        "image",
        "crop",
        "marked_region",
        "screenshot_batch",
        "image_sequence",
    ]
    mime_type: str | None = Field(
        default=None,
        max_length=120,
        validation_alias=AliasChoices("mime_type", "mimeType"),
    )
    byte_size: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("byte_size", "byteSize"),
    )
    filename: str | None = Field(default=None, max_length=255)
    sha256: str | None = Field(default=None, max_length=128)
    text: str | None = Field(default=None, max_length=65536)
    transcript: str | None = Field(default=None, max_length=20000)
    duration_ms: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("duration_ms", "durationMs"),
    )
    source_ref: str | None = Field(
        default=None,
        max_length=255,
        validation_alias=AliasChoices("source_ref", "sourceRef"),
    )
    payload_ref: str | None = Field(
        default=None,
        max_length=500,
        validation_alias=AliasChoices("payload_ref", "payloadRef"),
    )
    region: SpecIntakeRegionRequest | None = None
    image_count: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("image_count", "imageCount"),
    )
    frame_count: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("frame_count", "frameCount"),
    )
    audio_track_count: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("audio_track_count", "audioTrackCount"),
    )
    timeline_ms: list[int] = Field(
        default_factory=list,
        validation_alias=AliasChoices("timeline_ms", "timelineMs"),
    )
    references: list[str] = Field(default_factory=list)


class SpecIntakeValidationRequest(BaseModel):
    workspace_path: str = Field(
        ...,
        min_length=1,
        max_length=4096,
        validation_alias=AliasChoices("workspace_path", "workspacePath"),
    )
    spec_target: SpecTargetRequest = Field(
        ...,
        validation_alias=AliasChoices("spec_target", "specTarget"),
    )
    intake_items: list[SpecIntakeMediaItemRequest] = Field(
        default_factory=list,
        validation_alias=AliasChoices("intake_items", "intakeItems"),
    )
    title_seed: str | None = Field(
        default=None,
        max_length=240,
        validation_alias=AliasChoices("title_seed", "titleSeed"),
    )
    workbench_spec_target: SpecTargetRequest | None = Field(
        default=None,
        validation_alias=AliasChoices("workbench_spec_target", "workbenchSpecTarget"),
    )
    bridge_spec_target: SpecTargetRequest | None = Field(
        default=None,
        validation_alias=AliasChoices("bridge_spec_target", "bridgeSpecTarget"),
    )


class SpecIntakeValidationErrorResponse(BaseModel):
    code: str
    field: str
    message: str


class SpecIntakeValidationResponse(BaseModel):
    kind: str = "codex.sddSpecIntakeValidation"
    version: int = 1
    ok: bool
    status: Literal["valid", "blocked"]
    workspace_path: str | None = None
    mode: str | None = None
    spec_id: str | None = None
    artifact: str | None = None
    spec_root: str | None = None
    media_count: int = 0
    errors: list[SpecIntakeValidationErrorResponse] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class SddIntakeItemRequest(SpecIntakeMediaItemRequest):
    pass


class SddIntakeRequest(BaseModel):
    workspace_path: str = Field(
        ...,
        min_length=1,
        max_length=4096,
        validation_alias=AliasChoices("workspace_path", "workspacePath"),
    )
    spec_target: SpecTargetRequest = Field(
        ...,
        validation_alias=AliasChoices("spec_target", "specTarget"),
    )
    items: list[SddIntakeItemRequest] = Field(default_factory=list)
    title_seed: str | None = Field(
        default=None,
        max_length=240,
        validation_alias=AliasChoices("title_seed", "titleSeed"),
    )
    job_id: str = Field(
        default="dry-run",
        max_length=120,
        validation_alias=AliasChoices("job_id", "jobId"),
    )


class SddIntakePlannedArtifactResponse(BaseModel):
    item_index: int
    kind: str
    target_path: str
    staging_path: str
    byte_size: int | None = None
    sha256: str | None = None
    retention: str


class SddIntakeDryRunResponse(BaseModel):
    kind: str = "codex.sddIntakeDryRun"
    version: int = 1
    status: Literal["dry-run", "blocked"]
    workspace_path: str | None = None
    spec_id: str | None = None
    target_root: str | None = None
    staging_root: str
    retention_hours: int = 24
    would_create: list[SddIntakePlannedArtifactResponse] = Field(default_factory=list)
    existing: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    rejected_media: list[SpecIntakeValidationErrorResponse] = Field(
        default_factory=list
    )
    next_actions: list[str] = Field(default_factory=list)


class SddSpecDryRunRequest(SpecIntakeValidationRequest):
    job_id: str = Field(
        default="dry-run",
        max_length=120,
        validation_alias=AliasChoices("job_id", "jobId"),
    )


class SddSpecMetadataProposalResponse(BaseModel):
    title: str
    description: str
    generated_title: bool
    generated_description: bool
    preserve_pinned_title: bool = False
    preserve_pinned_description: bool = False


class SddSpecCreationDryRunResponse(BaseModel):
    kind: str = "codex.sddSpecCreationDryRun"
    version: int = 1
    status: Literal["dry-run", "blocked"]
    workspace_path: str | None = None
    spec_id: str | None = None
    spec_root: str | None = None
    target_files: list[str] = Field(default_factory=list)
    metadata_proposal: SddSpecMetadataProposalResponse | None = None
    metadata_refresh_plan: list[str] = Field(default_factory=list)
    intended_artifact_updates: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    blocked_reasons: list[str] = Field(default_factory=list)
    rejected_media: list[SpecIntakeValidationErrorResponse] = Field(
        default_factory=list
    )
    existing_artifacts: list[str] = Field(default_factory=list)
    validation_errors: list[SpecIntakeValidationErrorResponse] = Field(
        default_factory=list
    )
    intake_plan: SddIntakeDryRunResponse | None = None
    next_actions: list[str] = Field(default_factory=list)


class SddSpecApplyResponse(BaseModel):
    kind: str = "codex.sddSpecApply"
    version: int = 1
    status: Literal["applied", "blocked"]
    workspace_path: str | None = None
    spec_id: str | None = None
    spec_root: str | None = None
    created: list[str] = Field(default_factory=list)
    existing: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    metadata_result: SddSpecMetadataProposalResponse | None = None
    intake_references: list[str] = Field(default_factory=list)
    post_apply_refresh: dict[str, Any] = Field(default_factory=dict)
    dry_run: SddSpecCreationDryRunResponse
    next_actions: list[str] = Field(default_factory=list)


class SddSpecEditDryRunResponse(BaseModel):
    kind: str = "codex.sddSpecEditDryRun"
    version: int = 1
    status: Literal["dry-run", "blocked"]
    workspace_path: str | None = None
    spec_id: str | None = None
    spec_root: str | None = None
    selected_artifact: str | None = None
    intended_artifact_updates: list[str] = Field(default_factory=list)
    metadata_proposal: SddSpecMetadataProposalResponse | None = None
    metadata_refresh_plan: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    blocked_reasons: list[str] = Field(default_factory=list)
    rejected_media: list[SpecIntakeValidationErrorResponse] = Field(
        default_factory=list
    )
    existing_artifacts: list[str] = Field(default_factory=list)
    validation_errors: list[SpecIntakeValidationErrorResponse] = Field(
        default_factory=list
    )
    next_actions: list[str] = Field(default_factory=list)


class SddSpecEditApplyResponse(BaseModel):
    kind: str = "codex.sddSpecEditApply"
    version: int = 1
    status: Literal["applied", "blocked", "queued"]
    workspace_path: str | None = None
    spec_id: str | None = None
    spec_root: str | None = None
    selected_artifact: str | None = None
    created: list[str] = Field(default_factory=list)
    updated: list[str] = Field(default_factory=list)
    existing: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    dry_run: SddSpecEditDryRunResponse
    job: dict[str, Any] | None = None
    next_actions: list[str] = Field(default_factory=list)


class SddCodexJobResponse(BaseModel):
    kind: str = "codex.sddCodexJob"
    version: int = 1
    job_id: str = Field(validation_alias=AliasChoices("job_id", "jobId"))
    jobId: str | None = None
    activity_state: str | None = None
    activity: dict[str, Any] = Field(default_factory=dict)
    status: Literal[
        "queued",
        "running",
        "completed",
        "failed",
        "blocked",
        "cancelled",
        "timed_out",
    ]
    process_state: str
    workspace_path: str
    job_root: str
    sandbox_root: str = ""
    target_spec_id: str
    target_artifact: str | None = None
    context_pack_id: str
    command_argv: list[str] = Field(default_factory=list)
    redacted_argv: list[str] = Field(default_factory=list)
    env_keys: list[str] = Field(default_factory=list)
    intake_references: list[str] = Field(default_factory=list)
    media_persistence: dict[str, Any] = Field(default_factory=dict)
    required_files: list[str] = Field(default_factory=list)
    blocked_reads: list[str] = Field(default_factory=list)
    routing_decisions: list[str] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    timeout_seconds: int
    created_at_epoch: int
    started_at_epoch: int | None = None
    completed_at_epoch: int | None = None
    blocked_reasons: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    retry_source_job_id: str | None = None


class SddActivityResponse(BaseModel):
    kind: str = "codex.sddActivity"
    version: int = 1
    state: str
    job_id: str = Field(validation_alias=AliasChoices("job_id", "jobId"))
    events: list[dict[str, Any]] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class SddCodexJobRetryResponse(BaseModel):
    kind: str = "codex.sddCodexJobRetry"
    version: int = 1
    status: Literal["queued", "blocked"]
    activity_state: str | None = None
    activity: dict[str, Any] = Field(default_factory=dict)
    original_job_id: str
    retry_job_id: str | None = None
    retry_eligible: bool = False
    copied_references: list[str] = Field(default_factory=list)
    blocked_reasons: list[str] = Field(default_factory=list)
    job: SddCodexJobResponse | None = None
    next_actions: list[str] = Field(default_factory=list)


class SddCodexGeneratedChangeResponse(BaseModel):
    path: str
    change_type: str
    patch_path: str | None = None
    staged_path: str | None = None
    byte_size: int = 0
    sha256: str | None = None
    blocked_reason: str | None = None
    protected_baseline: bool = False
    conflict: str | None = None


class SddCodexJobReviewResponse(BaseModel):
    kind: str = "codex.sddCodexJobReview"
    version: int = 1
    job_id: str = Field(validation_alias=AliasChoices("job_id", "jobId"))
    jobId: str | None = None
    activity_state: str | None = None
    activity: dict[str, Any] = Field(default_factory=dict)
    status: Literal["ready", "blocked", "no_changes"]
    workspace_path: str
    job_root: str
    sandbox_root: str
    target_spec_id: str
    target_artifact: str | None = None
    changed_files: list[SddCodexGeneratedChangeResponse] = Field(default_factory=list)
    patch_references: list[str] = Field(default_factory=list)
    blocked_paths: list[str] = Field(default_factory=list)
    protected_baseline_impacts: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    validation_status: str
    next_actions: list[str] = Field(default_factory=list)


class SddCodexJobApplyResponse(BaseModel):
    kind: str = "codex.sddCodexJobApply"
    version: int = 1
    job_id: str = Field(validation_alias=AliasChoices("job_id", "jobId"))
    jobId: str | None = None
    activity_state: str | None = None
    activity: dict[str, Any] = Field(default_factory=dict)
    status: Literal["applied", "blocked"]
    workspace_path: str
    target_spec_id: str
    target_artifact: str | None = None
    applied: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    post_apply_refresh: dict[str, Any] = Field(default_factory=dict)
    review: SddCodexJobReviewResponse
    next_actions: list[str] = Field(default_factory=list)


class SddMediaUploadResponse(BaseModel):
    kind: str = "codex.sddMediaUpload"
    version: int = 1
    status: Literal["staged", "blocked"]
    workspace_path: str
    intake_item: dict[str, Any] | None = None
    staged_path: str | None = None
    metadata_path: str | None = None
    blocked: list[str] = Field(default_factory=list)
    cleanup: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class SddMediaDeleteRequest(BaseModel):
    workspace_path: str = Field(
        validation_alias=AliasChoices("workspace_path", "workspacePath")
    )
    staged_path: str = Field(validation_alias=AliasChoices("staged_path", "stagedPath"))


class SddMediaCleanupRequest(BaseModel):
    workspace_path: str = Field(
        validation_alias=AliasChoices("workspace_path", "workspacePath")
    )
    dry_run: bool = Field(
        default=True,
        validation_alias=AliasChoices("dry_run", "dryRun"),
    )
    older_than_hours: int = Field(
        default=24,
        ge=0,
        validation_alias=AliasChoices("older_than_hours", "olderThanHours"),
    )


class SddMediaLifecycleResponse(BaseModel):
    kind: str = "codex.sddMediaLifecycle"
    version: int = 1
    status: Literal["deleted", "dry-run", "applied", "blocked", "consumed"]
    workspace_path: str
    staged_path: str | None = None
    lifecycle: str
    deleted: list[str] = Field(default_factory=list)
    would_delete: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    cleanup: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class SddBridgeCaptureIntakeRequest(BaseModel):
    workspace_path: str = Field(
        ...,
        min_length=1,
        max_length=4096,
        validation_alias=AliasChoices("workspace_path", "workspacePath"),
    )
    spec_target: SpecTargetRequest | None = Field(
        default=None,
        validation_alias=AliasChoices("spec_target", "specTarget"),
    )
    feedback_item_ids: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("feedback_item_ids", "feedbackItemIds"),
    )
    artifact: Literal["auto", "spec", "plan", "tasks", "diagram"] = "auto"
    job_id: str = Field(
        default="bridge-capture",
        max_length=120,
        validation_alias=AliasChoices("job_id", "jobId"),
    )


class SddBridgeCaptureIntakeResponse(BaseModel):
    kind: str = "codex.sddBridgeCaptureIntake"
    version: int = 1
    status: str
    workspace_path: str
    target_mode: str
    feedback_item_ids: list[str] = Field(default_factory=list)
    intake_items: list[dict[str, Any]] = Field(default_factory=list)
    staged_media: list[dict[str, Any]] = Field(default_factory=list)
    dry_run: dict[str, Any] | None = None
    apply_result: dict[str, Any] | None = None
    blocked: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class SddFileResponse(BaseModel):
    path: str
    title: str | None = None
    size_bytes: int
    content: str | None = None
    error: str | None = None


class SddDiagramResponse(SddFileResponse):
    diagram_type: str
    scope: str
    spec_id: str | None = None
    diagram_id: str | None = None
    source_format: str = "mermaid"
    rendered_format: str | None = None
    content_type: str = "text/plain; charset=utf-8"
    digest: str | None = None
    updated_at: str | None = None
    metadata_path: str | None = None
    renderer: str | None = None


class SddRenderedDiagramExportRequest(BaseModel):
    workspace_path: str
    spec_id: str
    diagram_id: str
    title: str | None = None
    diagram_type: str = "uml-component-svg"
    svg: str
    renderer: str | None = "diagram-mcp-rendering-engine"
    diagram_spec_id: str | None = None


class SddRenderedDiagramExportResponse(BaseModel):
    kind: str = "codex.sddRenderedDiagramExport"
    version: int = 1
    workspace_path: str
    diagram: SddDiagramResponse


class SddTaskNodeResponse(BaseModel):
    id: str
    title: str
    number: int
    status: str = "planned"
    description: str = ""
    file: SddFileResponse | None = None
    diagrams: list[SddDiagramResponse] = Field(default_factory=list)


class SddPlanNodeResponse(BaseModel):
    id: str
    title: str
    number: int
    status: str = "planned"
    description: str = ""
    file: SddFileResponse | None = None
    diagrams: list[SddDiagramResponse] = Field(default_factory=list)
    tasks: list[SddTaskNodeResponse] = Field(default_factory=list)


class SddSpecTreeResponse(BaseModel):
    file: SddFileResponse | None = None
    diagrams: list[SddDiagramResponse] = Field(default_factory=list)
    plans: list[SddPlanNodeResponse] = Field(default_factory=list)
    complete: bool = False
    missing: list[str] = Field(default_factory=list)


class SddSpecResponse(BaseModel):
    id: str
    title: str
    description: str = ""
    path: str
    lifecycle_status: str = "draft"
    traceability_status: str = "unknown"
    created_at: str | None = None
    updated_at: str | None = None
    generated_title: bool = False
    generated_description: bool = False
    user_pinned_title: bool = False
    user_pinned_description: bool = False
    task_total: int = 0
    task_completed: int = 0
    task_pending: int = 0
    last_run_state: str | None = None
    metadata_status: str = "missing"
    metadata_warnings: list[str] = Field(default_factory=list)
    metadata_stale_paths: list[str] = Field(default_factory=list)
    spec: SddFileResponse | None = None
    plan: SddFileResponse | None = None
    tasks: SddFileResponse | None = None
    spec_files: list[SddFileResponse] = Field(default_factory=list)
    plan_files: list[SddFileResponse] = Field(default_factory=list)
    task_files: list[SddFileResponse] = Field(default_factory=list)
    slice_docs: list[SddFileResponse] = Field(default_factory=list)
    diagrams: list[SddDiagramResponse] = Field(default_factory=list)
    tree: SddSpecTreeResponse | None = None
    missing: list[str] = Field(default_factory=list)


class SddProjectSummaryResponse(BaseModel):
    workspace_name: str
    workspace_path: str
    has_manifest: bool
    has_constitution: bool
    spec_count: int
    diagram_count: int
    missing_required: list[str] = Field(default_factory=list)


class SddProjectsResponse(BaseModel):
    kind: str = "codex.sddProjects"
    version: int = 1
    default_workspace_path: str | None = None
    projects: list[SddProjectSummaryResponse] = Field(default_factory=list)


class SddProjectResponse(BaseModel):
    kind: str = "codex.sddProject"
    version: int = 1
    workspace_name: str
    workspace_path: str
    required: bool
    manifest: SddFileResponse | None = None
    constitution: SddFileResponse | None = None
    architecture_diagrams: list[SddDiagramResponse] = Field(default_factory=list)
    specs: list[SddSpecResponse] = Field(default_factory=list)
    missing_required: list[str] = Field(default_factory=list)


class SddProjectLazySummaryResponse(SddProjectResponse):
    kind: str = "codex.sddProjectSummary"
    version: int = 1


class SddProjectSpecResponse(BaseModel):
    kind: str = "codex.sddProjectSpec"
    version: int = 1
    workspace_path: str
    spec: SddSpecResponse


class SddProjectDiagramsResponse(BaseModel):
    kind: str = "codex.sddProjectDiagrams"
    version: int = 1
    workspace_path: str
    diagrams: list[SddDiagramResponse] = Field(default_factory=list)


class SddDoctorCheckResponse(BaseModel):
    name: str
    status: str
    detail: str
    next_actions: list[str] = Field(default_factory=list)
    data: dict[str, Any] | None = None


class SddDoctorResponse(BaseModel):
    kind: str = "codex.sddDoctorReport"
    version: int = 1
    workspace: str
    status: str
    ok: bool
    strict: bool = False
    checks: list[SddDoctorCheckResponse] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    index_status: dict[str, Any] | None = None


class ProjectDocumentWorkspaceRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    workspace_path: str | None = Field(default=None, alias="workspacePath")
    draft_id: str | None = Field(default=None, alias="draftId")
    job_id: str | None = Field(default=None, alias="jobId")


class ProjectDocumentCharterValidationRequest(ProjectDocumentWorkspaceRequest):
    client_export: bool = Field(default=True, alias="clientExport")


class ProjectDocumentCharterRenderRequest(ProjectDocumentWorkspaceRequest):
    pass


class ProjectDocumentCharterPdfRequest(ProjectDocumentWorkspaceRequest):
    pass


class ProjectDocumentCharterReleaseRequest(ProjectDocumentWorkspaceRequest):
    version: str = Field(..., min_length=1, max_length=32)
    changed_fields: list[str] = Field(default_factory=list, alias="changedFields")
    changelog_entry: str | None = Field(
        default=None,
        alias="changelogEntry",
        max_length=10000,
    )
    client_export: bool = Field(default=True, alias="clientExport")


class ProjectDocumentsResponse(BaseModel):
    kind: str = "codex.projectDocuments"
    version: int = 1
    workspace_path: str
    workspace_name: str
    standard: str
    root: str
    source: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    modules: list[dict[str, Any]] = Field(default_factory=list)
    charter: dict[str, Any] = Field(default_factory=dict)


class ProjectDocumentCharterResponse(BaseModel):
    kind: str = "codex.projectDocumentCharter"
    version: int = 1
    workspace_path: str
    workspace_name: str
    standard: str
    source: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    brand: dict[str, Any] = Field(default_factory=dict)
    source_summary: dict[str, Any] = Field(default_factory=dict)
    render: dict[str, Any] = Field(default_factory=dict)
    render_manifest: dict[str, Any] = Field(default_factory=dict)
    validation: dict[str, Any] = Field(default_factory=dict)
    latest_release: str | None = None


class ProjectDocumentCharterValidationResponse(BaseModel):
    kind: str = "codex.projectDocumentCharterValidation"
    version: int = 1
    workspace_path: str
    validation: dict[str, Any] = Field(default_factory=dict)


class ProjectDocumentCharterRenderResponse(BaseModel):
    kind: str = "codex.projectDocumentCharterRender"
    version: int = 1
    workspace_path: str
    render: dict[str, Any] = Field(default_factory=dict)
    render_manifest: dict[str, Any] = Field(default_factory=dict)


class ProjectDocumentCharterPdfResponse(BaseModel):
    kind: str = "codex.projectDocumentCharterPdf"
    version: int = 1
    workspace_path: str
    ok: bool
    status: str
    message: str
    pdf: dict[str, Any] = Field(default_factory=dict)
    validation: dict[str, Any] = Field(default_factory=dict)


class ProjectDocumentCharterReleaseResponse(BaseModel):
    kind: str = "codex.projectDocumentCharterRelease"
    version: int = 1
    workspace_path: str
    ok: bool | None = None
    release_version: str | None = None
    release_path: str | None = None
    recommended_impact: str | None = None
    validation: dict[str, Any] = Field(default_factory=dict)
    release: dict[str, Any] = Field(default_factory=dict)


class ProjectDocumentCharterReleasesResponse(BaseModel):
    kind: str = "codex.projectDocumentCharterReleases"
    version: int = 1
    workspace_path: str
    releases: list[dict[str, Any]] = Field(default_factory=list)


class SddWorkbenchCheckResponse(BaseModel):
    name: str
    status: str
    detail: str


class SddWorkbenchHealthResponse(BaseModel):
    status: str
    spec_count: int
    diagram_count: int
    missing_required: list[str] = Field(default_factory=list)
    checks: list[SddWorkbenchCheckResponse] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class SddWorkbenchStandardsComplianceResponse(BaseModel):
    status: str
    standard_id: str | None = None
    checks: list[SddWorkbenchCheckResponse] = Field(default_factory=list)


class SddWorkbenchContextCandidateResponse(BaseModel):
    path: str
    reason: str
    rank: int


class SddWorkbenchContextPreviewResponse(BaseModel):
    status: str
    preset: str
    mode: str
    index_status: str
    error: str | None = None
    prompt: str
    required_files: list[str] = Field(default_factory=list)
    related_specs: list[SddWorkbenchContextCandidateResponse] = Field(
        default_factory=list,
    )
    related_diagrams: list[SddWorkbenchContextCandidateResponse] = Field(
        default_factory=list,
    )
    blocked_reads: list[str] = Field(default_factory=list)
    routing_decisions: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class SddWorkbenchFeatureSpecResponse(BaseModel):
    id: str
    title: str
    description: str = ""
    path: str
    lifecycle_status: str
    traceability_status: str
    created_at: str | None = None
    updated_at: str | None = None
    generated_title: bool = False
    generated_description: bool = False
    user_pinned_title: bool = False
    user_pinned_description: bool = False
    task_total: int = 0
    task_completed: int = 0
    task_pending: int = 0
    last_run_state: str | None = None
    metadata_status: str = "missing"
    metadata_warnings: list[str] = Field(default_factory=list)
    metadata_stale_paths: list[str] = Field(default_factory=list)
    available_files: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    plan_count: int
    task_file_count: int
    diagram_count: int


class SddWorkbenchBaselineResponse(BaseModel):
    artifact_type: str
    path: str
    title: str
    status: str
    protected: bool
    diagram_type: str | None = None


class SddWorkbenchTraceabilityRowResponse(BaseModel):
    spec_id: str
    spec_path: str
    status: str
    requirement_count: int
    task_count: int
    diagram_count: int
    missing_links: list[str] = Field(default_factory=list)


class SddWorkbenchImpactQueueItemResponse(BaseModel):
    scope: str
    artifact_path: str
    artifact_type: str
    impact_type: str
    status: str
    requires_review: bool
    reason: str


class SddWorkbenchViewResponse(BaseModel):
    kind: str = "codex.sddWorkbenchView"
    version: int = 1
    workspace_name: str
    workspace_path: str
    health: SddWorkbenchHealthResponse
    standards_compliance: SddWorkbenchStandardsComplianceResponse
    context_preview: SddWorkbenchContextPreviewResponse
    feature_specs: list[SddWorkbenchFeatureSpecResponse] = Field(default_factory=list)
    baselines: list[SddWorkbenchBaselineResponse] = Field(default_factory=list)
    traceability_matrix: list[SddWorkbenchTraceabilityRowResponse] = Field(
        default_factory=list,
    )
    impact_queue: list[SddWorkbenchImpactQueueItemResponse] = Field(
        default_factory=list,
    )
    preview_readiness: dict[str, Any] = Field(default_factory=dict)
    documents: dict[str, Any] = Field(default_factory=dict)


class SddWorkbenchKanbanResponse(BaseModel):
    kind: str = "codex.sddWorkbenchKanban"
    version: int = 1
    scope: dict[str, Any]
    board: dict[str, Any]
    latestUpdate: dict[str, Any] = Field(default_factory=dict)
    historySummary: dict[str, Any] = Field(default_factory=dict)
    curator: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    continuity: list[dict[str, Any]] = Field(default_factory=list)


class SddWorkbenchKanbanScopesResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str = "codex.sddWorkbenchKanbanScopes"
    version: int = 1
    workspace_path: str | None = Field(default=None, alias="workspacePath")
    scopes: list[dict[str, Any]]
    default_scope_id: str | None = Field(default=None, alias="defaultScopeId")


class SddWorkbenchKanbanHistoryResponse(BaseModel):
    kind: str = "codex.sddWorkbenchKanbanHistory"
    version: int = 1
    scopeId: str | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)
    count: int = 0


class SddWorkbenchKanbanHistoryItemResponse(BaseModel):
    kind: str = "codex.sddWorkbenchKanbanHistoryItem"
    version: int = 1
    update: dict[str, Any]


class CodexMcpAppInstallResponse(BaseModel):
    app_id: str
    server_id: str
    already_installed: bool
    reconciled: bool
    command: str
    summary: str


class CodexStatusResponse(BaseModel):
    cli_available: bool
    command: str
    version: str | None = None
    logged_in: bool = False
    auth_mode: str | None = None
    status_summary: str
    raw_status: str | None = None
    usage_available: bool = False
    usage_label: str | None = None
    usage_summary: str | None = None
    error: str | None = None


class CodexToolingResponse(BaseModel):
    status: CodexStatusResponse
    profiles: list[CodexConfigProfileResponse] = Field(default_factory=list)
    skills: list[CodexSkillResponse] = Field(default_factory=list)
    mcp_servers: list[CodexMcpServerResponse] = Field(default_factory=list)
    mcp_apps: list[CodexMcpAppResponse] = Field(default_factory=list)
    mcp_server_inventory_complete: bool = True
    mcp_raw_output: str | None = None
    mcp_error: str | None = None
    config_path: str | None = None


class MessageRecoveryRequest(BaseModel):
    action: MessageRecoveryAction


class ArchiveSessionRequest(BaseModel):
    archived: bool = False


class RenameSessionRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class GenerateSessionTitleRequest(BaseModel):
    instructions: str | None = Field(default=None, max_length=2000)


class CreateSessionRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    workspace_path: str | None = None
    agent_profile_id: str | None = Field(default=None, max_length=120)
    turn_summaries_enabled: bool = False


class AgentProfileCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    description: str = Field(default="", max_length=240)
    color_hex: str = Field(..., min_length=7, max_length=7)
    configuration: "AgentConfigurationRequest"


class AgentProfileSelectionRequest(BaseModel):
    profile_id: str = Field(..., min_length=1, max_length=120)


class AgentProfileImportItem(BaseModel):
    id: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=40)
    description: str = Field(default="", max_length=240)
    color_hex: str = Field(..., min_length=7, max_length=7)
    prompt: str = Field(..., min_length=1, max_length=12000)
    configuration: "AgentConfigurationRequest | None" = None
    is_builtin: bool = False

    def to_domain(self) -> AgentProfile:
        configuration = self.configuration.to_domain() if self.configuration else None
        return AgentProfile(
            id=self.id,
            name=self.name,
            description=self.description,
            color_hex=self.color_hex,
            prompt=self.prompt,
            configuration=configuration,
            is_builtin=self.is_builtin,
        ).normalized()


class AgentProfileImportRequest(BaseModel):
    profiles: list[AgentProfileImportItem]


class AgentProfileResponse(BaseModel):
    id: str
    name: str
    description: str
    color_hex: str
    prompt: str
    configuration: "AgentConfigurationResponse"
    is_builtin: bool = False

    @classmethod
    def from_domain(cls, profile: AgentProfile) -> "AgentProfileResponse":
        normalized = profile.normalized()
        return cls(
            id=normalized.id,
            name=normalized.name,
            description=normalized.description,
            color_hex=normalized.color_hex,
            prompt=normalized.prompt,
            configuration=AgentConfigurationResponse.from_domain(
                normalized.resolved_configuration(),
            ),
            is_builtin=normalized.is_builtin,
        )


class AutoModeConfigRequest(BaseModel):
    enabled: bool = False
    max_turns: int = Field(default=0, ge=0)
    reviewer_prompt: str | None = Field(default=None, max_length=12000)


class TurnSummaryConfigRequest(BaseModel):
    enabled: bool = False


class AgentDefinitionPayload(BaseModel):
    agent_id: AgentId
    agent_type: AgentType
    enabled: bool
    label: str = Field(..., min_length=1, max_length=40)
    prompt: str = Field(default="", max_length=12000)
    model: str | None = Field(default=None, max_length=120)
    visibility: AgentVisibilityMode
    max_turns: int = Field(..., ge=0)
    trigger_interval: int = Field(default=0, ge=0)

    @model_validator(mode="before")
    @classmethod
    def canonicalize_aliases(
        cls,
        raw: object,
    ) -> object:
        if not isinstance(raw, dict):
            return raw
        payload = dict(raw)
        for field_name in ("agent_id", "agent_type"):
            value = payload.get(field_name)
            if isinstance(value, str):
                payload[field_name] = normalize_agent_enum_value(value)
        return payload

    @model_validator(mode="after")
    def validate_prompt_requirements(self) -> "AgentDefinitionPayload":
        expected_types = {
            AgentId.GENERATOR: AgentType.GENERATOR,
            AgentId.REVIEWER: AgentType.REVIEWER,
            AgentId.SUMMARY: AgentType.SUMMARY,
            AgentId.SUPERVISOR: AgentType.SUPERVISOR,
            AgentId.QA: AgentType.QA,
            AgentId.UX: AgentType.UX,
            AgentId.SENIOR_ENGINEER: AgentType.SENIOR_ENGINEER,
            AgentId.SCRAPER: AgentType.SCRAPER,
        }
        expected_type = expected_types.get(self.agent_id)
        if expected_type is not None and self.agent_type != expected_type:
            raise ValueError(
                f"{self.agent_id.value.replace('_', ' ').title()} agent must use "
                f"{expected_type.value} type."
            )
        if self.enabled and not self.prompt.strip():
            raise ValueError(
                f"Enabled agent {self.agent_id.value} must have a non-empty prompt."
            )
        return self


class AgentConfigurationRequest(BaseModel):
    preset: AgentPreset
    display_mode: AgentDisplayMode = AgentDisplayMode.SHOW_ALL
    turn_budget_mode: TurnBudgetMode = TurnBudgetMode.EACH_AGENT
    summary_strategy: "SummaryStrategyPayload | None" = None
    agents: list[AgentDefinitionPayload]
    supervisor_member_ids: list[AgentId] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def canonicalize_aliases(
        cls,
        raw: object,
    ) -> object:
        if not isinstance(raw, dict):
            return raw
        payload = dict(raw)
        supervisor_member_ids = payload.get("supervisor_member_ids")
        if isinstance(supervisor_member_ids, list):
            payload["supervisor_member_ids"] = [
                normalize_agent_enum_value(item) if isinstance(item, str) else item
                for item in supervisor_member_ids
            ]
        return payload

    @model_validator(mode="after")
    def validate_agent_set(self) -> "AgentConfigurationRequest":
        ids = [agent.agent_id for agent in self.agents]
        if len(set(ids)) != len(ids):
            raise ValueError("Agent configuration cannot contain duplicate agent ids.")
        unknown_ids = set(ids) - set(CONFIGURABLE_AGENT_IDS)
        if unknown_ids:
            raise ValueError("Agent configuration contains unknown agent ids.")
        legacy_ids = set(LEGACY_AGENT_IDS)
        if not legacy_ids.issubset(set(ids)):
            raise ValueError(
                "Agent configuration must contain generator, reviewer, and summary."
            )
        selected_supervisor_members = set(self.supervisor_member_ids)
        if selected_supervisor_members - set(SUPERVISOR_MEMBER_AGENT_IDS):
            raise ValueError(
                "Supervisor member ids must reference qa, ux, senior_engineer, or scraper."
            )
        if self.preset == AgentPreset.SUPERVISOR and AgentId.SUPERVISOR not in set(ids):
            raise ValueError(
                "Supervisor preset requires the supervisor agent definition."
            )
        return self

    def to_domain(self) -> AgentConfiguration:
        return AgentConfiguration.from_dict(
            {
                "preset": self.preset.value,
                "display_mode": self.display_mode.value,
                "turn_budget_mode": self.turn_budget_mode.value,
                "supervisor_member_ids": [
                    agent_id.value for agent_id in self.supervisor_member_ids
                ],
                "summary_strategy": (
                    self.summary_strategy.to_domain().to_dict()
                    if self.summary_strategy is not None
                    else None
                ),
                "agents": {
                    agent.agent_id.value: {
                        "agent_id": agent.agent_id.value,
                        "agent_type": agent.agent_type.value,
                        "enabled": agent.enabled,
                        "label": agent.label,
                        "prompt": agent.prompt,
                        "model": agent.model,
                        "visibility": agent.visibility.value,
                        "max_turns": agent.max_turns,
                        "trigger_interval": agent.trigger_interval,
                    }
                    for agent in self.agents
                },
            }
        )


class AgentDefinitionResponse(BaseModel):
    agent_id: AgentId
    agent_type: AgentType
    enabled: bool
    label: str
    prompt: str
    model: str | None = None
    visibility: AgentVisibilityMode
    max_turns: int
    trigger_interval: int = 0
    provider_session_id: str | None = None


class SummaryStrategyPayload(BaseModel):
    mode: SummaryStrategyMode
    deterministic_interval: int = Field(default=3, ge=1)
    supervisor_window_start: int = Field(default=3, ge=1)
    supervisor_window_end: int = Field(default=6, ge=1)

    @model_validator(mode="after")
    def validate_window(self) -> "SummaryStrategyPayload":
        if self.supervisor_window_end < self.supervisor_window_start:
            raise ValueError("Summary strategy window end must be >= window start.")
        return self

    def to_domain(self) -> SummaryStrategy:
        return SummaryStrategy(
            mode=self.mode,
            deterministic_interval=self.deterministic_interval,
            supervisor_window_start=self.supervisor_window_start,
            supervisor_window_end=self.supervisor_window_end,
        )

    @classmethod
    def from_domain(cls, strategy: SummaryStrategy) -> "SummaryStrategyPayload":
        return cls(
            mode=strategy.mode,
            deterministic_interval=strategy.deterministic_interval,
            supervisor_window_start=strategy.supervisor_window_start,
            supervisor_window_end=strategy.supervisor_window_end,
        )


class AgentConfigurationResponse(BaseModel):
    preset: AgentPreset
    display_mode: AgentDisplayMode
    turn_budget_mode: TurnBudgetMode
    summary_strategy: SummaryStrategyPayload
    agents: list[AgentDefinitionResponse]
    supervisor_member_ids: list[AgentId] = Field(default_factory=list)

    @classmethod
    def from_domain(
        cls, configuration: AgentConfiguration
    ) -> "AgentConfigurationResponse":
        normalized = configuration.normalized()
        return cls(
            preset=normalized.preset,
            display_mode=normalized.display_mode,
            turn_budget_mode=normalized.turn_budget_mode,
            summary_strategy=SummaryStrategyPayload.from_domain(
                normalized.summary_strategy
            ),
            supervisor_member_ids=list(normalized.supervisor_member_ids),
            agents=[
                AgentDefinitionResponse(
                    agent_id=agent.agent_id,
                    agent_type=agent.agent_type,
                    enabled=agent.enabled,
                    label=agent.label,
                    prompt=agent.prompt,
                    model=agent.model,
                    visibility=agent.visibility,
                    max_turns=agent.max_turns,
                    trigger_interval=agent.trigger_interval,
                    provider_session_id=agent.provider_session_id,
                )
                for agent in normalized.agents.values()
            ],
        )


class MessageAcceptedResponse(BaseModel):
    job_id: str
    jobId: str | None = None
    session_id: str
    sessionId: str | None = None
    status: JobStatus
    provider_session_id: str | None = None
    agent_id: AgentId = AgentId.GENERATOR
    agent_type: AgentType = AgentType.GENERATOR
    feedback_batch_id: str | None = None
    batchId: str | None = None
    sourceApp: str | None = None

    @classmethod
    def from_domain(
        cls,
        job: Job,
        *,
        feedback_batch_id: str | None = None,
        source_app: str | None = None,
    ) -> "MessageAcceptedResponse":
        return cls(
            job_id=job.id,
            jobId=job.id,
            session_id=job.session_id,
            sessionId=job.session_id,
            status=job.status,
            provider_session_id=job.provider_session_id,
            agent_id=job.agent_id,
            agent_type=job.agent_type,
            feedback_batch_id=feedback_batch_id,
            batchId=feedback_batch_id,
            sourceApp=source_app,
        )


class AudioMessageAcceptedResponse(MessageAcceptedResponse):
    transcript: str

    @classmethod
    def from_domain(
        cls,
        job: Job,
        *,
        transcript: str,
    ) -> "AudioMessageAcceptedResponse":
        return cls(
            job_id=job.id,
            session_id=job.session_id,
            status=job.status,
            provider_session_id=job.provider_session_id,
            agent_id=job.agent_id,
            agent_type=job.agent_type,
            transcript=transcript,
        )


class ImageMessageAcceptedResponse(MessageAcceptedResponse):
    attached_image_name: str

    @classmethod
    def from_domain(
        cls,
        job: Job,
        *,
        attached_image_name: str,
    ) -> "ImageMessageAcceptedResponse":
        return cls(
            job_id=job.id,
            session_id=job.session_id,
            status=job.status,
            provider_session_id=job.provider_session_id,
            agent_id=job.agent_id,
            agent_type=job.agent_type,
            attached_image_name=attached_image_name,
        )


class FeedbackBatchStatusResponse(BaseModel):
    batch_id: str
    batchId: str | None = None
    source_app: str
    source_display_name: str | None = None
    status: str
    workflowStatus: str | None = None
    status_detail: str | None = None
    workflow_preset_id: str
    workflowPresetId: str | None = None
    release_when_complete: bool
    releaseWhenComplete: bool | None = None
    item_count: int
    itemCount: int | None = None
    item_ids: list[str] = Field(default_factory=list)
    job_id: str | None = None
    jobId: str | None = None
    session_id: str | None = None
    sessionId: str | None = None
    run_id: str | None = None
    runId: str | None = None
    workspace_path: str | None = None
    release_target: dict[str, Any] = Field(default_factory=dict)
    releaseTarget: dict[str, Any] | None = None
    quick_ask_id: str | None = None
    quickAskId: str | None = None
    job_status: JobStatus | None = None
    summary: str | None = None
    finalSummary: str | None = None
    summary_generated_at: str | None = None
    summary_line_count: int = 0
    notification_created_at: str | None = None
    notification_read_at: str | None = None
    notification_unread: bool = False
    notificationUnread: bool | None = None
    created_at: str
    submitted_at: str
    resolution: dict[str, Any] = Field(default_factory=dict)


class DocumentMessageAcceptedResponse(MessageAcceptedResponse):
    attached_document_name: str
    document_kind: str
    transcript: str | None = None
    extracted_text_preview: str | None = None

    @classmethod
    def from_domain(
        cls,
        job: Job,
        *,
        attached_document_name: str,
        document_kind: str,
        transcript: str | None = None,
        extracted_text_preview: str | None = None,
    ) -> "DocumentMessageAcceptedResponse":
        return cls(
            job_id=job.id,
            session_id=job.session_id,
            status=job.status,
            provider_session_id=job.provider_session_id,
            agent_id=job.agent_id,
            agent_type=job.agent_type,
            attached_document_name=attached_document_name,
            document_kind=document_kind,
            transcript=transcript,
            extracted_text_preview=extracted_text_preview,
        )


def _summary_turn_range_payload(message: ChatMessage) -> dict[str, int | None]:
    dedupe_key = (message.dedupe_key or "").strip()
    if ":summary:" not in dedupe_key:
        return {
            "summary_turn_start": None,
            "summary_turn_end": None,
        }
    raw_suffix = dedupe_key.rsplit(":summary:", maxsplit=1)[-1].strip()
    parts = raw_suffix.split(":")
    if len(parts) == 2 and all(part.isdigit() for part in parts):
        start_turn = max(1, int(parts[0]))
        end_turn = max(start_turn, int(parts[1]))
        return {
            "summary_turn_start": start_turn,
            "summary_turn_end": end_turn,
        }
    if len(parts) == 1 and parts[0].isdigit():
        end_turn = max(1, int(parts[0]))
        return {
            "summary_turn_start": 1,
            "summary_turn_end": end_turn,
        }
    return {
        "summary_turn_start": None,
        "summary_turn_end": None,
    }


class ChatMessageResponse(BaseModel):
    id: str
    role: ChatMessageRole
    author_type: ChatMessageAuthorType
    agent_id: AgentId
    agent_type: AgentType
    agent_label: str | None = None
    visibility: AgentVisibilityMode
    trigger_source: AgentTriggerSource
    run_id: str | None = None
    submission_token: str | None = None
    reason_code: ChatMessageReasonCode | None = None
    recovery_action: MessageRecoveryAction | None = None
    recovered_from_message_id: str | None = None
    superseded_by_message_id: str | None = None
    content: str
    status: ChatMessageStatus
    created_at: datetime
    updated_at: datetime
    job_id: str | None = None
    job_status: JobStatus | None = None
    job_phase: str | None = None
    job_activities: list[dict[str, str]] = Field(default_factory=list)
    job_latest_activity: str | None = None
    job_elapsed_seconds: int | None = None
    provider_session_id: str | None = None
    completed_at: datetime | None = None
    summary_turn_start: int | None = None
    summary_turn_end: int | None = None
    attachments: list["ChatMessageAttachmentResponse"] = Field(default_factory=list)

    @classmethod
    def from_domain(
        cls,
        message: ChatMessage,
        *,
        job: Job | None = None,
        expose_attachments: bool = False,
    ) -> "ChatMessageResponse":
        return cls(
            **_summary_turn_range_payload(message),
            id=message.id,
            role=message.role,
            author_type=message.author_type,
            agent_id=message.agent_id,
            agent_type=message.agent_type,
            agent_label=message.agent_label,
            visibility=message.visibility,
            trigger_source=message.trigger_source,
            run_id=message.run_id,
            submission_token=message.submission_token,
            reason_code=message.reason_code,
            recovery_action=message.recovery_action,
            recovered_from_message_id=message.recovered_from_message_id,
            superseded_by_message_id=message.superseded_by_message_id,
            content=message.content,
            status=message.status,
            created_at=message.created_at,
            updated_at=message.updated_at,
            job_id=message.job_id or (job.id if job else None),
            job_status=job.status if job else None,
            job_phase=job.phase if job else None,
            job_activities=job.activities if job else [],
            job_latest_activity=job.latest_activity if job else None,
            job_elapsed_seconds=job.elapsed_seconds if job else None,
            provider_session_id=job.provider_session_id if job else None,
            completed_at=job.completed_at if job else None,
            attachments=ChatMessageAttachmentResponse.from_job(job)
            if expose_attachments
            else [],
        )


class ChatMessageAttachmentResponse(BaseModel):
    id: str
    kind: Literal["image", "video"]
    job_id: str
    index: int
    download_url: str

    @classmethod
    def from_job(cls, job: Job | None) -> list["ChatMessageAttachmentResponse"]:
        if job is None:
            return []
        return [
            cls(
                id=f"{job.id}:image:{index}",
                kind="image",
                job_id=job.id,
                index=index,
                download_url=f"/jobs/{job.id}/attachments/{index}",
            )
            for index, _path in enumerate(job.image_paths)
        ] + [
            cls(
                id=f"{job.id}:video:{index}",
                kind="video",
                job_id=job.id,
                index=len(job.image_paths) + index,
                download_url=f"/jobs/{job.id}/attachments/{len(job.image_paths) + index}",
            )
            for index, _path in enumerate(job.video_paths)
        ]


class TurnSummarySourceMessageResponse(BaseModel):
    message_id: str
    role: ChatMessageRole
    author_type: ChatMessageAuthorType
    agent_id: AgentId
    agent_type: AgentType
    agent_label: str | None = None
    content: str | None = None
    status: ChatMessageStatus
    created_at: datetime

    @classmethod
    def from_domain(
        cls,
        message: ChatMessage,
    ) -> "TurnSummarySourceMessageResponse":
        return cls(
            message_id=message.id,
            role=message.role,
            author_type=message.author_type,
            agent_id=message.agent_id,
            agent_type=message.agent_type,
            agent_label=message.agent_label,
            content=sanitize_image_attachment_error_text(message.content),
            status=message.status,
            created_at=message.created_at,
        )


class TurnSummaryResponse(BaseModel):
    id: str
    content: str
    source_message_ids: list[str] = Field(default_factory=list)
    source_messages: list[TurnSummarySourceMessageResponse] = Field(
        default_factory=list
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(
        cls,
        summary: ChatTurnSummary,
        *,
        messages_by_id: dict[str, ChatMessage],
        source_content_limit: int | None = None,
    ) -> "TurnSummaryResponse":
        source_messages = (
            [
                TurnSummarySourceMessageResponse(
                    message_id=message.message_id,
                    role=message.role,
                    author_type=message.author_type,
                    agent_id=message.agent_id,
                    agent_type=message.agent_type,
                    agent_label=message.agent_label,
                    content=_turn_summary_source_content(
                        message.content,
                        limit=source_content_limit,
                    ),
                    status=message.status,
                    created_at=message.created_at,
                )
                for message in summary.source_messages
            ]
            if summary.source_messages
            else [
                TurnSummarySourceMessageResponse(
                    **TurnSummarySourceMessageResponse.from_domain(message).model_dump(
                        exclude={"content"}
                    ),
                    content=_turn_summary_source_content(
                        message.content,
                        limit=source_content_limit,
                    ),
                )
                for message_id in summary.source_message_ids
                if (message := messages_by_id.get(message_id)) is not None
            ]
        )
        return cls(
            id=summary.id,
            content=sanitize_image_attachment_error_text(summary.content) or "",
            source_message_ids=list(summary.source_message_ids),
            source_messages=source_messages,
            created_at=summary.created_at,
            updated_at=summary.updated_at,
        )


def _turn_summary_source_content(
    content: str | None,
    *,
    limit: int | None,
) -> str | None:
    sanitized = sanitize_image_attachment_error_text(content)
    if sanitized is None or limit is None or len(sanitized) <= limit:
        return sanitized
    if limit <= 3:
        return sanitized[:limit]
    return f"{sanitized[: limit - 3].rstrip()}..."


class ConversationProductResponse(BaseModel):
    status_line: str
    description: str
    latest_update: str | None = None
    current_focus: str | None = None
    next_step: str | None = None

    @classmethod
    def from_domain(cls, product: ConversationProduct) -> "ConversationProductResponse":
        return cls(
            status_line=product.status_line,
            description=product.description,
            latest_update=product.latest_update,
            current_focus=product.current_focus,
            next_step=product.next_step,
        )


_TOPIC_DESCRIPTION_MAX_WORDS = 7
_TOPIC_DESCRIPTION_MAX_CHARS = 64
_TOPIC_DESCRIPTION_STOPWORDS = {
    "a",
    "about",
    "add",
    "an",
    "and",
    "can",
    "could",
    "de",
    "del",
    "do",
    "el",
    "en",
    "for",
    "hacer",
    "i",
    "implement",
    "improve",
    "la",
    "las",
    "lo",
    "los",
    "me",
    "need",
    "necesito",
    "para",
    "please",
    "podemos",
    "por",
    "que",
    "quiero",
    "sobre",
    "the",
    "to",
    "un",
    "una",
    "we",
    "with",
    "y",
}


def _topic_description_for_messages(messages: list[ChatMessage]) -> str | None:
    latest_user_message = next(
        (
            message.content
            for message in reversed(messages)
            if message.role == ChatMessageRole.USER
            and message.author_type == ChatMessageAuthorType.HUMAN
            and message.content.strip()
        ),
        None,
    )
    if latest_user_message is None:
        return None

    normalized = " ".join(
        sanitize_image_attachment_error_text(latest_user_message).split()
    ).strip()
    if not normalized:
        return None

    words = re.findall(r"[\w#+./-]+", normalized, flags=re.UNICODE)
    selected: list[str] = []
    for word in words:
        cleaned = word.strip(".,:;!?()[]{}\"'")
        if not cleaned:
            continue
        if cleaned.lower() in _TOPIC_DESCRIPTION_STOPWORDS:
            continue
        selected.append(cleaned)
        if len(selected) >= _TOPIC_DESCRIPTION_MAX_WORDS:
            break

    if not selected:
        selected = words[:_TOPIC_DESCRIPTION_MAX_WORDS]
    topic = " ".join(selected).strip()
    if len(topic) > _TOPIC_DESCRIPTION_MAX_CHARS:
        topic = f"{topic[: _TOPIC_DESCRIPTION_MAX_CHARS - 3].rstrip()}..."
    return topic or None


class SessionSummaryResponse(BaseModel):
    id: str
    title: str
    archived_at: datetime | None = None
    workspace_path: str
    workspace_name: str
    turn_summaries_enabled: bool = False
    turn_summary_count: int = 0
    agent_profile_id: str
    agent_profile_name: str
    agent_profile_color: str
    provider_session_id: str | None = None
    reviewer_provider_session_id: str | None = None
    active_agent_run_id: str | None = None
    active_agent_turn_index: int = 0
    agent_configuration: AgentConfigurationResponse
    auto_mode_enabled: bool = False
    auto_max_turns: int = 0
    auto_reviewer_prompt: str | None = None
    auto_turn_index: int = 0
    origin_role: str | None = None
    reviewer_state: ReviewerLifecycleState = ReviewerLifecycleState.OFF
    conversation_product: ConversationProductResponse
    topic_description: str | None = None
    created_at: datetime
    updated_at: datetime
    last_message_at: datetime | None = None
    last_message_preview: str | None = None
    has_pending_messages: bool = False

    @classmethod
    def from_domain(
        cls,
        session: ChatSession,
        *,
        messages: list[ChatMessage],
        turn_summaries: list[ChatTurnSummary] | None = None,
        turn_summary_count: int | None = None,
        jobs_by_id: dict[str, Job] | None = None,
    ) -> "SessionSummaryResponse":
        last_message = (
            max(messages, key=lambda message: (message.created_at, message.id))
            if messages
            else None
        )
        has_pending = any(
            message.status
            in {
                ChatMessageStatus.RESERVED,
                ChatMessageStatus.SUBMISSION_PENDING,
                ChatMessageStatus.PENDING,
            }
            for message in messages
        )
        current_run = derive_current_run_execution(
            session,
            messages=messages,
            jobs_by_id=jobs_by_id,
        )
        recent_runs = derive_recent_run_executions(
            session,
            messages=messages,
            jobs_by_id=jobs_by_id,
            limit=1,
        )
        return cls(
            id=session.id,
            title=session.title,
            archived_at=session.archived_at,
            workspace_path=session.workspace_path,
            workspace_name=session.workspace_name,
            turn_summaries_enabled=session.turn_summaries_enabled,
            turn_summary_count=(
                turn_summary_count if turn_summary_count is not None
                else len(turn_summaries or [])
            ),
            agent_profile_id=session.agent_profile_id,
            agent_profile_name=session.agent_profile_name,
            agent_profile_color=session.agent_profile_color,
            provider_session_id=session.provider_session_id,
            reviewer_provider_session_id=session.reviewer_provider_session_id,
            active_agent_run_id=session.active_agent_run_id,
            active_agent_turn_index=session.active_agent_turn_index,
            agent_configuration=AgentConfigurationResponse.from_domain(
                session.agent_configuration,
            ),
            auto_mode_enabled=session.auto_mode_enabled,
            auto_max_turns=session.auto_max_turns,
            auto_reviewer_prompt=session.auto_reviewer_prompt,
            auto_turn_index=session.auto_turn_index,
            origin_role=session.origin_role,
            reviewer_state=derive_reviewer_lifecycle_state(
                session,
                messages=messages,
                jobs_by_id=jobs_by_id,
            ),
            conversation_product=ConversationProductResponse.from_domain(
                derive_conversation_product(
                    session,
                    messages=messages,
                    current_run=current_run,
                    recent_runs=recent_runs,
                )
            ),
            topic_description=_topic_description_for_messages(messages),
            created_at=session.created_at,
            updated_at=session.updated_at,
            last_message_at=last_message.created_at if last_message else None,
            last_message_preview=last_message.content[:120] if last_message else None,
            has_pending_messages=has_pending,
        )


class TranscriptWindowResponse(BaseModel):
    oldest_cursor: str | None = None
    newest_cursor: str | None = None
    has_older: bool = False
    has_newer: bool = False
    window_anchor_message_id: str | None = None
    is_partial: bool = False

    @classmethod
    def from_domain(
        cls,
        window: TranscriptWindow | None,
    ) -> "TranscriptWindowResponse":
        if window is None:
            return cls()
        return cls(
            oldest_cursor=window.oldest_cursor,
            newest_cursor=window.newest_cursor,
            has_older=window.has_older,
            has_newer=window.has_newer,
            window_anchor_message_id=window.window_anchor_message_id,
            is_partial=window.is_partial,
        )


class SessionDetailResponse(BaseModel):
    id: str
    title: str
    archived_at: datetime | None = None
    workspace_path: str
    workspace_name: str
    turn_summaries_enabled: bool = False
    agent_profile_id: str
    agent_profile_name: str
    agent_profile_color: str
    provider_session_id: str | None = None
    reviewer_provider_session_id: str | None = None
    active_agent_run_id: str | None = None
    active_agent_turn_index: int = 0
    agent_configuration: AgentConfigurationResponse
    auto_mode_enabled: bool = False
    auto_max_turns: int = 0
    auto_reviewer_prompt: str | None = None
    auto_turn_index: int = 0
    origin_role: str | None = None
    reviewer_state: ReviewerLifecycleState = ReviewerLifecycleState.OFF
    conversation_product: ConversationProductResponse
    topic_description: str | None = None
    current_run: "CurrentRunExecutionResponse | None" = None
    recent_runs: list["CurrentRunExecutionResponse"] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    messages: list[ChatMessageResponse]
    transcript_window: TranscriptWindowResponse = Field(
        default_factory=TranscriptWindowResponse
    )
    turn_summaries: list[TurnSummaryResponse] = Field(default_factory=list)

    @classmethod
    def from_domain(
        cls,
        session: ChatSession,
        *,
        messages: list[ChatMessage],
        metadata_messages: list[ChatMessage] | None = None,
        transcript_window: TranscriptWindow | None = None,
        turn_summaries: list[ChatTurnSummary] | None = None,
        jobs_by_id: dict[str, Job] | None = None,
        run_configurations_by_id: dict[str, AgentConfiguration] | None = None,
    ) -> "SessionDetailResponse":
        metadata_messages = metadata_messages or messages
        current_run = derive_current_run_execution(
            session,
            messages=metadata_messages,
            jobs_by_id=jobs_by_id,
            run_configurations_by_id=run_configurations_by_id,
        )
        recent_runs = derive_recent_run_executions(
            session,
            messages=metadata_messages,
            jobs_by_id=jobs_by_id,
            run_configurations_by_id=run_configurations_by_id,
        )
        messages_by_id = {message.id: message for message in metadata_messages}
        jobs_by_user_message_id = {
            job.user_message_id: job
            for job in (jobs_by_id or {}).values()
            if job.user_message_id is not None
        }
        return cls(
            id=session.id,
            title=session.title,
            archived_at=session.archived_at,
            workspace_path=session.workspace_path,
            workspace_name=session.workspace_name,
            turn_summaries_enabled=session.turn_summaries_enabled,
            agent_profile_id=session.agent_profile_id,
            agent_profile_name=session.agent_profile_name,
            agent_profile_color=session.agent_profile_color,
            provider_session_id=session.provider_session_id,
            reviewer_provider_session_id=session.reviewer_provider_session_id,
            active_agent_run_id=session.active_agent_run_id,
            active_agent_turn_index=session.active_agent_turn_index,
            agent_configuration=AgentConfigurationResponse.from_domain(
                session.agent_configuration
            ),
            auto_mode_enabled=session.auto_mode_enabled,
            auto_max_turns=session.auto_max_turns,
            auto_reviewer_prompt=session.auto_reviewer_prompt,
            auto_turn_index=session.auto_turn_index,
            origin_role=session.origin_role,
            reviewer_state=derive_reviewer_lifecycle_state(
                session,
                messages=metadata_messages,
                jobs_by_id=jobs_by_id,
            ),
            conversation_product=ConversationProductResponse.from_domain(
                derive_conversation_product(
                    session,
                    messages=metadata_messages,
                    current_run=current_run,
                    recent_runs=recent_runs,
                )
            ),
            topic_description=_topic_description_for_messages(metadata_messages),
            current_run=CurrentRunExecutionResponse.from_domain(current_run)
            if current_run is not None
            else None,
            recent_runs=[
                CurrentRunExecutionResponse.from_domain(run) for run in recent_runs
            ],
            created_at=session.created_at,
            updated_at=session.updated_at,
            messages=[
                ChatMessageResponse.from_domain(
                    message,
                    job=(
                        jobs_by_id.get(message.job_id)
                        if jobs_by_id and message.job_id
                        else jobs_by_user_message_id.get(message.id)
                    ),
                    expose_attachments=message.id in jobs_by_user_message_id,
                )
                for message in messages
            ],
            transcript_window=TranscriptWindowResponse.from_domain(transcript_window),
            turn_summaries=[
                TurnSummaryResponse.from_domain(
                    summary,
                    messages_by_id=messages_by_id,
                    source_content_limit=140,
                )
                for summary in (turn_summaries or [])
            ],
        )


class RunStageExecutionResponse(BaseModel):
    stage: RunStageId
    state: RunStageState
    configured: bool
    attempt_count: int = 0
    max_turns: int = 0
    has_turn_budget: bool = False
    message_id: str | None = None
    job_id: str | None = None
    job_status: JobStatus | None = None
    latest_activity: str | None = None
    started_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None

    @classmethod
    def from_domain(cls, stage: RunStageExecution) -> "RunStageExecutionResponse":
        return cls(
            stage=stage.stage,
            state=stage.state,
            configured=stage.configured,
            attempt_count=stage.attempt_count,
            max_turns=stage.max_turns,
            has_turn_budget=stage.has_turn_budget,
            message_id=stage.message_id,
            job_id=stage.job_id,
            job_status=stage.job_status,
            latest_activity=stage.latest_activity,
            started_at=stage.started_at,
            updated_at=stage.updated_at,
            completed_at=stage.completed_at,
        )


class CurrentRunExecutionResponse(BaseModel):
    run_id: str
    state: RunStageState
    is_active: bool
    preset: AgentPreset
    turn_budget_mode: TurnBudgetMode | None = None
    started_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    participant_agent_ids: list[AgentId] = Field(default_factory=list)
    call_count: int = 0
    stages: list[RunStageExecutionResponse]

    @classmethod
    def from_domain(cls, run: CurrentRunExecution) -> "CurrentRunExecutionResponse":
        return cls(
            run_id=run.run_id,
            state=run.state,
            is_active=run.is_active,
            preset=run.preset,
            turn_budget_mode=run.turn_budget_mode,
            started_at=run.started_at,
            updated_at=run.updated_at,
            completed_at=run.completed_at,
            participant_agent_ids=list(run.participant_agent_ids),
            call_count=run.call_count,
            stages=[
                RunStageExecutionResponse.from_domain(stage) for stage in run.stages
            ],
        )


class WorkspaceResponse(BaseModel):
    name: str
    path: str
    last_execution_at: datetime | None = None


class ProjectSecretUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_path: str = Field(..., min_length=1, max_length=2000)
    name: str = Field(
        ...,
        min_length=1,
        max_length=256,
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
    )
    value: str = Field(..., min_length=1, max_length=65536)


class ProjectSecretsResponse(BaseModel):
    workspace_path: str
    workspace_name: str
    env_file: Literal[".env"] = ".env"
    names: list[str] = Field(default_factory=list)


class JobResponse(BaseModel):
    job_id: str
    session_id: str
    message: str
    status: JobStatus
    response: str | None = None
    error: str | None = None
    provider_session_id: str | None = None
    conversation_kind: JobConversationKind = JobConversationKind.PRIMARY
    agent_id: AgentId = AgentId.GENERATOR
    agent_type: AgentType = AgentType.GENERATOR
    trigger_source: AgentTriggerSource = AgentTriggerSource.USER
    run_id: str | None = None
    submission_token: str | None = None
    phase: str | None = None
    activities: list[dict[str, str]] = Field(default_factory=list)
    latest_activity: str | None = None
    elapsed_seconds: int
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None

    @classmethod
    def from_domain(cls, job: Job) -> "JobResponse":
        return cls(
            job_id=job.id,
            session_id=job.session_id,
            message=job.message,
            status=job.status,
            response=job.response,
            error=job.error,
            provider_session_id=job.provider_session_id,
            conversation_kind=job.conversation_kind,
            agent_id=job.agent_id,
            agent_type=job.agent_type,
            trigger_source=job.trigger_source,
            run_id=job.run_id,
            submission_token=job.submission_token,
            phase=job.phase,
            activities=job.activities,
            latest_activity=job.latest_activity,
            elapsed_seconds=job.elapsed_seconds,
            created_at=job.created_at,
            updated_at=job.updated_at,
            completed_at=job.completed_at,
        )


class BackendDrainRequest(BaseModel):
    requested: bool = True


class BackendDrainStatusResponse(BaseModel):
    requested: bool
    ready_to_restart: bool
    active_job_count: int
    active_session_count: int
    in_flight_message_count: int
    active_jobs: list[JobResponse]
    active_session_ids: list[str]
    in_flight_message_ids: list[str]
    active_agent_run_ids: list[str] = Field(default_factory=list)
    pending_follow_up_message_ids: list[str] = Field(default_factory=list)
    sdd_codex_job_ids: list[str] = Field(default_factory=list)
    project_factory_job_ids: list[str] = Field(default_factory=list)
    domain_factory_job_ids: list[str] = Field(default_factory=list)
    unknown_blockers: list[str] = Field(default_factory=list)
    # Agentes que corren aparte: siguen trabajando durante el reinicio y no lo frenan.
    detached_job_count: int = 0
    executor: str = ""
    requested_at: datetime | None = None

    @classmethod
    def from_domain(cls, status: BackendDrainStatus) -> "BackendDrainStatusResponse":
        return cls(
            requested=status.requested,
            ready_to_restart=status.ready_to_restart,
            active_job_count=status.active_job_count,
            active_session_count=status.active_session_count,
            in_flight_message_count=status.in_flight_message_count,
            active_jobs=[JobResponse.from_domain(job) for job in status.active_jobs],
            active_session_ids=status.active_session_ids,
            in_flight_message_ids=status.in_flight_message_ids,
            active_agent_run_ids=status.active_agent_run_ids or [],
            pending_follow_up_message_ids=status.pending_follow_up_message_ids or [],
            sdd_codex_job_ids=status.sdd_codex_job_ids or [],
            project_factory_job_ids=status.project_factory_job_ids or [],
            domain_factory_job_ids=status.domain_factory_job_ids or [],
            unknown_blockers=status.unknown_blockers or [],
            detached_job_count=status.detached_job_count,
            executor=status.executor,
            requested_at=status.requested_at,
        )


class HealthResponse(BaseModel):
    status: str = "ok"
    server_name: str
    backend_version: str | None = None
    backend_commit: str | None = None
    features: dict[str, bool] = Field(default_factory=dict)
    backend_mode: str
    projects_root: str
    persistence_available: bool
    persistence_error_code: str | None = None
    persistence_error_detail: str | None = None
    audio_transcription_backend: str
    audio_transcription_resolved_backend: str
    audio_transcription_ready: bool
    audio_transcription_detail: str | None = None
    speech_synthesis_backend: str
    speech_synthesis_ready: bool
    speech_synthesis_detail: str | None = None
    speech_synthesis_voice: str | None = None
    speech_synthesis_response_format: str | None = None
    tailscale_installed: bool
    tailscale_online: bool
    tailscale_tailnet_name: str | None = None
    tailscale_device_name: str | None = None
    tailscale_magic_dns_name: str | None = None
    tailscale_ipv4: str | None = None
    tailscale_suggested_url: str | None = None
    preferred_client_url: str | None = None
    public_base_urls: list[str] = Field(default_factory=list)
    environment_identity: dict[str, Any] = Field(default_factory=dict)


class DevPipelineHandoffRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    kind: str = "bridge.devHandoff"
    version: int = 1
    source_environment: Literal["prod"] = "prod"
    target_environment: Literal["dev"] = "dev"
    operation: Literal["enqueue_only"] = "enqueue_only"
    title: str = Field(..., min_length=1, max_length=240)
    problem: str = Field(..., min_length=1, max_length=5000)
    context: str = Field(..., min_length=1, max_length=20000)
    selected_context: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    proposed_spec: str | None = Field(default=None, max_length=120)
    proposed_plan: str | None = Field(default=None, max_length=120)
    proposed_tasks: list[str] = Field(default_factory=list)
    acceptance_criteria: str = Field(..., min_length=1, max_length=10000)
    regression_tests: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    created_from_session_id: str | None = Field(default=None, max_length=120)
    created_by_action: str = Field(default="prod_dev_handoff", max_length=120)
    draft_token: str | None = Field(default=None, max_length=160)
    idempotency_key: str | None = Field(default=None, max_length=160)


class DevPipelineHandoffDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=240)
    problem: str | None = Field(default=None, max_length=5000)
    context: str | None = Field(default=None, max_length=20000)
    acceptance_criteria: str | None = Field(default=None, max_length=10000)


class DevPipelineClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: str = Field(..., min_length=1, max_length=160)


class DevPipelineMaterializeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: str = Field(..., min_length=1, max_length=160)


class DevPipelineBacklogNotifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handoff_id: str | None = Field(default=None, max_length=160)
    worker_id: str = Field(default="dev-auto-runner", min_length=1, max_length=160)


class DevPipelineBackfillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True
    spec_ids: list[str] = Field(default_factory=list)


class DevPipelineStageRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spec_id: str = Field(..., min_length=1, max_length=160)
    stage_id: str | None = Field(default=None, max_length=80)
    branch: str | None = Field(default=None, max_length=240)
    worktree_path: str | None = Field(default=None, max_length=1000)
    backend_url: str | None = Field(default=None, max_length=500)
    owner: str | None = Field(default=None, max_length=160)


class DevPipelineSessionBindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(..., min_length=1, max_length=160)
    stage_id: str = Field(..., min_length=1, max_length=80)
    workspace_path: str = Field(..., min_length=1, max_length=1000)
    branch: str = Field(..., min_length=1, max_length=240)


class DevPipelineStageSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, max_length=160)
    title: str | None = Field(default=None, max_length=240)


class DevPipelineStageRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(..., min_length=1, max_length=160)
    requested_by: str = Field(default="dev-worker", max_length=160)
    initial_prompt: str | None = Field(default=None, max_length=20000)


class DevPipelineStageRunControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_by: str = Field(default="dev-worker", max_length=160)


class DevPipelineStageLifecycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["start", "stop", "restart", "status", "logs", "healthcheck"]
    apply: bool = False


class DevPipelineMergeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_id: str = Field(..., min_length=1, max_length=80)
    requested_by: str = Field(..., min_length=1, max_length=160)
    approved: bool = False
    evidence_validated: bool = False
    validation_passed: bool | None = None
    validation_log: str | None = Field(default=None, max_length=10000)
    tests_executed: list[str] = Field(default_factory=list)


class DevPipelineMergeApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_by: str = Field(default="dev-worker", min_length=1, max_length=160)
    evidence_validated: bool = False
    validation_passed: bool | None = None
    validation_log: str | None = Field(default=None, max_length=10000)
    tests_executed: list[str] = Field(default_factory=list)


class DevPipelinePromotionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_by: str = Field(..., min_length=1, max_length=160)
    target: Literal["prod"] = "prod"
    release_tag: str | None = Field(default=None, max_length=160)
    user_approved: bool = False
    dry_run: bool = True


class DevPipelinePromotionAdvanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_by: str = Field(default="control", min_length=1, max_length=160)
    user_approved: bool = False
    dry_run: bool = True


class DevPipelineProdUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prepared_update_id: str | None = Field(default=None, max_length=160)
    update_version: str | None = Field(default=None, max_length=160)
    force_requested: bool = False
    acknowledged: bool = False
    requested_by: str | None = Field(default=None, max_length=160)
    strong_confirmation: str | None = Field(default=None, max_length=240)


class DevPipelineProdUpdatePrepareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prepared_update_id: str = Field(..., min_length=1, max_length=160)
    update_version: str | None = Field(default=None, max_length=160)
    requested_by: str = Field(default="control", min_length=1, max_length=160)


class DevPipelineProdUpdateAcknowledgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acknowledged_by: str = Field(default="operator", min_length=1, max_length=160)


class DevPipelineProdUpdateForceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_by: str = Field(default="control", min_length=1, max_length=160)
    strong_confirmation: str = Field(..., min_length=1, max_length=240)


class DevPipelineReleaseChannelValidationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    configs: list[dict[str, Any]]


class DevPipelineResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: str
    version: int = 1
    data: dict[str, Any] | list[Any]


class PersistenceIntegrityIssueResponse(BaseModel):
    table: str
    row_id: str | None = None
    field: str | None = None
    code: str
    detail: str

    @classmethod
    def from_domain(
        cls,
        issue: PersistenceDiagnosticIssue,
    ) -> "PersistenceIntegrityIssueResponse":
        return cls(
            table=issue.table,
            row_id=issue.row_id,
            field=issue.field,
            code=issue.code,
            detail=issue.detail,
        )


class PersistenceIntegrityResponse(BaseModel):
    backend: str
    is_healthy: bool
    issues: list[PersistenceIntegrityIssueResponse]


class ServerCapabilitiesResponse(BaseModel):
    supports_audio_input: bool
    supports_speech_output: bool
    supports_image_input: bool
    supports_document_input: bool
    supports_attachment_batch: bool
    supports_job_cancellation: bool
    supports_job_retry: bool
    supports_push_job_stream: bool
    supports_feedback_batches: bool = True
    supports_sdd: bool = True
    supports_project_factory: bool = True
    supports_domain_factory: bool = True
    backend_version: str | None = None
    backend_commit: str | None = None
    features: dict[str, bool] = Field(default_factory=dict)
    speech_output_backend: str
    speech_output_voice: str | None = None
    speech_output_response_format: str | None = None
    audio_max_upload_bytes: int
    image_max_upload_bytes: int
    document_max_upload_bytes: int
    document_text_char_limit: int
    feedback_source_workspace_aliases: dict[str, str] = Field(default_factory=dict)
    preferred_client_url: str | None = None
    public_base_urls: list[str] = Field(default_factory=list)


class SpeechRequest(BaseModel):
    text: str
    voice: str | None = None
    rate: str | None = None


class VoiceRoleResponse(BaseModel):
    id: str
    name: str
    voice: str
    color_hex: str
    summary: str
    session_id: str | None = None
    default: bool = False
    # Lo que este Bridge acepta desde la charla de Equipo (los viejos no lo
    # mandan): attachments, steering, rich.
    features: list[str] = Field(default_factory=list)


class VoiceTextTurnRequest(BaseModel):
    text: str
    role_id: str | None = None
    # «read»: Bruno lee la respuesta en pantalla (puede ser un poco más larga);
    # «listen» o nada: se lee en voz alta.
    output: str | None = None
    # «car»: Bruno respondió un mensaje desde Android Auto; la respuesta del rol
    # vuelve como mensaje que el auto lee en voz alta.
    origin: str | None = None
    # Continuación de un turno cortado en una pausa (job del turno anterior).
    continues: str | None = None
    # La app muestra una charla por rol: lo dicho es sólo para role_id y no
    # contesta la pregunta que otro rol dejó abierta en su propia charla.
    own_chat: bool = False
    # La app muestra Markdown y enlaces como el chat de los agentes.
    rich: bool = False
    # Si el rol está trabajando, entra en la tarea en curso; si no se puede,
    # sale como mensaje siguiente.
    steer: bool = False
    # El mismo envío otra vez (reintento) no se repite.
    client_id: str | None = Field(default=None, max_length=200)


class VoiceHistoryItem(BaseModel):
    """Una línea de la charla de un rol (texto limpio, sin instrucciones)."""

    role_id: str
    from_bruno: bool
    text: str
    at: str
    status: str  # completed | pending | failed | cancelled
    job_id: str | None = None
    message_id: str | None = None
    notice_id: str | None = None
    options: list[str] = Field(default_factory=list)
    # Bruno lo dijo mientras el rol trabajaba: entró en esa tarea.
    steered: bool = False
    attachments: list[ChatMessageAttachmentResponse] = Field(default_factory=list)
    # Con ``rich``: lo que pinta la burbuja del chat de los agentes.
    session_id: str | None = None
    phase: str | None = None
    elapsed_seconds: int | None = None
    reply: str | None = None
    activities: list[dict] | None = None
    activities_version: str | None = None


class VoiceHistoryResponse(BaseModel):
    roles: dict[str, list[VoiceHistoryItem]]


class VoiceDropReport(BaseModel):
    """Algo que Bruno dijo y el teléfono descartó o perdió (sólo métricas)."""

    reason: str = Field(max_length=40)
    dropped: bool = True
    recorded_ms: int | None = Field(default=None, ge=0, le=600_000)
    voiced_ms: int | None = Field(default=None, ge=0, le=600_000)
    level_db: float | None = Field(default=None, ge=-200, le=20)
    noise_floor_db: float | None = Field(default=None, ge=-200, le=20)
    app_build: int | None = None
    mode: str | None = Field(default=None, max_length=20)
    detail: str | None = Field(default=None, max_length=40)


class VoiceJobResponse(BaseModel):
    job_id: str
    status: str
    response: str | None = None
    error: str | None = None
    latest_activity: str | None = None
    commentary: list[str] = Field(default_factory=list)
    # Todo lo dicho por el agente hasta ahora (crece sólo al final): el
    # teléfono lo lee en voz alta frase por frase mientras se genera.
    spoken_text: str = ""
    # Botones de respuesta rápida cuando el rol pidió una decisión (2 a 4,
    # sólo con la respuesta terminada). Tocar uno = Bruno dice ese texto.
    options: list[str] = Field(default_factory=list)
    quick_ready: bool = False
    quick_reply: str | None = None
    # Con ``rich``: lo que pinta la burbuja del chat de los agentes.
    session_id: str | None = None
    phase: str | None = None
    elapsed_seconds: int | None = None
    reply: str | None = None
    activities: list[dict] | None = None
    activities_version: str | None = None
    # El teléfono avisa hasta dónde se escuchó (POST /voice/jobs/{id}/heard).
    track_heard: bool = False


class VoiceHeardRequest(BaseModel):
    # Letras y números dichos desde el principio de la respuesta, sin contar espacios ni signos.
    letters: int = Field(default=0, ge=0, le=100_000)
    done: bool = False


class VoiceTurnResponse(BaseModel):
    role_id: str
    role_name: str
    role_source: str
    voice: str
    color_hex: str
    transcript: str
    message: str
    session_id: str
    job_id: str
    delegation_action: str | None = None
    delegation_id: str | None = None
    # Continuación: la respuesta de este job ya no va (se unió con este turno).
    replaces_job_id: str | None = None
    # Entró en la tarea en curso (job_id): la respuesta es la de esa tarea.
    steered: bool = False
    message_id: str | None = None
    attachments: list[ChatMessageAttachmentResponse] = Field(default_factory=list)


class VoiceDelegationRequest(BaseModel):
    project: str
    request: str
    role: str | None = None
    new_chat: bool | None = None


class VoiceDelegationMessageRequest(BaseModel):
    text: str
    role: str | None = None


class VoiceExecutionCancelRequest(BaseModel):
    role: str | None = None


class NoveltyTopicRequest(BaseModel):
    role: str | None = None
    tema: str = Field(min_length=1, max_length=80)
    valor: Literal["nunca", "siempre", "normal"]


class NoveltyAnswerRequest(BaseModel):
    role: str | None = None
    start: str | None = Field(default=None, max_length=40)
    title: str | None = Field(default=None, max_length=100)


class CommitmentRequest(BaseModel):
    role: str | None = None
    quien: str | None = Field(default=None, max_length=60)
    a_quien: str | None = Field(default=None, max_length=60)
    que: str | None = Field(default=None, max_length=180)
    cuando: str | None = Field(default=None, max_length=10)
    tipo: Literal["promesa", "pedido"] = "promesa"
    paso: str | None = Field(default=None, max_length=160)
    evidencia: str | None = Field(default=None, max_length=160)


class MemoryPersonRequest(BaseModel):
    role: str | None = None
    nombre: str = Field(min_length=2, max_length=60)
    nota: str | None = Field(default=None, max_length=240)


class MemoryPreferenceRequest(BaseModel):
    role: str | None = None
    tema: str = Field(min_length=3, max_length=120)
    veredicto: Literal["sirve", "descartado"]
    motivo: str = Field(default="", max_length=200)


class BudgetRequest(BaseModel):
    role: str | None = None
    frenar: bool = False


class HuntAnswerRequest(BaseModel):
    role: str | None = None
    sirve: bool
    motivo: str = Field(default="", max_length=200)


class FaultAnswerRequest(BaseModel):
    role: str | None = None
    hacer: bool


class RadarOutcomeRequest(BaseModel):
    estado: Literal["probando", "adoptada", "descartada"]
    resultado: str = Field(default="", max_length=1000)
    enlace: str = Field(default="", max_length=300)
    falta: str = Field(default="", max_length=600)
    enlace_falta: str = Field(default="", max_length=300)


class RadarSourceRequest(BaseModel):
    role: str = Field(..., max_length=40)
    accion: Literal["sumar", "silenciar", "activar"]
    nombre: str = Field(..., min_length=2, max_length=120)
    tipo: Literal["rss", "atom", "github", "npm", "pypi", "html"] | None = None
    url: str | None = Field(default=None, max_length=400)
    frente: str | None = Field(default=None, max_length=60)


class BudgetWorkRequest(BaseModel):
    role: str | None = None
    titulo: str = Field(min_length=6, max_length=200)
    por_que: str = Field(min_length=6, max_length=800)
    evidencia: str = Field(min_length=3, max_length=800)
    tamano: Literal["chico", "medio", "grande"]
    terminado: str = Field(min_length=6, max_length=500)
    proyecto: str | None = Field(default=None, max_length=80)
    clase: Literal["", "sirve", "sdk"] = ""
    origen: str = Field(default="", max_length=40)


class OpportunityDecisionRequest(BaseModel):
    role: str | None = None
    estado: Literal["aceptada", "descartada", "hecha", "en_cola"]
    motivo: str = Field(default="", max_length=200)


class VoiceExecutionRequest(BaseModel):
    role: str | None = None
    project: str
    brief: str
    # El cliente, el enlatado o «plataforma»: decide de quién es (docs/duenos.md).
    app: str | None = Field(default=None, max_length=60)


class VoiceHandoffRequest(BaseModel):
    role: str
    # A quién se lo pasa y, si ya está lanzado, qué ejecución.
    to: str | None = Field(default=None, max_length=20)
    execution: str | None = Field(default=None, max_length=40)
    project: str | None = Field(default=None, max_length=120)
    app: str | None = Field(default=None, max_length=60)
    text: str = Field(default="", max_length=8000)


class VoiceResultOpenRequest(BaseModel):
    # Lo que Bruno escribe o dice sobre el resultado (vacío: «contame»).
    text: str | None = None
    # auto | semi | manual: cómo llegó a abrirlo.
    via: str | None = None
    output: str | None = None
    origin: str | None = None
    rich: bool = False


class VoiceSettingsRequest(BaseModel):
    notice_mode: str


class VoiceDelegationReplyResponse(BaseModel):
    action: str
    speech: str
    session_id: str | None = None
    delegation_id: str | None = None
