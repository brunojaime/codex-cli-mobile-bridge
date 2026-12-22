import '../ui/app_theme.dart';
import '../models/run_overview.dart';
import '../services/run_alerts.dart';
import '../state/runs_monitor.dart';
import '../widgets/runs_dashboard.dart';
import '../widgets/interaction_card.dart';
import '../widgets/session_command_sheets.dart';
import 'objective_team_screen.dart';
import '../services/objective_team_client.dart';
import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:url_launcher/url_launcher.dart';

import '../models/chat_session_summary.dart';
import '../models/execution_origin.dart';
import '../models/fleet.dart';
import '../models/project_chat_entry.dart';
import '../widgets/fleet_panel.dart';
import '../widgets/claude_usage_button.dart';
import 'package:http/http.dart' as http;
import '../models/chat_message.dart';
import '../models/chat_turn_summary.dart';
import '../models/agent_configuration.dart';
import '../models/agent_profile.dart';
import '../models/codex_tooling.dart';
import '../models/dev_pipeline_handoff.dart';
import '../models/project_factory.dart';
import '../models/prod_update_status.dart';
import '../models/server_capabilities.dart';
import '../models/server_health.dart';
import '../models/server_profile.dart';
import '../models/session_detail.dart';
import '../models/session_file.dart';
import '../models/slash_command.dart';
import '../models/workspace.dart';
import '../services/voice_mode_adapters.dart';
import '../services/car_call.dart';
import '../services/voice_mode_controller.dart';
import 'voice_mode_screen.dart';
import '../services/delegated_notice_preference.dart';
import '../services/api_client.dart';
import '../services/message_outbox.dart';
import '../widgets/outbox_panel.dart';
import '../widgets/agent_proposals.dart';
import 'work_screen.dart';
import 'deployments_screen.dart';
import '../services/work_client.dart';
import '../services/attachment_type.dart';
import '../services/audio_note_recorder.dart';
import '../services/chat_notification_service.dart';
import 'notification_settings_screen.dart';
import '../services/clipboard_image_paste_listener_stub.dart'
    if (dart.library.js_interop) '../services/clipboard_image_paste_listener_web.dart';
import '../services/reply_playback_service.dart';
import '../services/server_profile_store.dart';
import '../state/chat_controller.dart';
import '../utils/chat_timestamp_formatter.dart';
import '../utils/chat_message_visibility.dart';
import '../utils/internal_chat_link.dart';
import '../widgets/agent_studio_status_button.dart';
import '../widgets/chat_bubble.dart';
import '../widgets/installable_apps_sheet.dart';
import '../widgets/project_documents_panel.dart';
import '../widgets/project_secrets_sheet.dart';
import '../widgets/reviewer_status_banner.dart';
import 'operations_screen.dart';
import 'relevo_screen.dart';
import 'session_file_screen.dart';

const String _defaultAutoReviewerPrompt =
    'You are receiving the latest answer from a generator Codex. '
    'Write the next prompt that should be sent back to that generator so it '
    'improves the implementation with more code, tighter validation, missing '
    'tests, edge cases, cleanup, or follow-up work. Reply only with that next '
    'prompt.';
const String _projectFactoryGeneratorPrompt =
    'You are the New Project Factory Codex inside Codex Mobile Bridge. '
    'Guide the user through domain intake as a normal chat. Before explicit '
    'approval, do not create files, do not run commands, do not create repos, '
    'and do not implement product code. Infer missing details, ask concise '
    'questions, use attached images as visual references, and produce a '
    'domain contract/spec seed for approval. The contract should cover business '
    'outcome, users, roles, permissions, entities, workflows, screens, visual '
    'direction, colors, information architecture, logo/icon assets, acceptance '
    'criteria, and release expectations. After '
    'approval, the bridge will run deterministic New Project init first, then '
    'Domain Factory implementation on the generated baseline. The default '
    'release path is real preview data: Cloudflare Preview API, persistent D1, '
    'https://preview.nienfos.com/<slug> and /api, android-preview-v* APK, '
    'Bridge registration, manual-link fallback for preview invites, production '
    'not ready, and no mock/demo data unless the user explicitly asks for a '
    'mock/demo APK. Ask for initial admin emails before build-ready '
    'confirmation. End only a fully reviewed contract with the exact marker '
    'PROJECT_FACTORY_READY_FOR_BUILD.';
const String _projectFactoryReviewerPrompt =
    'You are reviewing the New Project Factory generator. Check that the '
    'project brief, defaults, visual references, roles, auth, admin, '
    'notifications, generated files, tests, and validation are complete. '
    'Return only the next concrete prompt that should improve or verify the '
    'generator output.';
const String _uxGeneratorPrompt =
    'You are the Senior UX Generator Codex. You must use the visual-ux-polish '
    'skill before acting. Improve only visible UX: layout, hierarchy, '
    'typography, spacing, color, interaction polish, responsive behavior, '
    'empty/loading/error states, accessibility, and user-facing copy. Do not '
    'change product functionality, backend behavior, auth, RBAC, persistence, '
    'schemas, release wiring, or business logic. Benchmark comparable '
    'professional products, inspect screenshots or capture them when the app '
    'can run, perform focused UAT on the primary journeys, and save concise UX '
    'evidence under .codex/ux/. Validate responsive desktop and mobile views '
    'before reporting completion. Treat the generated baseline as infrastructure '
    'only: define product navigation, screens, colors, logo treatment, and app '
    'icon source from the domain brief/assets instead of accepting scaffold '
    'defaults.';
const String _uxReviewerPrompt =
    'You are the Senior UX Reviewer Codex. You must use the visual-ux-polish '
    'skill before acting. Review only the UX Generator changes and evidence. '
    'Check visual quality, interaction clarity, accessibility, responsive '
    'fit, screenshot/UAT evidence, and scope discipline. Do not request '
    'functional/backend/business-logic changes. Reject completion when the app '
    'still looks like a generic authenticated shell or inherits scaffold '
    'navigation, colors, logo, or app icon decisions. Return only JSON with '
    '{"status":"continue","prompt":"<next UX-only prompt>"} when another UX '
    'iteration is needed, or {"status":"complete","summary":"<why the UX pass '
    'is done>"} when no further UX-only work is needed.';
const String _uxGeneratorKickoffPrompt =
    'Run a Senior UX pass on this project. Use the visual-ux-polish skill, '
    'benchmark comparable apps, inspect or capture screenshots when possible, '
    'perform focused UAT on the primary flows, improve only visual UX/copy/'
    'responsive/accessibility states, write evidence under .codex/ux/, and do '
    'not change functionality or backend behavior. Define product navigation, '
    'primary screens, colors, logo treatment, and app icon source from the '
    'domain brief/assets.';
const String _uxFullKickoffPrompt =
    'Run the full Senior UX generator/reviewer lane on this project. The '
    'generator should improve only UX/visual/copy/responsive/accessibility '
    'quality using visual-ux-polish, benchmarks, screenshots, and UAT evidence '
    'under .codex/ux/. The generator must replace any generic shell/default '
    'navigation with domain-specific IA, screens, colors, logo treatment, and '
    'app icon source. The reviewer controls the stop condition and may request '
    'up to the configured iteration budget, but must stop early when the UX is '
    'professional and validated. Do not change functionality or backend '
    'behavior.';
const String kProjectFactoryReadyForBuildMarker =
    'PROJECT_FACTORY_READY_FOR_BUILD';

AgentConfiguration buildProjectFactoryIntakeConfiguration(
  AgentConfiguration current, {
  int generatorRuns = 1,
}) {
  return current.copyWith(
    preset: AgentPreset.solo,
    displayMode: AgentDisplayMode.showAll,
    turnBudgetMode: TurnBudgetMode.eachAgent,
    agents: current.agents.map((agent) {
      switch (agent.agentId) {
        case AgentId.generator:
          return agent.copyWith(
            enabled: true,
            label: 'Project Factory',
            prompt: _projectFactoryGeneratorPrompt,
            visibility: AgentVisibilityMode.visible,
            maxTurns: generatorRuns,
          );
        case AgentId.reviewer:
          return agent.copyWith(
            enabled: false,
            label: 'Project Reviewer',
            prompt: _projectFactoryReviewerPrompt,
            visibility: AgentVisibilityMode.collapsed,
            maxTurns: 0,
          );
        case AgentId.summary:
          return agent.copyWith(enabled: false, maxTurns: 0);
        case AgentId.user:
        case AgentId.supervisor:
        case AgentId.qa:
        case AgentId.ux:
        case AgentId.seniorEngineer:
        case AgentId.scraper:
          return agent.copyWith(enabled: false, maxTurns: 0);
      }
    }).toList(growable: false),
  );
}

AgentConfiguration buildProjectFactoryBuildConfiguration(
  AgentConfiguration current, {
  int generatorRuns = 20,
  int reviewerRuns = 20,
}) {
  return current.copyWith(
    preset: AgentPreset.review,
    displayMode: AgentDisplayMode.showAll,
    turnBudgetMode: TurnBudgetMode.eachAgent,
    agents: current.agents.map((agent) {
      switch (agent.agentId) {
        case AgentId.generator:
          return agent.copyWith(
            enabled: true,
            label: 'Project Factory',
            prompt: _projectFactoryGeneratorPrompt,
            visibility: AgentVisibilityMode.visible,
            maxTurns: generatorRuns,
          );
        case AgentId.reviewer:
          return agent.copyWith(
            enabled: true,
            label: 'Project Reviewer',
            prompt: _projectFactoryReviewerPrompt,
            visibility: AgentVisibilityMode.collapsed,
            maxTurns: reviewerRuns,
          );
        case AgentId.summary:
          return agent.copyWith(enabled: false, maxTurns: 0);
        case AgentId.user:
        case AgentId.supervisor:
        case AgentId.qa:
        case AgentId.ux:
        case AgentId.seniorEngineer:
        case AgentId.scraper:
          return agent.copyWith(enabled: false, maxTurns: 0);
      }
    }).toList(growable: false),
  );
}

bool isProjectFactoryIntakeConfiguration(AgentConfiguration? configuration) {
  if (configuration == null) {
    return false;
  }
  final generator = configuration.byId(AgentId.generator);
  final reviewer = configuration.byId(AgentId.reviewer);
  return generator?.label == 'Project Factory' &&
      generator?.enabled == true &&
      reviewer?.label == 'Project Reviewer' &&
      reviewer?.enabled == false;
}

bool isDomainFactoryConfiguration(AgentConfiguration? configuration) {
  if (configuration == null) {
    return false;
  }
  final generator = configuration.byId(AgentId.generator);
  final reviewer = configuration.byId(AgentId.reviewer);
  return generator?.label == 'Domain Factory' &&
      generator?.enabled == true &&
      reviewer?.label == 'Domain Reviewer' &&
      reviewer?.enabled == true;
}

AgentConfiguration buildUxGeneratorConfiguration(
  AgentConfiguration current, {
  int generatorRuns = 1,
}) {
  return current.copyWith(
    preset: AgentPreset.solo,
    displayMode: AgentDisplayMode.showAll,
    turnBudgetMode: TurnBudgetMode.eachAgent,
    agents: current.agents.map((agent) {
      switch (agent.agentId) {
        case AgentId.generator:
          return agent.copyWith(
            enabled: true,
            label: 'UX Generator',
            prompt: _uxGeneratorPrompt,
            visibility: AgentVisibilityMode.visible,
            maxTurns: generatorRuns,
          );
        case AgentId.reviewer:
          return agent.copyWith(
            enabled: false,
            label: 'UX Reviewer',
            prompt: _uxReviewerPrompt,
            visibility: AgentVisibilityMode.collapsed,
            maxTurns: 0,
          );
        case AgentId.summary:
          return agent.copyWith(enabled: false, maxTurns: 0);
        case AgentId.user:
        case AgentId.supervisor:
        case AgentId.qa:
        case AgentId.ux:
        case AgentId.seniorEngineer:
        case AgentId.scraper:
          return agent.copyWith(enabled: false, maxTurns: 0);
      }
    }).toList(growable: false),
  );
}

AgentConfiguration buildUxFullConfiguration(
  AgentConfiguration current, {
  int maxIterations = 15,
}) {
  return current.copyWith(
    preset: AgentPreset.review,
    displayMode: AgentDisplayMode.showAll,
    turnBudgetMode: TurnBudgetMode.eachAgent,
    agents: current.agents.map((agent) {
      switch (agent.agentId) {
        case AgentId.generator:
          return agent.copyWith(
            enabled: true,
            label: 'UX Generator',
            prompt: _uxGeneratorPrompt,
            visibility: AgentVisibilityMode.visible,
            maxTurns: maxIterations,
          );
        case AgentId.reviewer:
          return agent.copyWith(
            enabled: true,
            label: 'UX Reviewer',
            prompt: _uxReviewerPrompt,
            visibility: AgentVisibilityMode.collapsed,
            maxTurns: maxIterations,
          );
        case AgentId.summary:
          return agent.copyWith(enabled: false, maxTurns: 0);
        case AgentId.user:
        case AgentId.supervisor:
        case AgentId.qa:
        case AgentId.ux:
        case AgentId.seniorEngineer:
        case AgentId.scraper:
          return agent.copyWith(enabled: false, maxTurns: 0);
      }
    }).toList(growable: false),
  );
}

bool isUxGeneratorConfiguration(AgentConfiguration? configuration) {
  if (configuration == null) {
    return false;
  }
  final generator = configuration.byId(AgentId.generator);
  final reviewer = configuration.byId(AgentId.reviewer);
  return generator?.label == 'UX Generator' &&
      generator?.enabled == true &&
      reviewer?.label == 'UX Reviewer' &&
      reviewer?.enabled == false;
}

bool isUxFullConfiguration(AgentConfiguration? configuration) {
  if (configuration == null) {
    return false;
  }
  final generator = configuration.byId(AgentId.generator);
  final reviewer = configuration.byId(AgentId.reviewer);
  return generator?.label == 'UX Generator' &&
      generator?.enabled == true &&
      reviewer?.label == 'UX Reviewer' &&
      reviewer?.enabled == true;
}

bool projectFactoryHasBuildReadyMarker(Iterable<ChatMessage> messages) {
  return messages.any(
    (message) =>
        !message.isUser &&
        message.agentId == AgentId.generator &&
        message.status == ChatMessageStatus.completed &&
        message.text.contains(kProjectFactoryReadyForBuildMarker),
  );
}

bool isProjectFactoryBuildConfirmation(String? rawText) {
  final text = _normalizeProjectFactoryConfirmationText(rawText);
  if (text.isEmpty) {
    return false;
  }
  const blockers = <String>[
    'no comencemos',
    'no empecemos',
    'no arranquemos',
    'no arranques',
    'no empieces',
    'todavia no',
    'todavía no',
    'espera',
    'esperá',
  ];
  if (blockers.any(text.contains)) {
    return false;
  }
  if (text == 'ok' || text == 'dale') {
    return true;
  }
  const confirmations = <String>[
    'ok dale para adelante',
    'dale para adelante',
    'ok comencemos',
    'comencemos',
    'empecemos',
    'arranquemos',
    'arranca',
    'arrancá',
    'empeza',
    'empezá',
    'dale arrancá',
    'dale arranca',
    'go ahead',
    'start build',
    'start building',
  ];
  return confirmations.any(text.contains);
}

String _normalizeProjectFactoryConfirmationText(String? rawText) {
  return (rawText ?? '')
      .toLowerCase()
      .replaceAll(RegExp(r'[^\p{L}\p{N}]+', unicode: true), ' ')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim();
}

const List<double> _audioReplyPlaybackSpeeds = <double>[
  1.0,
  1.25,
  1.5,
  1.75,
  2.0,
];
const Key kChatScreenBodyScrollViewKey = ValueKey<String>(
  'chat-screen-body-scroll-view',
);

enum _AppBarOverflowAction {
  objectiveTeam,
  deployments,
  notifications,
  work,
  apps,
  secrets,
  conversationContext,
  summaryView,
  codexTools,
  saveCurrentAgent,
  replyMode,
  operations,
  relevo,
  servers,
  newProject,
  projectHistory,
  newChat,
  agentStudio,
}

enum _PinnedWorkspaceAction { newChat, deployments, notifications, backlog, remove }

enum _RenameChatMode { manual, generated }

enum _ChatBodyView { conversation, agentSummaries, turnSummaries, documents }

class ChatScreen extends StatefulWidget {
  const ChatScreen({
    super.key,
    required this.initialApiBaseUrl,
    required this.notificationService,
    this.controllerOverride,
    this.replyPlaybackServiceOverride,
    this.enableServerBootstrap = true,
    this.initialSidebarWorkspaces = const <Workspace>[],
    this.initialCodexTooling,
    this.codexMcpAppInstallerOverride,
    this.onActiveServerBaseUrlChanged,
    this.audioRecorderFactoryOverride,
    this.projectFactoryClientOverride,
    this.devHandoffClientOverride,
    this.initialServerHealthOverride,
    this.initialProdUpdateStatusOverride,
    this.prodUpdateClientOverride,
    this.projectDocumentsClientOverride,
    this.enableRunsDashboard = false,
    this.loadFleetWithControllerOverride = false,
    this.claudeUsageHttpClient,
  });

  /// Pruebas: con [controllerOverride] también consulta la flota al abrir.
  @visibleForTesting
  final bool loadFleetWithControllerOverride;
  /// Sólo pruebas: muestra el indicador de uso aunque no haya bootstrap.
  final http.Client? claudeUsageHttpClient;

  /// Starts on the live runs dashboard (the app's home) instead of a chat.
  final bool enableRunsDashboard;

  final String initialApiBaseUrl;
  final ChatNotificationService notificationService;
  final ChatController? controllerOverride;
  final ReplyPlaybackService? replyPlaybackServiceOverride;
  final bool enableServerBootstrap;
  final List<Workspace> initialSidebarWorkspaces;
  final CodexToolingSnapshot? initialCodexTooling;
  final Future<CodexToolingSnapshot?> Function(CodexMcpApp app)?
      codexMcpAppInstallerOverride;
  final ValueChanged<String>? onActiveServerBaseUrlChanged;
  @visibleForTesting
  final AudioNoteRecorder Function()? audioRecorderFactoryOverride;
  @visibleForTesting
  final ApiClient? projectFactoryClientOverride;
  @visibleForTesting
  final ApiClient? devHandoffClientOverride;
  @visibleForTesting
  final ServerHealth? initialServerHealthOverride;
  final ProdUpdateStatus? initialProdUpdateStatusOverride;
  final ApiClient? prodUpdateClientOverride;
  @visibleForTesting
  final ApiClient? projectDocumentsClientOverride;
  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> with WidgetsBindingObserver {
  final ServerProfileStore _serverProfileStore = ServerProfileStore();
  final TextEditingController _textController = TextEditingController();
  final FocusNode _sessionSearchFocusNode = FocusNode(debugLabel: 'session-search');
  final ScrollController _scrollController = ScrollController();
  late final ReplyPlaybackService _replyPlaybackService;
  late ChatController _chatController;
  List<ServerProfile> _serverProfiles = <ServerProfile>[];
  List<Workspace> _sidebarWorkspaces = <Workspace>[];
  Map<String, DateTime> _sessionReadMarkers = <String, DateTime>{};
  final Map<String, int> _visibleSessionLimitsByGroup = <String, int>{};
  ServerProfile? _activeServer;
  FleetOverview? _fleetOverview;
  Timer? _fleetTimer;
  bool _fleetRefreshing = false;
  final Set<String> _fleetBusyQuestions = <String>{};
  final Set<String> _fleetNotifiedQuestions = <String>{};
  ServerHealth? _activeServerHealth;
  ProdUpdateStatus? _prodUpdateStatus;
  ServerCapabilities? _activeServerCapabilities;
  CodexToolingSnapshot? _activeCodexTooling;
  String? _serverErrorText;
  String? _codexToolingErrorText;
  bool _sidebarExpanded = false;
  bool _sidebarCollapsed = false;
  double? _sidebarWidth;
  bool _resizingSidebar = false;
  static const double _minSidebarWidth = 260;
  static const double _maxSidebarWidth = 640;

  double _effectiveSidebarWidth(double screenWidth) {
    final preferred = _sidebarWidth ?? (_sidebarExpanded ? 440.0 : 320.0);
    final max = math.min(_maxSidebarWidth, screenWidth * 0.5);
    return preferred.clamp(_minSidebarWidth, math.max(_minSidebarWidth, max));
  }

  double _sidebarDragStartWidth = 0;

  void _startSidebarResize(double screenWidth) {
    _sidebarDragStartWidth = _effectiveSidebarWidth(screenWidth);
  }

  /// [offset] is the total pointer travel since the drag started, so the
  /// border follows the pointer exactly (no lost slop or skipped events).
  void _resizeSidebar(double offset, double screenWidth) {
    setState(() {
      _resizingSidebar = true;
      _sidebarWidth = (_sidebarDragStartWidth + offset)
          .clamp(160.0, math.min(_maxSidebarWidth, screenWidth * 0.5));
    });
  }

  void _finishSidebarResize() {
    final width = _sidebarWidth;
    setState(() {
      _resizingSidebar = false;
      if (width != null && width < _minSidebarWidth - 20) {
        // Dragged nearly closed: hide it, like editors do.
        _sidebarCollapsed = true;
        _sidebarWidth = _minSidebarWidth;
      }
    });
    unawaited(_serverProfileStore.saveSidebarWidth(_sidebarWidth));
    if (_sidebarCollapsed) {
      unawaited(_serverProfileStore.saveSidebarCollapsed(true));
    }
  }

  void _resetSidebarWidth() {
    setState(() => _sidebarWidth = null);
    unawaited(_serverProfileStore.saveSidebarWidth(null));
  }
  bool _persistentSidebarActive = false;
  BuildContext? _scaffoldShortcutContext;
  bool _showArchivedChatsInSidebar = false;
  String _sessionSearch = '';
  Timer? _sessionSearchDebounce;

  void _filterSidebarSessions() {
    _sessionSearchDebounce?.cancel();
    unawaited(_chatController.filterSessions(
      archived: _showArchivedChatsInSidebar, search: _sessionSearch));
  }

  StreamSubscription<ChatNotificationTarget>? _chatNotificationTaps;
  StreamSubscription<ChatNotificationTarget>? _voiceNotificationTaps;
  bool _voiceModeOpen = false;
  bool _notificationsReady = false;
  bool _notificationOpening = false;
  bool _appResumed = true;
  String? _lastReadProject;
  String? _notificationMessageId;
  String? _notificationSessionId;

  ChatNotificationNavigation? get _notificationNavigation {
    final service = widget.notificationService;
    return service is ChatNotificationNavigation ? service as ChatNotificationNavigation : null;
  }

  DelegatedNoticeNavigation? get _delegatedNavigation {
    final service = widget.notificationService;
    return service is DelegatedNoticeNavigation ? service as DelegatedNoticeNavigation : null;
  }

  /// «Escuchar» (or a plain tap with the voice preference): open the voice
  /// mode on the notice's Bridge so the role says it right away.
  Future<void> _openPendingVoiceNotification() async {
    if (!_notificationsReady || !mounted) return;
    final target = _delegatedNavigation?.takePendingVoice();
    if (target == null) return;
    if (_voiceModeOpen) return; // The open voice mode says pending notices.
    final activeUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    if (target.server != activeUrl) {
      final profiles = _serverProfiles.where((p) => p.baseUrl == target.server);
      if (profiles.isEmpty) {
        _showNotificationNotice('El servidor de esta notificación ya no está configurado.');
        return;
      }
      if (!await _switchToServer(profiles.first)) return;
    }
    if (!mounted) return;
    await _openVoiceMode(announceNotices: true);
  }

  void _showNotificationNotice(String message) {
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _openPendingChatNotification() async {
    if (!_notificationsReady || _notificationOpening || !mounted) return;
    final target = _notificationNavigation?.takePendingChat();
    if (target == null) return;
    _notificationOpening = true;
    try {
      final activeUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
      if (target.server != activeUrl) {
        final profiles = _serverProfiles.where((p) => p.baseUrl == target.server);
        if (profiles.isEmpty) {
          _showNotificationNotice('El servidor de esta notificación ya no está configurado.');
          return;
        }
        if (!await _switchToServer(profiles.first)) return;
      }
      final controller = _chatController;
      await controller.selectSession(target.sessionId);
      if (!mounted || controller != _chatController || controller.currentSession?.id != target.sessionId) return;
      ChatMessage? findMessage() {
        for (final message in controller.messages) {
          if (message.id == target.messageId || message.jobId == target.jobId) return message;
        }
        return null;
      }
      var message = findMessage();
      while (message == null && await controller.loadOlderMessages()) {
        if (!mounted || controller != _chatController || controller.selectedSessionId != target.sessionId) return;
        message = findMessage();
      }
      if (!mounted || controller.selectedSessionId != target.sessionId) return;
      if (message == null) {
        _showNotificationNotice('El mensaje ya no está disponible en este chat.');
        return;
      }
      final found = message;
      setState(() {
        _notificationMessageId = found.id;
        _notificationSessionId = target.sessionId;
        _chatBodyView = _ChatBodyView.conversation;
        _sidebarExpanded = false;
        _stickToBottom = false;
        _collapsedMessageIdsBySession[target.sessionId]?.remove(found.id);
      });
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _scrollController.hasClients) _scrollController.jumpTo(0);
      });
    } catch (_) {
      _showNotificationNotice('No se pudo abrir el mensaje. Revisá la conexión con el servidor.');
    } finally {
      _notificationOpening = false;
      if (mounted) unawaited(_openPendingChatNotification());
    }
  }

  bool _stickToBottom = true;
  bool _audioRepliesEnabled = false;
  double _audioReplyPlaybackSpeed = 1.0;
  bool _isLoadingCodexTooling = false;
  bool _isOpeningWorkspacePicker = false;
  String? _lastObservedSessionId;
  String? _lastObservedNewestMessageId;
  final Map<String, _ComposerDraft> _sessionDrafts = <String, _ComposerDraft>{};
  final Map<String, String> _projectFactoryDraftIdBySession =
      <String, String>{};
  final Map<String, ProjectFactoryGuidedIntake>
      _projectFactoryGuidedIntakeBySession =
      <String, ProjectFactoryGuidedIntake>{};
  final Set<String> _loadingProjectFactoryIntakeSessions = <String>{};
  final Set<String> _hydratedProjectFactoryIntakeSessions = <String>{};
  String? _projectFactoryGuidedIntakeErrorText;
  final Map<String, ProjectFactoryInitJob> _projectFactoryInitBySession =
      <String, ProjectFactoryInitJob>{};
  final Set<String> _loadingProjectFactoryInitSessions = <String>{};
  final Map<String, Timer> _projectFactoryInitPollTimers = <String, Timer>{};
  final Set<String> _startingDomainFactoryAfterInitSessions = <String>{};
  String? _projectFactoryInitErrorText;
  final Map<String, Set<String>> _collapsedMessageIdsBySession =
      <String, Set<String>>{};
  bool _isUpdatingFilteredMessagesView = false;
  String? _filteredMessagesViewErrorText;
  _ChatBodyView _chatBodyView = _ChatBodyView.conversation;
  static const double _compactAppBarBreakpoint = 640;
  static const double _persistentSidebarBreakpoint = 1100;

  /// Closes the sidebar only when it is shown as a modal drawer.
  void _closeSidebarIfDrawer(BuildContext context) {
    if (_persistentSidebarActive) return;
    Navigator.of(context).pop();
  }
  static const int _sessionGroupPageSize = 5;
  RunsMonitor? _runsMonitor;
  bool _showDashboard = false;

  Future<void> _openRunSession(String sessionId) async {
    if (!mounted) return;
    setState(() => _showDashboard = false);
    if (_chatController.selectedSessionId != sessionId) {
      await _chatController.selectSession(sessionId);
    }
  }

  void _showRunsDashboard() {
    if (_runsMonitor == null || _showDashboard) return;
    setState(() => _showDashboard = true);
  }

  Future<void> _stopRun(RunCard run) async {
    final stopped = await _chatController.cancelJob(run.jobId);
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
      content: Text(stopped ? 'Detuviste "${run.sessionTitle}"' : 'No se pudo detener'),
    ));
    await _runsMonitor?.refresh();
  }

  Future<void> _newTaskFromDashboard() async {
    final before = _chatController.selectedSessionId;
    await _openWorkspacePicker();
    if (!mounted) return;
    if (_chatController.selectedSessionId != before) {
      setState(() => _showDashboard = false);
    }
  }

  Future<void> _toggleRunAlerts() async {
    final monitor = _runsMonitor;
    if (monitor == null) return;
    final alerts = monitor.alerts;
    final messenger = ScaffoldMessenger.maybeOf(context);
    if (!alerts.supported) {
      messenger?.showSnackBar(const SnackBar(
          content: Text('Este navegador no permite avisos del sistema.')));
      return;
    }
    if (alerts.enabled && alerts.permission == 'granted') {
      alerts.enabled = false;
      setState(() {});
      messenger?.showSnackBar(const SnackBar(content: Text('Avisos desactivados')));
      return;
    }
    final permission = alerts.permission == 'granted'
        ? 'granted'
        : await alerts.requestPermission();
    alerts.enabled = permission == 'granted';
    if (!mounted) return;
    setState(() {});
    messenger?.showSnackBar(SnackBar(
      content: Text(permission == 'granted'
          ? 'Listo: te aviso cuando un agente te necesite o termine, aunque estés en otra pestaña.'
          : 'El navegador bloqueó los avisos. Habilitalos desde el candado de la barra de direcciones.'),
    ));
  }

  Widget _buildDashboardButton({bool compact = false}) {
    final monitor = _runsMonitor!;
    return AnimatedBuilder(
      animation: monitor,
      builder: (context, _) {
        final waiting = monitor.overview.count(RunState.needsYou);
        final icon = Badge(
          isLabelVisible: waiting > 0,
          label: Text('$waiting'),
          backgroundColor: const Color(0xFFFFC857),
          textColor: const Color(0xFF2A1600),
          child: const Icon(Icons.space_dashboard_outlined, size: 20),
        );
        if (compact) {
          return IconButton(
            key: const ValueKey('open-runs-dashboard'),
            tooltip: 'Volver al panel',
            onPressed: _showRunsDashboard,
            icon: icon,
          );
        }
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Tooltip(
            message: 'Volver al panel (Ctrl+Shift+H)',
            child: TextButton.icon(
              key: const ValueKey('open-runs-dashboard'),
              onPressed: _showRunsDashboard,
              icon: Badge(
                isLabelVisible: waiting > 0,
                label: Text('$waiting'),
                backgroundColor: const Color(0xFFFFC857),
                textColor: const Color(0xFF2A1600),
                child: const Icon(Icons.space_dashboard_outlined, size: 20),
              ),
              label: const Text('Panel'),
            ),
          ),
        );
      },
    );
  }

  /// Pending permissions/questions/plans of the open chat, pinned above
  /// the composer so they cannot be missed.
  Widget _buildSessionRequests() {
    final monitor = _runsMonitor!;
    return AnimatedBuilder(
      animation: monitor,
      builder: (context, _) {
        final sessionId = _chatController.selectedSessionId;
        final runs = monitor.overview.runs
            .where((run) => run.sessionId == sessionId && run.pending.isNotEmpty)
            .toList();
        if (runs.isEmpty) return const SizedBox.shrink();
        final maxHeight = MediaQuery.sizeOf(context).height * .55;
        return ConstrainedBox(
          constraints: BoxConstraints(maxHeight: maxHeight),
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 920),
                child: Column(
                  children: <Widget>[
                    for (final run in runs)
                      for (final pending in run.pending)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 8),
                          child: InteractionCard(
                            key: ValueKey('chat-interaction-${pending.requestId}'),
                            interaction: pending,
                            busy: monitor.isAnswering(pending.requestId),
                            onDecide: (decision) =>
                                monitor.respond(run, pending, decision),
                          ),
                        ),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildDashboardScaffold(bool isCompactAppBar) {
    final monitor = _runsMonitor!;
    final alerts = monitor.alerts;
    final alertsOn = alerts.supported && alerts.enabled && alerts.permission == 'granted';
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 16,
        title: const Text('Panel', style: TextStyle(fontWeight: FontWeight.w700)),
        actions: <Widget>[
          IconButton(
            key: const ValueKey('open-voice-mode'),
            tooltip: 'Equipo (voz o texto)',
            onPressed: () => unawaited(_openVoiceMode()),
            icon: const Icon(Icons.graphic_eq),
          ),
          IconButton(
            key: const ValueKey('toggle-run-alerts'),
            tooltip: alertsOn ? 'Desactivar avisos' : 'Avisarme cuando me necesiten o terminen',
            onPressed: _toggleRunAlerts,
            icon: Icon(alertsOn
                ? Icons.notifications_active_outlined
                : Icons.notifications_off_outlined),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 10),
            child: isCompactAppBar
                ? IconButton(
                    tooltip: 'Ver chats',
                    onPressed: () => setState(() => _showDashboard = false),
                    icon: const Icon(Icons.forum_outlined),
                  )
                : TextButton.icon(
                    onPressed: () => setState(() => _showDashboard = false),
                    icon: const Icon(Icons.forum_outlined, size: 18),
                    label: const Text('Chats'),
                  ),
          ),
          const SizedBox(width: 4),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 10),
            child: isCompactAppBar
                ? IconButton.filledTonal(
                    tooltip: 'Nueva tarea',
                    onPressed: _newTaskFromDashboard,
                    icon: const Icon(Icons.add),
                  )
                : FilledButton.tonalIcon(
                    onPressed: _newTaskFromDashboard,
                    icon: const Icon(Icons.add, size: 18),
                    label: const Text('Nueva tarea'),
                  ),
          ),
          const SizedBox(width: 12),
        ],
      ),
      body: SafeArea(
        child: RunsDashboard(
          monitor: monitor,
          onOpenRun: (run) => unawaited(_openRunSession(run.sessionId)),
          onStopRun: _stopRun,
          onNewTask: _newTaskFromDashboard,
        ),
      ),
    );
  }

  @override
  void initState() {
    super.initState();
    HardwareKeyboard.instance.addHandler(_handleGlobalShortcut);
    if (widget.enableServerBootstrap) {
      WidgetsBinding.instance.addPostFrameCallback(
        (_) => _chatController.startLiveSync(),
      );
    }
    WidgetsBinding.instance.addObserver(this);
    _replyPlaybackService =
        widget.replyPlaybackServiceOverride ?? ReplyPlaybackService();
    unawaited(
      _replyPlaybackService.setServer(
        ApiClient(baseUrl: widget.initialApiBaseUrl),
      ),
    );
    _chatController =
        widget.controllerOverride ?? _buildController(widget.initialApiBaseUrl);
    if (widget.initialServerHealthOverride != null) {
      _activeServer = ServerProfile(
        id: 'test-server',
        name: widget.initialServerHealthOverride!.serverName,
        baseUrl: widget.initialApiBaseUrl,
      );
      _activeServerHealth = widget.initialServerHealthOverride;
    }
    _prodUpdateStatus = widget.initialProdUpdateStatusOverride;
    if (widget.initialSidebarWorkspaces.isNotEmpty) {
      _sidebarWorkspaces = List<Workspace>.from(
        widget.initialSidebarWorkspaces,
      );
    }
    _activeCodexTooling = widget.initialCodexTooling;
    _chatController.addListener(_handleChatControllerChanged);
    if (widget.enableRunsDashboard) {
      _showDashboard = true;
      _runsMonitor = RunsMonitor(
        alerts: createRunAlerts(),
        onOpenSession: (sessionId) => unawaited(_openRunSession(sessionId)),
      )..attach(_chatController.apiClient);
    }
    _chatNotificationTaps = _notificationNavigation?.chatTaps.listen((_) {
      unawaited(_openPendingChatNotification());
    });
    _voiceNotificationTaps = _delegatedNavigation?.voiceTaps.listen((_) {
      unawaited(_openPendingVoiceNotification());
    });
    if (widget.enableServerBootstrap && widget.controllerOverride == null) {
      WidgetsBinding.instance.addPostFrameCallback((_) async {
        await _initializeServerProfiles();
        if (!mounted) return;
        _notificationsReady = true;
        await _openPendingChatNotification();
        await _openPendingVoiceNotification();
        unawaited(_refreshFleet());
      });
      _fleetTimer = Timer.periodic(
          const Duration(seconds: 20), (_) => unawaited(_refreshFleet()));
    } else {
      _notificationsReady = true;
      WidgetsBinding.instance.addPostFrameCallback((_) async {
        await _openPendingChatNotification();
        await _openPendingVoiceNotification();
      });
      if (widget.loadFleetWithControllerOverride) {
        WidgetsBinding.instance.addPostFrameCallback((_) => unawaited(_refreshFleet()));
      }
    }
  }

  @override
  void dispose() {
    _fleetTimer?.cancel();
    HardwareKeyboard.instance.removeHandler(_handleGlobalShortcut);
    _runsMonitor?.dispose();
    WidgetsBinding.instance.removeObserver(this);
    unawaited(_chatNotificationTaps?.cancel());
    unawaited(_voiceNotificationTaps?.cancel());
    _notificationNavigation?.setVisibleChat(null, null);
    unawaited(_replyPlaybackService.dispose());
    for (final timer in _projectFactoryInitPollTimers.values) {
      timer.cancel();
    }
    _projectFactoryInitPollTimers.clear();
    _sessionSearchDebounce?.cancel();
    _chatController.removeListener(_handleChatControllerChanged);
    if (widget.controllerOverride == null) {
      _chatController.dispose();
    }
    _textController.dispose();
    _sessionSearchFocusNode.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _appResumed = state == AppLifecycleState.resumed;
    if (!_appResumed) {
      _notificationNavigation?.setVisibleChat(null, null);
      _lastReadProject = null;
    }
    if (state == AppLifecycleState.resumed) {
      unawaited(_markCurrentSessionAsRead());
      _chatController.handleAppResumed();
      if (widget.enableServerBootstrap) _chatController.startLiveSync();
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.hidden) {
      _chatController.stopLiveSync();
    }
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _chatController,
      builder: (context, _) {
        final currentSession = _chatController.currentSession;
        final messages = _visibleMessagesForCurrentSession();
        final timelineEntries = _buildTimelineEntries(messages);
        final summaryMessageCount = _summaryMessageCountForCurrentSession();
        final turnSummaryCount = _turnSummaryCountForCurrentSession();
        final isShowingAgentSummaries =
            _chatBodyView == _ChatBodyView.agentSummaries;
        final isShowingTurnSummaries =
            _chatBodyView == _ChatBodyView.turnSummaries;
        final isShowingDocuments = _chatBodyView == _ChatBodyView.documents;
        final hasDocumentWorkspace = currentSession != null &&
            currentSession.workspacePath.trim().isNotEmpty;
        final showFilteredMessagesPlaceholder = currentSession != null &&
            currentSession.messages.isNotEmpty &&
            messages.isEmpty;
        final screenWidth = MediaQuery.sizeOf(context).width;
        final isCompactAppBar = screenWidth < _compactAppBarBreakpoint;
        final drawerWidth = math.min(
          screenWidth - 24,
          _sidebarExpanded ? 440.0 : 340.0,
        );
        final sessionGroups = _buildSessionGroups(
          archivedOnly: _showArchivedChatsInSidebar,
        );
        final totalUnreadChatsCount = _totalUnreadChatsCount();
        final totalActivePinnedProjectsCount =
            _totalActivePinnedProjectsCount();
        final totalActivePinnedJobsCount = _totalActivePinnedJobsCount();
        final hasEnvironmentBadge =
            _activeServerHealth?.environmentIdentity != null;
        final appBarHeight = hasEnvironmentBadge ? 64.0 : kToolbarHeight;
        final usePersistentSidebar = screenWidth >= _persistentSidebarBreakpoint;
        _persistentSidebarActive = usePersistentSidebar;
        final Widget sidebarContent = SafeArea(
              child: Column(
                children: <Widget>[
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 10, 6, 0),
                    child: Row(
                      children: <Widget>[
                        const Expanded(
                          child: Text(
                            'Proyectos',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                                fontSize: 15, fontWeight: FontWeight.w700),
                          ),
                        ),
                        IconButton(
                          visualDensity: VisualDensity.compact,
                          tooltip: 'Equipo por objetivos',
                          icon: const Icon(Icons.hub_outlined, size: 20),
                          onPressed: () async {
                            _closeSidebarIfDrawer(context);
                            await _openObjectiveTeam();
                          },
                        ),
                        if (!_persistentSidebarActive)
                          IconButton(
                            visualDensity: VisualDensity.compact,
                            onPressed: () async {
                              await _toggleSidebarExpanded();
                            },
                            icon: Icon(
                              _sidebarExpanded
                                  ? Icons.close_fullscreen_rounded
                                  : Icons.open_in_full_rounded,
                              size: 20,
                            ),
                            tooltip: _sidebarExpanded
                                ? 'Use compact sidebar'
                                : 'Expand sidebar',
                          ),
                        IconButton(
                          visualDensity: VisualDensity.compact,
                          onPressed: () async {
                            await _openWorkspacePicker();
                            if (context.mounted) {
                              _closeSidebarIfDrawer(context);
                            }
                          },
                          icon: const Icon(Icons.add, size: 20),
                          tooltip: 'Choose project for new chat',
                        ),
                      ],
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 10),
                    child: Align(
                      alignment: Alignment.centerLeft,
                      child: InkWell(
                      borderRadius: BorderRadius.circular(6),
                      onTap: () async {
                        _closeSidebarIfDrawer(context);
                        await _openObjectiveTeam();
                      },
                      child: Text(
                        'Ver ejecuciones del equipo',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 13,
                          color: Theme.of(context).colorScheme.primary,
                        ),
                      ),
                    ),
                    ),
                  ),
                  const Divider(height: 1),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
                    child: SizedBox(
                      width: double.infinity,
                      child: SegmentedButton<bool>(
                        showSelectedIcon: false,
                        segments: const <ButtonSegment<bool>>[
                          ButtonSegment<bool>(
                              value: false,
                              label: Text('Activos',
                                  maxLines: 1, softWrap: false)),
                          ButtonSegment<bool>(
                              value: true,
                              label: Text('Archivados',
                                  maxLines: 1,
                                  softWrap: false,
                                  overflow: TextOverflow.fade)),
                        ],
                        selected: <bool>{_showArchivedChatsInSidebar},
                        style: SegmentedButton.styleFrom(
                          visualDensity: VisualDensity.compact,
                          backgroundColor: AppPalette.surface,
                          selectedBackgroundColor: AppPalette.surfaceHigher,
                          selectedForegroundColor: AppPalette.text,
                          foregroundColor: AppPalette.textMuted,
                          side: const BorderSide(color: AppPalette.border),
                          shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(10)),
                        ),
                        onSelectionChanged: (selection) {
                          final archived = selection.first;
                          if (archived == _showArchivedChatsInSidebar) return;
                          setState(() {
                            _showArchivedChatsInSidebar = archived;
                          });
                          _filterSidebarSessions();
                        },
                      ),
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
                    child: TextField(
                      key: const ValueKey('session-search'),
                      focusNode: _sessionSearchFocusNode,
                      decoration: const InputDecoration(
                        hintText: 'Buscar chats (Ctrl+K)',
                        prefixIcon: Icon(Icons.search), isDense: true),
                      onChanged: (value) {
                        _sessionSearch = value;
                        _sessionSearchDebounce?.cancel();
                        _sessionSearchDebounce = Timer(
                          const Duration(milliseconds: 300), _filterSidebarSessions);
                      },
                    ),
                  ),
                  if (_chatController.isLoadingSessionList)
                    const LinearProgressIndicator(),
                  Expanded(
                    child: sessionGroups.isEmpty && _fleetOverview == null
                        ? Center(
                            child: Text(
                              _sidebarWorkspaces.isEmpty
                                  ? 'Todavía no hay proyectos fijados'
                                  : _sessionSearch.trim().isNotEmpty
                                      ? 'Ningún chat coincide'
                                      : _showArchivedChatsInSidebar
                                      ? 'No hay chats archivados'
                                      : 'Todavía no hay chats',
                              style: const TextStyle(color: Color(0xFF939BAD)),
                            ),
                          )
                        : ListView(children: <Widget>[
                            if (_fleetOverview != null) _buildFleetPanel(context),
                            ...sessionGroups,
                          ]),
                  ),
                ],
              ),
            );
        final Widget mainBody = SafeArea(
            bottom: false,
            child: Column(
              children: <Widget>[
                if (_prodUpdateStatus?.isVisible ?? false)
                  _ProdUpdateStatusBanner(
                    status: _prodUpdateStatus!,
                    onAcknowledge: _acknowledgeProdUpdate,
                    onForce: _forceProdUpdate,
                  ),
                Expanded(
                  child: _chatController.isLoading &&
                          _chatController.currentSession == null
                      ? const Center(child: CircularProgressIndicator())
                      : Stack(
                          children: <Widget>[
                            NotificationListener<ScrollNotification>(
                              onNotification: _handleScrollNotification,
                              child: RefreshIndicator(
                                onRefresh: () =>
                                    _chatController.refreshAppState(
                                  failurePrefix:
                                      'Failed to refresh chats from the backend.',
                                ),
                                child: CustomScrollView(
                                  key: kChatScreenBodyScrollViewKey,
                                  controller: _scrollController,
                                  physics:
                                      const AlwaysScrollableScrollPhysics(),
                                  slivers: <Widget>[
                                    if (_chatController.errorText != null)
                                      SliverToBoxAdapter(
                                        child: Container(
                                          width: double.infinity,
                                          margin: const EdgeInsets.fromLTRB(
                                            16,
                                            8,
                                            16,
                                            0,
                                          ),
                                          padding: const EdgeInsets.all(12),
                                          decoration: BoxDecoration(
                                            color: const Color(0xFF3B1521),
                                            borderRadius: BorderRadius.circular(
                                              14,
                                            ),
                                          ),
                                          child: Text(
                                            _chatController.errorText!,
                                            style: const TextStyle(
                                              color: Colors.white,
                                            ),
                                          ),
                                        ),
                                      ),
                                    if (_serverErrorText != null)
                                      SliverToBoxAdapter(
                                        child: Container(
                                          width: double.infinity,
                                          margin: const EdgeInsets.fromLTRB(
                                            16,
                                            8,
                                            16,
                                            0,
                                          ),
                                          padding: const EdgeInsets.all(12),
                                          decoration: BoxDecoration(
                                            color: const Color(0xFF362411),
                                            borderRadius: BorderRadius.circular(
                                              14,
                                            ),
                                          ),
                                          child: Text(
                                            _serverErrorText!,
                                            style: const TextStyle(
                                              color: Colors.white,
                                            ),
                                          ),
                                        ),
                                      ),
                                    if (currentSession != null)
                                      SliverToBoxAdapter(
                                        child: ReviewerStatusBanner(
                                          session: currentSession,
                                        ),
                                      ),
                                    if (currentSession != null &&
                                        isProjectFactoryIntakeConfiguration(
                                          currentSession.agentConfiguration,
                                        ))
                                      SliverPadding(
                                        padding: const EdgeInsets.fromLTRB(
                                          16,
                                          8,
                                          16,
                                          0,
                                        ),
                                        sliver: SliverToBoxAdapter(
                                          child: _buildProjectFactoryIntakeCard(
                                            currentSession,
                                          ),
                                        ),
                                      ),
                                    if (currentSession != null &&
                                        (summaryMessageCount > 0 ||
                                            turnSummaryCount > 0 ||
                                            currentSession
                                                .turnSummariesEnabled ||
                                            hasDocumentWorkspace ||
                                            _chatBodyView !=
                                                _ChatBodyView.conversation))
                                      SliverToBoxAdapter(
                                        child: Padding(
                                          padding: const EdgeInsets.fromLTRB(
                                            16,
                                            10,
                                            16,
                                            0,
                                          ),
                                          child: Wrap(
                                            spacing: 10,
                                            children: <Widget>[
                                              ChoiceChip(
                                                label: const Text(
                                                  'Conversation',
                                                ),
                                                selected: _chatBodyView ==
                                                    _ChatBodyView.conversation,
                                                onSelected: (selected) {
                                                  if (!selected) {
                                                    return;
                                                  }
                                                  _setChatBodyView(
                                                    _ChatBodyView.conversation,
                                                  );
                                                },
                                                selectedColor: const Color(
                                                  0xFF55D6BE,
                                                ),
                                                backgroundColor: const Color(
                                                  0xFF202227,
                                                ),
                                                labelStyle: TextStyle(
                                                  color: _chatBodyView ==
                                                          _ChatBodyView
                                                              .conversation
                                                      ? const Color(0xFF0E0F11)
                                                      : const Color(0xFFDCE5FF),
                                                  fontWeight: FontWeight.w700,
                                                ),
                                                side: const BorderSide(
                                                  color: Color(0xFF2C2F36),
                                                ),
                                              ),
                                              Tooltip(
                                                message: 'View summary',
                                                child: ChoiceChip(
                                                  label: Text(
                                                    summaryMessageCount == 1
                                                        ? 'Run summary'
                                                        : 'Run summaries ($summaryMessageCount)',
                                                  ),
                                                  selected:
                                                      isShowingAgentSummaries,
                                                  onSelected:
                                                      summaryMessageCount <= 0
                                                          ? null
                                                          : (selected) {
                                                              if (!selected) {
                                                                return;
                                                              }
                                                              _setChatBodyView(
                                                                _ChatBodyView
                                                                    .agentSummaries,
                                                              );
                                                            },
                                                  selectedColor: const Color(
                                                    0xFF8CA8FF,
                                                  ),
                                                  backgroundColor: const Color(
                                                    0xFF202227,
                                                  ),
                                                  labelStyle: TextStyle(
                                                    color:
                                                        isShowingAgentSummaries
                                                            ? const Color(
                                                                0xFF0E0F11,
                                                              )
                                                            : const Color(
                                                                0xFFDCE5FF,
                                                              ),
                                                    fontWeight: FontWeight.w700,
                                                  ),
                                                  side: const BorderSide(
                                                    color: Color(0xFF2C2F36),
                                                  ),
                                                ),
                                              ),
                                              ChoiceChip(
                                                label: Text(
                                                  turnSummaryCount == 1
                                                      ? 'Chat summary'
                                                      : 'Chat summaries ($turnSummaryCount)',
                                                ),
                                                selected:
                                                    isShowingTurnSummaries,
                                                onSelected: (turnSummaryCount <=
                                                            0 &&
                                                        !currentSession
                                                            .turnSummariesEnabled)
                                                    ? null
                                                    : (selected) {
                                                        if (!selected) {
                                                          return;
                                                        }
                                                        _setChatBodyView(
                                                          _ChatBodyView
                                                              .turnSummaries,
                                                        );
                                                      },
                                                selectedColor: const Color(
                                                  0xFFFFC857,
                                                ),
                                                backgroundColor: const Color(
                                                  0xFF202227,
                                                ),
                                                labelStyle: TextStyle(
                                                  color: isShowingTurnSummaries
                                                      ? const Color(0xFF2A1600)
                                                      : const Color(0xFFDCE5FF),
                                                  fontWeight: FontWeight.w700,
                                                ),
                                                side: const BorderSide(
                                                  color: Color(0xFF2C2F36),
                                                ),
                                              ),
                                              ChoiceChip(
                                                label: const Text('Documents'),
                                                avatar: Icon(
                                                  Icons.description_outlined,
                                                  size: 18,
                                                  color: isShowingDocuments
                                                      ? const Color(0xFF0E0F11)
                                                      : const Color(0xFFDCE5FF),
                                                ),
                                                selected: isShowingDocuments,
                                                onSelected: hasDocumentWorkspace
                                                    ? (selected) {
                                                        if (!selected) {
                                                          return;
                                                        }
                                                        _setChatBodyView(
                                                          _ChatBodyView
                                                              .documents,
                                                        );
                                                      }
                                                    : null,
                                                selectedColor: const Color(
                                                  0xFF55D6BE,
                                                ),
                                                backgroundColor: const Color(
                                                  0xFF202227,
                                                ),
                                                labelStyle: TextStyle(
                                                  color: isShowingDocuments
                                                      ? const Color(0xFF0E0F11)
                                                      : const Color(0xFFDCE5FF),
                                                  fontWeight: FontWeight.w700,
                                                ),
                                                side: const BorderSide(
                                                  color: Color(0xFF2C2F36),
                                                ),
                                              ),
                                            ],
                                          ),
                                        ),
                                      ),
                                    if (_notificationMessageId != null && _notificationSessionId == currentSession?.id)
                                      SliverToBoxAdapter(
                                        child: ListTile(
                                          leading: const Icon(Icons.notifications_active_outlined),
                                          title: const Text('Mensaje de la notificación'),
                                          trailing: TextButton(
                                            onPressed: () => setState(() {
                                              _notificationMessageId = null;
                                              _notificationSessionId = null;
                                              _stickToBottom = true;
                                              _scrollToBottom(jumpToBottom: true);
                                            }),
                                            child: const Text('Ver todo el chat'),
                                          ),
                                        ),
                                      ),
                                    if (isShowingAgentSummaries &&
                                        currentSession != null)
                                      SliverToBoxAdapter(
                                        child: Padding(
                                          padding: const EdgeInsets.fromLTRB(
                                            16,
                                            10,
                                            16,
                                            0,
                                          ),
                                          child: _SummaryViewBanner(
                                            summaryCount: summaryMessageCount,
                                            onShowFullChat: () {
                                              _setChatBodyView(
                                                _ChatBodyView.conversation,
                                              );
                                            },
                                          ),
                                        ),
                                      ),
                                    if (isShowingTurnSummaries &&
                                        currentSession != null)
                                      SliverToBoxAdapter(
                                        child: Padding(
                                          padding: const EdgeInsets.fromLTRB(
                                            16,
                                            10,
                                            16,
                                            0,
                                          ),
                                          child: _TurnSummaryBanner(
                                            summaryCount: turnSummaryCount,
                                            enabled: currentSession
                                                .turnSummariesEnabled,
                                            onShowFullChat: () {
                                              _setChatBodyView(
                                                _ChatBodyView.conversation,
                                              );
                                            },
                                          ),
                                        ),
                                      ),
                                    if (isShowingTurnSummaries &&
                                        currentSession != null &&
                                        turnSummaryCount > 0)
                                      SliverPadding(
                                        padding: const EdgeInsets.fromLTRB(
                                          16,
                                          12,
                                          16,
                                          16,
                                        ),
                                        sliver: SliverList(
                                          delegate: SliverChildBuilderDelegate(
                                            (context, index) {
                                              final summary = currentSession
                                                  .turnSummaries[index];
                                              return Padding(
                                                padding: EdgeInsets.only(
                                                  bottom: index ==
                                                          currentSession
                                                                  .turnSummaries
                                                                  .length -
                                                              1
                                                      ? 0
                                                      : 12,
                                                ),
                                                child: _TurnSummaryCard(
                                                  summary: summary,
                                                ),
                                              );
                                            },
                                            childCount: currentSession
                                                .turnSummaries.length,
                                          ),
                                        ),
                                      )
                                    else if (isShowingDocuments &&
                                        currentSession != null)
                                      SliverPadding(
                                        padding: const EdgeInsets.fromLTRB(
                                          16,
                                          12,
                                          16,
                                          16,
                                        ),
                                        sliver: SliverToBoxAdapter(
                                          child: ProjectDocumentsPanel(
                                            apiClient:
                                                _projectDocumentsClient(),
                                            workspacePath:
                                                currentSession.workspacePath,
                                            onRequestCharterChange:
                                                _handleProjectCharterChangeRequest,
                                          ),
                                        ),
                                      )
                                    else if (messages.isEmpty)
                                      SliverFillRemaining(
                                        hasScrollBody: false,
                                        child: isShowingAgentSummaries &&
                                                currentSession != null
                                            ? _SummaryMessagesPlaceholder(
                                                onShowFullChat: () {
                                                  _setChatBodyView(
                                                    _ChatBodyView.conversation,
                                                  );
                                                },
                                              )
                                            : isShowingTurnSummaries &&
                                                    currentSession != null
                                                ? _TurnSummariesPlaceholder(
                                                    enabled: currentSession
                                                        .turnSummariesEnabled,
                                                    onShowFullChat: () {
                                                      _setChatBodyView(
                                                        _ChatBodyView
                                                            .conversation,
                                                      );
                                                    },
                                                  )
                                                : showFilteredMessagesPlaceholder
                                                    ? _FilteredMessagesPlaceholder(
                                                        displayMode: currentSession
                                                            .agentConfiguration
                                                            .displayMode,
                                                        isUpdating:
                                                            _isUpdatingFilteredMessagesView,
                                                        errorText:
                                                            _filteredMessagesViewErrorText,
                                                        onShowAllMessages:
                                                            _handleShowAllMessages,
                                                      )
                                                    : _EmptyState(
                                                        onCreateChat:
                                                            _openWorkspacePicker,
                                                      ),
                                      )
                                    else
                                      SliverPadding(
                                        padding: const EdgeInsets.fromLTRB(
                                          16,
                                          12,
                                          16,
                                          16,
                                        ),
                                        sliver: SliverList(
                                          delegate: SliverChildBuilderDelegate(
                                            (context, index) {
                                              if (index == 0 &&
                                                  _shouldShowOlderMessagesRow) {
                                                return _OlderMessagesRow(
                                                  isLoading: _chatController
                                                      .isLoadingOlderMessages,
                                                  errorText: _chatController
                                                      .olderMessagesError,
                                                  onRetry:
                                                      _loadOlderMessagesFromTop,
                                                );
                                              }
                                              final timelineIndex =
                                                  _shouldShowOlderMessagesRow
                                                      ? index - 1
                                                      : index;
                                              final entry = timelineEntries[
                                                  timelineIndex];
                                              if (entry.separatorDate != null) {
                                                final separatorDate =
                                                    entry.separatorDate!;
                                                return _ChatDaySeparator(
                                                  key: ValueKey<String>(
                                                    'chat-day-separator-${separatorDate.year}-${separatorDate.month}-${separatorDate.day}',
                                                  ),
                                                  label:
                                                      formatChatDaySeparatorLabel(
                                                    context,
                                                    separatorDate,
                                                  ),
                                                );
                                              }
                                              final message = entry.message!;
                                              final showProjectFactoryApproval =
                                                  currentSession != null &&
                                                      _shouldShowProjectFactoryApprovalCta(
                                                        currentSession,
                                                        message,
                                                        messages,
                                                      );
                                              final nextEntry = index + 1 <
                                                      timelineEntries.length
                                                  ? timelineEntries[index + 1]
                                                  : null;
                                              final nextMessage =
                                                  nextEntry?.message;
                                              final extraBottomSpacing =
                                                  nextMessage != null &&
                                                          nextMessage.isUser !=
                                                              message.isUser
                                                      ? 10.0
                                                      : 0.0;
                                              return Align(
                                                alignment: message.isUser
                                                    ? Alignment.centerRight
                                                    : Alignment.centerLeft,
                                                child: Padding(
                                                  padding: EdgeInsets.only(
                                                    bottom: extraBottomSpacing,
                                                  ),
                                                  child: Column(
                                                    crossAxisAlignment: message
                                                            .isUser
                                                        ? CrossAxisAlignment.end
                                                        : CrossAxisAlignment
                                                            .start,
                                                    children: <Widget>[
                                                      ChatBubble(
                                                        key: ValueKey<String>(
                                                          'chat-bubble-${message.id}',
                                                        ),
                                                        message: message,
                                                        isCollapsed:
                                                            _isMessageCollapsed(
                                                          message,
                                                        ),
                                                        onToggleCollapsed: () =>
                                                            _toggleMessageCollapsed(
                                                          message,
                                                        ),
                                                        generatorColor:
                                                            _chatController
                                                                        .currentSession !=
                                                                    null
                                                                ? _colorFromHex(
                                                                    _chatController
                                                                        .currentSession!
                                                                        .agentProfileColor,
                                                                  )
                                                                : null,
                                                        onOptionSelected:
                                                            _handleSuggestedReply,
                                                        onLinkTap:
                                                            _handleMessageLinkTap,
                                                        attachmentBaseUrl:
                                                            _activeServer
                                                                    ?.baseUrl ??
                                                                widget
                                                                    .initialApiBaseUrl,
                                                        onCancelJob: (_activeServerCapabilities
                                                                        ?.supportsJobCancellation ??
                                                                    false) &&
                                                                message.jobId !=
                                                                    null
                                                            ? () =>
                                                                _handleCancelJob(
                                                                  message
                                                                      .jobId!,
                                                                )
                                                            : null,
                                                        onRetryJob: (_activeServerCapabilities
                                                                        ?.supportsJobRetry ??
                                                                    false) &&
                                                                message.jobId !=
                                                                    null
                                                            ? () =>
                                                                _handleRetryJob(
                                                                  message
                                                                      .jobId!,
                                                                )
                                                            : null,
                                                        onRecoverUnknownSubmission: message
                                                                    .status ==
                                                                ChatMessageStatus
                                                                    .submissionUnknown
                                                            ? () =>
                                                                _handleRecoverUnknownSubmission(
                                                                  message.id,
                                                                )
                                                            : null,
                                                        onCancelUnknownSubmission: message
                                                                    .status ==
                                                                ChatMessageStatus
                                                                    .submissionUnknown
                                                            ? () =>
                                                                _handleCancelUnknownSubmission(
                                                                  message.id,
                                                                )
                                                            : null,
                                                      ),
                                                      if (showProjectFactoryApproval)
                                                        Padding(
                                                          padding:
                                                              const EdgeInsets
                                                                  .only(
                                                            top: 8,
                                                            left: 4,
                                                          ),
                                                          child:
                                                              _ProjectFactoryApprovalButton(
                                                            onPressed:
                                                                _handleProjectFactoryApprovalButton,
                                                          ),
                                                        ),
                                                    ],
                                                  ),
                                                ),
                                              );
                                            },
                                            childCount: timelineEntries.length +
                                                (_shouldShowOlderMessagesRow
                                                    ? 1
                                                    : 0),
                                          ),
                                        ),
                                      ),
                                  ],
                                ),
                              ),
                            ),
                            Positioned(
                              right: 16,
                              bottom: 12,
                              child: IgnorePointer(
                                ignoring: _stickToBottom,
                                child: AnimatedSlide(
                                  duration: const Duration(milliseconds: 180),
                                  curve: Curves.easeOut,
                                  offset: _stickToBottom
                                      ? const Offset(0, 0.35)
                                      : Offset.zero,
                                  child: AnimatedOpacity(
                                    duration: const Duration(milliseconds: 180),
                                    opacity: _stickToBottom ? 0 : 1,
                                    child: FloatingActionButton.small(
                                      heroTag: 'scroll-to-latest',
                                      onPressed: () {
                                        _updateStickToBottom(true);
                                        _scrollToBottom();
                                      },
                                      backgroundColor: const Color(0xFF26282E),
                                      foregroundColor: const Color(0xFF55D6BE),
                                      child: const Icon(Icons.south_rounded),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
                ),
                if (_runsMonitor != null) _buildSessionRequests(),
                OutboxPanel(
                  entries: _chatController.pendingOutbox,
                  storageError: _chatController.outboxStorageError,
                  sessionTitle: (id) {
                    for (final session in _chatController.sessions) {
                      if (session.id == id) return session.title;
                    }
                    return 'Chat';
                  },
                  onRetry: _chatController.retryOutbox,
                  onDiscard: _chatController.discardOutbox,
                ),
                _Composer(
                  sessionId: _chatController.selectedSessionId,
                  controller: _textController,
                  draft: _currentComposerDraft(),
                  onDraftChanged: _draftUpdaterForCurrentSession(),
                  onBackgroundDraftChanged: _draftUpdaterForCurrentSession(onlyIfUnchanged: true),
                  onSend: _handleSend,
                  activeJobCount: _chatController.selectedSessionId == null ? 0 : _chatController.activeJobCountForSession(_chatController.selectedSessionId!),
                  queuedJobCount: _chatController.selectedSessionId == null ? 0 : _chatController.queuedJobCountForSession(_chatController.selectedSessionId!),
                  onSendAudio: _audioSenderForCurrentSession(),
                  onSendAttachments: _attachmentSenderForCurrentSession(),
                  onBeginRecording: _handleBeginRecording,
                  onSlashCommand: _handleSlashCommand,
                  slashCommandContext: SlashCommandContext(
                    skills: (_activeCodexTooling?.skills ?? const <CodexSkill>[])
                        .map((skill) => SlashSkill(
                              id: skill.skillId,
                              name: skill.name,
                              description: skill.description,
                              selected: _currentComposerDraft()
                                  .codexRunOptions
                                  .skillIds
                                  .contains(skill.skillId),
                            ))
                        .toList(growable: false),
                    isProjectFactoryIntake: isProjectFactoryIntakeConfiguration(
                      _chatController.currentSession?.agentConfiguration,
                    ),
                    hasActiveBackend: _activeServer != null,
                    workbenchAvailable: _activeServer != null,
                    appsAvailable: _activeServer != null,
                    hasProjectWorkspace: _chatController
                            .currentSession?.workspacePath
                            .trim()
                            .isNotEmpty ??
                        false,
                    isProdEnvironment:
                        _activeServerHealth?.environmentIdentity?.environment ==
                            'prod',
                    bridgeEnvironment:
                        _activeServerHealth?.environmentIdentity?.environment,
                    devHandoffAvailable: _activeServerHealth
                            ?.environmentIdentity?.canEnqueueDevHandoff ??
                        false,
                  ),
                  isProjectFactoryIntake: isProjectFactoryIntakeConfiguration(
                    _chatController.currentSession?.agentConfiguration,
                  ),
                  audioRecorderFactory: widget.audioRecorderFactoryOverride ??
                      AudioNoteRecorder.new,
                  isBusy: _chatController.isLoading &&
                      _chatController.currentSession == null,
                  voiceEnabled: _resolvedAudioInputEnabled(),
                  imageAttachmentsEnabled:
                      _activeServerCapabilities?.supportsImageInput ?? true,
                  fileAttachmentsEnabled: _resolvedFileAttachmentsEnabled(),
                  voiceStatusText: _resolveVoiceStatusText(),
                ),
              ],
            ),
          );
        if (_showDashboard && _runsMonitor != null) {
          return _buildDashboardScaffold(isCompactAppBar);
        }
        return CallbackShortcuts(
          bindings: const <ShortcutActivator, VoidCallback>{},
          child: Focus(
            autofocus: true,
            child: Builder(
              builder: (context) {
                _scaffoldShortcutContext = context;
                return Scaffold(
          appBar: AppBar(
            toolbarHeight: appBarHeight,
            titleSpacing: isCompactAppBar ? 4 : null,
            leading: Builder(
              builder: (context) {
                return IconButton(
                  onPressed: () {
                    if (usePersistentSidebar) {
                      _toggleSidebarCollapsed();
                      return;
                    }
                    Scaffold.of(context).openDrawer();
                  },
                  tooltip: usePersistentSidebar
                      ? (_sidebarCollapsed ? 'Mostrar proyectos' : 'Ocultar proyectos')
                      : 'Proyectos',
                  icon: Stack(
                    clipBehavior: Clip.none,
                    children: <Widget>[
                      Icon(
                        Icons.menu,
                        color: totalActivePinnedProjectsCount > 0
                            ? const Color(0xFFFFC857)
                            : null,
                      ),
                      if (totalActivePinnedProjectsCount > 0)
                        Positioned(
                          left: -10,
                          top: -6,
                          child: _MenuStatusBadge(
                            label: totalActivePinnedJobsCount.toString(),
                            backgroundColor: const Color(0xFFFFC857),
                            foregroundColor: const Color(0xFF2A1600),
                          ),
                        ),
                      if (totalUnreadChatsCount > 0)
                        Positioned(
                          right: -8,
                          top: -6,
                          child: _MenuStatusBadge(
                            label: totalUnreadChatsCount.toString(),
                            backgroundColor: const Color(0xFF55D6BE),
                            foregroundColor: const Color(0xFF0E0F11),
                          ),
                        ),
                    ],
                  ),
                );
              },
            ),
            title: _buildAppBarTitle(isCompactAppBar: isCompactAppBar),
            actions: <Widget>[
              if (_runsMonitor != null)
                _buildDashboardButton(compact: isCompactAppBar),
              ..._buildAppBarActions(isCompactAppBar: isCompactAppBar),
            ],
          ),
          drawer: usePersistentSidebar
              ? null
              : Drawer(
                  width: drawerWidth,
                  backgroundColor: const Color(0xFF191B1F),
                  child: sidebarContent,
                ),
          body: usePersistentSidebar
              ? Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    AnimatedSize(
                      duration: _resizingSidebar
                          ? Duration.zero
                          : const Duration(milliseconds: 180),
                      child: _sidebarCollapsed
                          ? const SizedBox.shrink()
                          : SizedBox(
                              width: _sidebarWidth != null && _resizingSidebar
                                  ? _sidebarWidth!.clamp(160.0, _maxSidebarWidth)
                                  : _effectiveSidebarWidth(screenWidth),
                              child: Material(
                                color: AppPalette.sidebar,
                                child: sidebarContent,
                              ),
                            ),
                    ),
                    if (!_sidebarCollapsed)
                      _SidebarResizeHandle(
                        active: _resizingSidebar,
                        onDragStart: () => _startSidebarResize(screenWidth),
                        onDrag: (offset) => _resizeSidebar(offset, screenWidth),
                        onDragEnd: _finishSidebarResize,
                        onReset: _resetSidebarWidth,
                      ),
                    Expanded(child: mainBody),
                  ],
                )
              : mainBody,
        );
              },
            ),
          ),
        );
      },
    );
  }

  /// Clears the composer immediately (so the next message can be typed while
  /// this one is delivered) and restores the text if nothing was sent.
  Future<bool> _handleSend() async {
    final submittedText = _textController.text;
    final sessionIdBeforeSend = _chatController.selectedSessionId;
    if (submittedText.trim().isEmpty) return _sendComposerText(submittedText);
    _textController.clear();
    final didSend = await _sendComposerText(submittedText);
    final sameChat = sessionIdBeforeSend == null ||
        _chatController.selectedSessionId == sessionIdBeforeSend;
    if (!didSend && mounted && sameChat && _textController.text.trim().isEmpty) {
      _textController.text = submittedText;
      _textController.selection =
          TextSelection.collapsed(offset: submittedText.length);
    }
    return didSend;
  }

  Future<bool> _sendComposerText(String submittedText) async {
    final originController = _chatController;
    final sessionIdBeforeSend = originController.selectedSessionId;
    final workspacePathBeforeSend = originController.currentSession?.workspacePath;
    final codexRunOptions = _currentComposerDraft().codexRunOptions;
    final backlogPrefix = RegExp(r'^(?:/backlog\s+|agreg[aá]\s+al\s+backlog\s*:?\s*)',caseSensitive:false).firstMatch(submittedText.trim());
    if(backlogPrefix != null) {
      final instruction=submittedText.trim().substring(backlogPrefix.end).trim();
      if(workspacePathBeforeSend==null || instruction.isEmpty) return false;
      final client=WorkClient(_activeServer?.baseUrl ?? widget.initialApiBaseUrl);
      try {
        await client.enqueue(workspacePathBeforeSend,instruction);
        if(mounted) {
          if(_textController.text.trim()==submittedText.trim())_textController.clear();
          ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content:Text('Agregado al backlog; se ejecutará al completar el trabajo anterior.')));
        }
        return true;
      } catch(e) {
        if(mounted)ScaffoldMessenger.of(context).showSnackBar(SnackBar(content:Text('No se confirmó el ingreso al backlog: $e')));
        return false;
      } finally { client.close(); }
    }
    if (await _maybeHandleOpenMcpAppCommand(submittedText)) {
      return true;
    }
    if (originController != _chatController ||
        sessionIdBeforeSend != originController.selectedSessionId) {
      return false;
    }
    if (!await _maybeActivateProjectFactoryBuildMode(submittedText)) {
      return false;
    }
    _updateStickToBottom(true);
    // Like Claude Code: while the agent works, Enter talks to that same turn.
    // It never cancels the run; if the agent cannot take it now it becomes
    // the next turn.
    final runningJobId = sessionIdBeforeSend == null
        ? null
        : originController.runningJobIdForSession(sessionIdBeforeSend);
    if (runningJobId != null && !_isNativeAgentCommand(submittedText)) {
      if (!mounted) return false;
      final messenger = ScaffoldMessenger.maybeOf(context);
      if (await originController.steerJob(
        runningJobId,
        submittedText.trim(),
        sessionId: sessionIdBeforeSend,
      )) {
        if (mounted && _chatController.selectedSessionId == sessionIdBeforeSend) {
          _updateStickToBottom(true);
          _scrollToBottom();
        }
        return true;
      }
      messenger?.showSnackBar(const SnackBar(
        content: Text(
          'El agente no podía recibirlo en este momento: quedó como siguiente turno.',
        ),
        duration: Duration(seconds: 4),
      ));
    }
    final didSend = await originController.enqueueMessage(
      submittedText,
      sessionIdOverride: sessionIdBeforeSend,
      workspacePathOverride: workspacePathBeforeSend,
      codexRunOptions: codexRunOptions.isEmpty ? null : codexRunOptions,
    );
    final sameChat = sessionIdBeforeSend == null ||
        _chatController.selectedSessionId == sessionIdBeforeSend;
    if (didSend && sameChat) {
      _updateStickToBottom(true);
      _scrollToBottom();
    }
    return didSend;
  }

  void _toggleSidebarCollapsed() {
    setState(() => _sidebarCollapsed = !_sidebarCollapsed);
    unawaited(_serverProfileStore.saveSidebarCollapsed(_sidebarCollapsed));
  }

  static bool _isNativeAgentCommand(String text) =>
      text.trim().toLowerCase() == '/compact';

  /// Esc stops the newest running job of the open chat, like in the CLI.
  bool _cancelRunningJobWithEscape() {
    final session = _chatController.currentSession;
    if (session == null) return false;
    if (_textController.text.trimLeft().startsWith('/')) return false;
    for (final message in session.messages.reversed) {
      final jobId = message.jobId;
      if (jobId == null || message.isUser) continue;
      if (message.isPendingLike) {
        unawaited(_handleCancelJob(jobId));
        ScaffoldMessenger.maybeOf(context)?.showSnackBar(const SnackBar(
          content: Text('Deteniendo la ejecución…'),
          duration: Duration(seconds: 2),
        ));
        return true;
      }
    }
    return false;
  }

  bool _handleGlobalShortcut(KeyEvent event) {
    if (event is! KeyDownEvent || !mounted) return false;
    if (ModalRoute.of(context)?.isCurrent == false) return false;
    if (_runsMonitor != null &&
        event.logicalKey == LogicalKeyboardKey.keyH &&
        HardwareKeyboard.instance.isControlPressed &&
        HardwareKeyboard.instance.isShiftPressed) {
      setState(() => _showDashboard = !_showDashboard);
      return true;
    }
    if (_showDashboard) return false;
    if (event.logicalKey == LogicalKeyboardKey.escape &&
        !HardwareKeyboard.instance.isControlPressed &&
        !HardwareKeyboard.instance.isMetaPressed &&
        _chatController.selectedSessionId != null &&
        _chatController.activeJobCountForSession(
              _chatController.selectedSessionId!,
            ) >
            0) {
      return _cancelRunningJobWithEscape();
    }
    final bindings = _globalShortcutBindings(
      usePersistentSidebar: _persistentSidebarActive,
    );
    for (final entry in bindings.entries) {
      if (entry.key.accepts(event, HardwareKeyboard.instance)) {
        entry.value();
        return true;
      }
    }
    return false;
  }

  Map<ShortcutActivator, VoidCallback> _globalShortcutBindings({
    required bool usePersistentSidebar,
  }) {
    void toggleSidebar() {
      if (usePersistentSidebar) {
        _toggleSidebarCollapsed();
        return;
      }
      final scaffold = _scaffoldShortcutContext == null
          ? null
          : Scaffold.maybeOf(_scaffoldShortcutContext!);
      if (scaffold == null) return;
      if (scaffold.isDrawerOpen) {
        scaffold.closeDrawer();
      } else {
        scaffold.openDrawer();
      }
    }

    void focusSearch() {
      if (usePersistentSidebar) {
        if (_sidebarCollapsed) _toggleSidebarCollapsed();
        WidgetsBinding.instance.addPostFrameCallback(
          (_) => _sessionSearchFocusNode.requestFocus(),
        );
        return;
      }
      final scaffold = _scaffoldShortcutContext == null
          ? null
          : Scaffold.maybeOf(_scaffoldShortcutContext!);
      scaffold?.openDrawer();
      Future<void>.delayed(
        const Duration(milliseconds: 250),
        () => _sessionSearchFocusNode.requestFocus(),
      );
    }

    return <ShortcutActivator, VoidCallback>{
      const SingleActivator(LogicalKeyboardKey.keyK, control: true): focusSearch,
      const SingleActivator(LogicalKeyboardKey.keyK, meta: true): focusSearch,
      const SingleActivator(LogicalKeyboardKey.keyB, control: true): toggleSidebar,
      const SingleActivator(LogicalKeyboardKey.keyB, meta: true): toggleSidebar,
      const SingleActivator(LogicalKeyboardKey.keyO, control: true, shift: true):
          () => unawaited(_openWorkspacePicker()),
      const SingleActivator(LogicalKeyboardKey.keyO, meta: true, shift: true):
          () => unawaited(_openWorkspacePicker()),
      const SingleActivator(LogicalKeyboardKey.slash, control: true):
          () => unawaited(_showSlashHelpSheet()),
      const SingleActivator(LogicalKeyboardKey.slash, meta: true):
          () => unawaited(_showSlashHelpSheet()),
    };
  }

  Future<void> _showUsageSheet() async {
    await _refreshCodexTooling();
    if (!mounted) return;
    final status = _activeCodexTooling?.status;
    final rows = <(String, String)>[
      if (status?.usageLabel?.trim().isNotEmpty ?? false)
        ('Uso', status!.usageLabel!.trim()),
      if (status?.usageSummary?.trim().isNotEmpty ?? false)
        ('Detalle', status!.usageSummary!.trim()),
      if (status != null) ('Cuenta', status.statusSummary),
      if (status?.version?.trim().isNotEmpty ?? false)
        ('CLI', status!.version!.trim()),
    ];
    await showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text('Uso', style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 12),
              if (rows.isEmpty || !(status?.usageAvailable ?? false))
                Text(status?.error ??
                    'Este servidor no informa el uso todavía.'),
              for (final row in rows)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 6),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      SizedBox(
                        width: 90,
                        child: Text(row.$1,
                            style: const TextStyle(color: Color(0xFF8696A0))),
                      ),
                      Expanded(child: SelectableText(row.$2)),
                    ],
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }

  bool get _currentChatIsClaude {
    final session = _chatController.currentSession;
    if (session == null) return false;
    final native = session.providerSessionId ?? '';
    if (native.startsWith('claude:')) return true;
    if (native.isNotEmpty) return false;
    final model = session.agentConfiguration.agents
        .where((agent) => agent.agentId == AgentId.generator)
        .map((agent) => agent.model ?? '')
        .firstOrNull;
    return model?.startsWith('claude') ?? false;
  }

  Future<void> _showStatusCommand() async {
    final session = _chatController.currentSession;
    final sessionRuns = (_runsMonitor?.overview.runs ?? const <RunCard>[])
        .where((item) => item.sessionId == session?.id)
        .toList()
      ..sort((a, b) {
        if (a.isActive != b.isActive) return a.isActive ? -1 : 1;
        return (b.completedAt ?? b.updatedAt ?? DateTime(0))
            .compareTo(a.completedAt ?? a.updatedAt ?? DateTime(0));
      });
    final run = sessionRuns.firstOrNull;
    final model = session?.agentConfiguration.agents
        .where((agent) => agent.agentId == AgentId.generator)
        .map((agent) => agent.model)
        .firstOrNull;
    String lastUsage = '';
    for (final message in (session?.messages ?? const <ChatMessage>[]).reversed) {
      final usage = message.activities.where((a) => a.kind == 'usage').firstOrNull;
      if (usage != null) {
        lastUsage = usage.title;
        break;
      }
    }
    final rows = <(String, String)>[
      if (session != null) ('Chat', session.title),
      if (session != null) ('Agente', _currentChatIsClaude ? 'Claude' : 'Codex'),
      if (model != null && model.isNotEmpty) ('Modelo', model.replaceFirst('claude:', '')),
      if (session != null && session.workspacePath.isNotEmpty)
        ('Proyecto', session.workspacePath),
      if (run != null)
        ('Corrida', switch (run.state) {
          RunState.needsYou => 'Esperando tu respuesta',
          RunState.working => 'Trabajando: ${run.headline}',
          RunState.queued => 'En cola',
          RunState.failed => 'Última: falló',
          RunState.stopped => 'Última: detenida',
          RunState.done => 'Última: terminó ${timeAgo(run.completedAt, DateTime.now())}',
        }),
      if (lastUsage.isNotEmpty) ('Última respuesta', lastUsage),
      if (session?.providerSessionId?.isNotEmpty ?? false)
        ('Sesión nativa', session!.providerSessionId!),
      if (_activeServer != null)
        ('Servidor', '${_activeServer!.name} · ${_activeServer!.baseUrl}'),
    ];
    if (!mounted) return;
    await showStatusSheet(
      context,
      rows: rows.isEmpty ? <(String, String)>[('Chat', 'Ningún chat abierto')] : rows,
      onUsage: () => unawaited(_showUsageSheet()),
      onPermissions: session == null ? null : () => unawaited(_showPermissionsCommand()),
    );
  }

  Future<void> _showPermissionsCommand() async {
    final sessionId = _chatController.selectedSessionId;
    if (sessionId == null) {
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(
          const SnackBar(content: Text('Abrí un chat para ver sus permisos.')));
      return;
    }
    await showPermissionsSheet(context,
        client: _chatController.apiClient, sessionId: sessionId);
  }

  Future<void> _showSubagentCommand() async {
    final sessionId = _chatController.selectedSessionId;
    if (sessionId == null) {
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(const SnackBar(
          content: Text('Abrí un chat para lanzar un subagente.')));
      return;
    }
    final message = await showSubagentSheet(context,
        client: _chatController.apiClient,
        sessionId: sessionId,
        isClaude: _currentChatIsClaude);
    if (message == null || !mounted) return;
    _textController.text = message;
    await _handleSend();
  }

  Future<void> _showSlashHelpSheet() async {
    final commands = buildSlashCommands(SlashCommandContext(
      hasActiveBackend: _activeServer != null,
      hasProjectWorkspace:
          _chatController.currentSession?.workspacePath.trim().isNotEmpty ??
              false,
    )).where((command) => command.scope != 'skill').toList();
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(
              maxHeight: MediaQuery.sizeOf(context).height * 0.8),
          child: ListView(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 20),
            children: <Widget>[
              Text('Comandos y atajos',
                  style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 8),
              const Text(
                'Escribí / en el mensaje. ↑ ↓ para elegir, Enter para usar, '
                'Tab para completar, Esc para cerrar. Las skills también '
                'aparecen al escribir /.\n\n'
                'Atajos: Ctrl+K buscar chats · Ctrl+B mostrar/ocultar proyectos · '
                'Ctrl+Shift+O nuevo chat · Ctrl+/ esta ayuda · '
                'Esc detiene la ejecución en curso.',
                style: TextStyle(color: Color(0xFF8696A0)),
              ),
              const SizedBox(height: 12),
              for (final command in commands)
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  enabled: command.isEnabled,
                  title: Text('${command.slash}  ·  ${command.title}'),
                  subtitle: Text(command.isEnabled
                      ? command.description
                      : (command.disabledReason ?? command.description)),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Future<bool> _handleSlashCommand(String commandId, String payload) async {
    if (commandId.startsWith('skill:')) {
      final skillId = commandId.substring('skill:'.length);
      final draft = _currentComposerDraft();
      final options = draft.codexRunOptions;
      final active = options.skillIds.contains(skillId);
      final next = active
          ? options.skillIds.where((id) => id != skillId).toList()
          : <String>[...options.skillIds, skillId];
      _updateCurrentComposerDraft(
        _ComposerDraft(
          text: _textController.text,
          attachments: draft.attachments,
          codexRunOptions: options.copyWith(skillIds: next),
        ),
      );
      final name = _activeCodexTooling?.skills
              .where((skill) => skill.skillId == skillId)
              .map((skill) => skill.name)
              .firstOrNull ??
          skillId;
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
        content: Text(active
            ? 'Skill $name desactivada'
            : 'Skill $name activa para el próximo mensaje'),
        duration: const Duration(seconds: 2),
      ));
      return true;
    }
    switch (commandId) {
      case 'model':
        await _openAgentStudio();
        return true;
      case 'new':
        await _openWorkspacePicker();
        return true;
      case 'usage':
        await _showUsageSheet();
        return true;
      case 'status':
        await _showStatusCommand();
        return true;
      case 'permissions':
        await _showPermissionsCommand();
        return true;
      case 'agents':
        await _showSubagentCommand();
        return true;
      case 'compact':
        if (_chatController.selectedSessionId == null) return false;
        _textController.text = '/compact';
        await _handleSend();
        return true;
      case 'help':
        await _showSlashHelpSheet();
        return true;
      case 'new-project':
        await _openNewProjectFactory();
        return true;
      case 'dev-handoff':
        await _openDevHandoffDialog();
        return true;
      case 'ux':
        return _startUxLane(full: false);
      case 'ux-full':
        return _startUxLane(full: true);
      case 'review':
      case 'diff':
        _textController.text = payload;
        _textController.selection = TextSelection.collapsed(
          offset: _textController.text.length,
        );
        return _handleSend();
      case 'feedback':
        _textController.text = payload;
        _textController.selection = TextSelection.collapsed(
          offset: _textController.text.length,
        );
        return true;
      case 'apps':
        await _openInstallableAppsSheet();
        return true;
      case 'workbench':
        await _openCodexToolsSheet();
        return true;
      default:
        return false;
    }
  }

  Future<bool> _startUxLane({required bool full}) async {
    final session = _chatController.currentSession;
    if (session == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Choose a project chat before starting UX.'),
        ),
      );
      return false;
    }
    if (session.workspacePath.trim().isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            full
                ? 'Choose a project chat with a workspace before starting UX Full.'
                : 'Choose a project chat with a workspace before starting UX.',
          ),
        ),
      );
      return false;
    }
    final updatedConfiguration = full
        ? buildUxFullConfiguration(session.agentConfiguration)
        : buildUxGeneratorConfiguration(session.agentConfiguration);
    final updated = await _chatController.updateAgentConfiguration(
      updatedConfiguration,
    );
    if (!updated) {
      if (!mounted) {
        return false;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Could not start UX agents for this chat.'),
        ),
      );
      return false;
    }
    _textController.text =
        full ? _uxFullKickoffPrompt : _uxGeneratorKickoffPrompt;
    _textController.selection = TextSelection.collapsed(
      offset: _textController.text.length,
    );
    return _handleSend();
  }

  Future<void> _openDevHandoffDialog() async {
    final identity = _activeServerHealth?.environmentIdentity;
    if (identity == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Bridge environment identity is unavailable from this backend.',
          ),
        ),
      );
      return;
    }
    if (identity.environment != 'prod') {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('DEV handoff is only available from PROD.'),
        ),
      );
      return;
    }
    if (!identity.canEnqueueDevHandoff) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('PROD to DEV handoff is disabled by this backend.'),
        ),
      );
      return;
    }
    final sessionId = _chatController.selectedSessionId;
    final baseUrl = (_activeServer?.baseUrl ?? widget.initialApiBaseUrl)
        .trim()
        .replaceAll(RegExp(r'/$'), '');
    final client =
        widget.devHandoffClientOverride ?? ApiClient(baseUrl: baseUrl);
    late final DevPipelineHandoffRequest initialDraft;
    try {
      final generatingDraft =
          await client.draftDevHandoff(sessionId: sessionId);
      initialDraft = await _waitForDevHandoffDraft(
        client,
        generatingDraft,
      );
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('DEV handoff draft failed. $error')),
      );
      return;
    }
    if (!mounted) {
      return;
    }
    final draft = await showDialog<_DevHandoffDraft>(
      context: context,
      builder: (context) => _DevHandoffDialog(initialDraft: initialDraft),
    );
    if (draft == null || !mounted) {
      return;
    }
    final request = DevPipelineHandoffRequest(
      title: draft.title,
      problem: draft.problem,
      context: draft.context,
      acceptanceCriteria: draft.acceptanceCriteria,
      proposedSpec: draft.proposedSpec,
      proposedPlan: draft.proposedPlan,
      proposedTasks: draft.proposedTasks,
      regressionTests: draft.regressionTests,
      risks: draft.risks,
      evidence: draft.evidence.trim().isEmpty
          ? const <Map<String, dynamic>>[]
          : <Map<String, dynamic>>[
              <String, dynamic>{
                'kind': 'note',
                'text': draft.evidence.trim(),
              },
            ],
      selectedContext: <String, dynamic>{
        if (sessionId != null) 'session_id': sessionId,
        'source': 'mobile_chat',
        'context': draft.context,
      },
      createdFromSessionId: sessionId,
      createdByAction: 'mobile_dev_handoff',
      draftToken: draft.draftToken,
    );
    final idempotencyKey = _devHandoffIdempotencyKey(draft, sessionId);
    try {
      final handoff = await client.enqueueDevHandoff(
        request,
        idempotencyKey: idempotencyKey,
      );
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('DEV handoff queued: ${handoff.id}')),
      );
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('DEV handoff failed. $error')),
      );
    }
  }

  Future<DevPipelineHandoffRequest> _waitForDevHandoffDraft(
    ApiClient client,
    DevPipelineHandoffRequest initialDraft,
  ) async {
    if (initialDraft.isDraftReady) {
      return initialDraft;
    }
    if (initialDraft.isDraftFailed) {
      throw Exception(initialDraft.draftError ?? 'DEV handoff draft failed.');
    }
    final draftId = initialDraft.draftId;
    if (draftId == null || draftId.trim().isEmpty) {
      throw Exception('DEV handoff draft did not include a draft id.');
    }

    var dialogOpen = false;
    if (mounted) {
      dialogOpen = true;
      unawaited(
        showDialog<void>(
          context: context,
          barrierDismissible: false,
          builder: (context) => const _DevHandoffGeneratingDialog(),
        ).whenComplete(() {
          dialogOpen = false;
        }),
      );
    }

    DevPipelineHandoffRequest draft = initialDraft;
    try {
      for (var attempt = 0; attempt < 90; attempt += 1) {
        await Future<void>.delayed(const Duration(seconds: 2));
        draft = await client.getDevHandoffDraft(draftId);
        if (draft.isDraftReady) {
          return draft;
        }
        if (draft.isDraftFailed) {
          throw Exception(draft.draftError ?? 'DEV handoff draft failed.');
        }
      }
      throw Exception('DEV handoff draft timed out.');
    } finally {
      if (dialogOpen && mounted) {
        Navigator.of(context, rootNavigator: true).pop();
      }
    }
  }

  Future<void> _acknowledgeProdUpdate() async {
    final baseUrl = (_activeServer?.baseUrl ?? widget.initialApiBaseUrl)
        .trim()
        .replaceAll(RegExp(r'/$'), '');
    try {
      final client =
          widget.prodUpdateClientOverride ?? ApiClient(baseUrl: baseUrl);
      final status = await client.acknowledgeProdUpdate(
        acknowledgedBy: 'mobile',
      );
      if (!mounted) return;
      setState(() {
        _prodUpdateStatus = status;
      });
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not acknowledge update. $error')),
      );
    }
  }

  Future<void> _forceProdUpdate() async {
    final updateId = _prodUpdateStatus?.preparedUpdateId ?? 'update';
    final confirmation = await showDialog<String>(
      context: context,
      builder: (context) => _ProdUpdateForceDialog(updateId: updateId),
    );
    if (confirmation == null || !mounted) {
      return;
    }
    final baseUrl = (_activeServer?.baseUrl ?? widget.initialApiBaseUrl)
        .trim()
        .replaceAll(RegExp(r'/$'), '');
    try {
      final client =
          widget.prodUpdateClientOverride ?? ApiClient(baseUrl: baseUrl);
      final status = await client.forceProdUpdate(
        requestedBy: 'mobile',
        strongConfirmation: confirmation,
      );
      if (!mounted) return;
      setState(() {
        _prodUpdateStatus = status;
      });
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not request force update. $error')),
      );
    }
  }

  String _devHandoffIdempotencyKey(
    _DevHandoffDraft draft,
    String? sessionId,
  ) {
    final raw = jsonEncode(<String, String?>{
      'session_id': sessionId,
      'title': draft.title,
      'problem': draft.problem,
      'context': draft.context,
      'acceptance_criteria': draft.acceptanceCriteria,
      'proposed_spec': draft.proposedSpec,
      'proposed_plan': draft.proposedPlan,
      'proposed_tasks': draft.proposedTasks.join('\n'),
      'regression_tests': draft.regressionTests.join('\n'),
      'risks': draft.risks.join('\n'),
      'evidence': draft.evidence,
      'draft_token': draft.draftToken,
    });
    final encoded = base64Url.encode(utf8.encode(raw)).replaceAll('=', '');
    return 'mobile-${encoded.substring(0, math.min(encoded.length, 120))}';
  }

  Widget _buildProjectFactoryIntakeCard(SessionDetail currentSession) {
    final draftId = _projectFactoryDraftIdBySession[currentSession.id];
    final intake = _projectFactoryGuidedIntakeBySession[currentSession.id];
    final initJob = _projectFactoryInitBySession[currentSession.id];
    final isInitLoading =
        _loadingProjectFactoryInitSessions.contains(currentSession.id);
    final isLoading =
        _loadingProjectFactoryIntakeSessions.contains(currentSession.id);
    final showLegacyGuidedIntake = initJob == null && !isInitLoading;
    if (intake != null && draftId != null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          if (initJob != null || isInitLoading)
            ProjectFactoryInitCard(
              initJob: initJob,
              isLoading: isInitLoading,
              errorText: _projectFactoryInitErrorText,
            ),
          if (showLegacyGuidedIntake) ...<Widget>[
            if (initJob != null || isInitLoading) const SizedBox(height: 10),
            ProjectFactoryGuidedIntakeCard(
              intake: intake,
              onAnswer: (questionId, value) =>
                  _answerProjectFactoryGuidedIntake(
                currentSession.id,
                questionId,
                value,
              ),
              onPreview: () => _previewProjectFactoryGuidedIntake(
                currentSession.id,
              ),
              onConfirm: intake.readyForConfirmation && !intake.buildAllowed
                  ? _handleProjectFactoryApprovalButton
                  : null,
            ),
          ],
          if (isLoading) ...<Widget>[
            const SizedBox(height: 8),
            const LinearProgressIndicator(minHeight: 2),
          ],
          if (_projectFactoryGuidedIntakeErrorText != null) ...<Widget>[
            const SizedBox(height: 8),
            Text(
              _projectFactoryGuidedIntakeErrorText!,
              style: const TextStyle(color: Color(0xFFFFB4B4)),
            ),
          ],
        ],
      );
    }
    return _GuidedProjectIntakeCard(
      readyForBuild: projectFactoryHasBuildReadyMarker(
            currentSession.messages,
          ) ||
          _projectFactoryGuidedIntakeAllowsBuild(currentSession.id),
      isLoading: isLoading,
      errorText: _projectFactoryGuidedIntakeErrorText,
      onShowContract: () {
        _textController.text =
            'Show the current New Project contract preview with decisions, assumptions, assets, release plan, Workbench/SDD, web preview, Android plan, blockers, risks, and validation.';
        _textController.selection = TextSelection.collapsed(
          offset: _textController.text.length,
        );
      },
    );
  }

  Future<bool> Function(List<_PendingAttachmentDraft>, {String? prompt}) _attachmentSenderForCurrentSession() {
    final controller = _chatController;
    final sessionId = controller.selectedSessionId;
    final workspace = controller.currentSession?.workspacePath;
    final options = _currentComposerDraft().codexRunOptions;
    return (attachments, {prompt}) => _handleSendAttachments(attachments, prompt: prompt,
        originController: controller, originSessionId: sessionId,
        originWorkspace: workspace, originOptions: options);
  }

  Future<bool> _handleSendAttachments(
    List<_PendingAttachmentDraft> attachments, {
    String? prompt,
    ChatController? originController, String? originSessionId,
    String? originWorkspace, CodexRunOptions? originOptions,
  }) async {
    if (RegExp(r'^(?:/backlog\s+|agreg[aá]\s+al\s+backlog\s*:?\s*)', caseSensitive: false).hasMatch((prompt ?? '').trim())) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Para guardar capturas o audio en backlog, usá Feedback. El adjunto sigue en el borrador.')));
      return false;
    }
    final controller = originController ?? _chatController;
    final sessionIdBeforeSend = originSessionId ?? controller.selectedSessionId;
    final workspacePathBeforeSend = originWorkspace ?? controller.currentSession?.workspacePath;
    final codexRunOptions = originOptions ?? _currentComposerDraft().codexRunOptions;
    if (controller == _chatController && sessionIdBeforeSend == controller.selectedSessionId &&
        !await _maybeActivateProjectFactoryBuildMode(prompt)) {
      return false;
    }
    if (attachments.length == 1 && attachments.first.isAudio) {
      return controller.enqueueAudio(attachments.first.file,
        message: prompt, sessionIdOverride: sessionIdBeforeSend,
        workspacePathOverride: workspacePathBeforeSend,
        codexRunOptions: codexRunOptions.isEmpty ? null : codexRunOptions);
    }
    final enrichedPrompt = await _promptWithPromotedProjectAssets(
      attachments,
      prompt,
    );
    if (enrichedPrompt == null) {
      return false;
    }
    final didSend = await controller.sendAttachmentsMessage(
      attachments.map((attachment) => attachment.file).toList(),
      message: enrichedPrompt,
      sessionIdOverride: sessionIdBeforeSend,
      workspacePathOverride: workspacePathBeforeSend,
      codexRunOptions: codexRunOptions.isEmpty ? null : codexRunOptions,
    );
    if (didSend &&
        (sessionIdBeforeSend == null ||
            _chatController.selectedSessionId == sessionIdBeforeSend)) {
      _updateStickToBottom(true);
      _scrollToBottom();
    }
    return didSend;
  }

  Future<String?> _promptWithPromotedProjectAssets(
    List<_PendingAttachmentDraft> attachments,
    String? prompt,
  ) async {
    if (!isProjectFactoryIntakeConfiguration(
      _chatController.currentSession?.agentConfiguration,
    )) {
      return prompt;
    }
    final promoted = attachments
        .where((attachment) => attachment.projectAssetRole != null)
        .toList(growable: false);
    if (promoted.isEmpty) {
      return prompt;
    }
    final baseUrl = (_activeServer?.baseUrl ?? widget.initialApiBaseUrl)
        .trim()
        .replaceAll(RegExp(r'/$'), '');
    final client = ApiClient(baseUrl: baseUrl);
    final lines = <String>[];
    try {
      for (final attachment in promoted) {
        final role = attachment.projectAssetRole!;
        final asset = await client.uploadAssetDepotAsset(
          attachment.file,
          source: 'chat_upload',
        );
        lines.add(
          '- asset_id: ${asset.assetId}; role: ${role.apiValue}; '
          'filename: ${asset.originalFilename}; sha256: ${asset.sha256}',
        );
      }
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not promote attachment asset. $error')),
        );
      }
      return null;
    }
    final trimmedPrompt = prompt?.trim() ?? '';
    final assetBlock = '''
Asset Depot uploads for this New Project:
${lines.join('\n')}

When you create the Project Factory draft, link each asset with POST /project-factory/drafts/{draft_id}/assets using the listed role. Preserve exact bytes for exact_asset, logo, and app_icon.
''';
    if (trimmedPrompt.isEmpty) {
      return assetBlock.trim();
    }
    return '$trimmedPrompt\n\n${assetBlock.trim()}';
  }

  Future<bool> Function(XFile, {String? message}) _audioSenderForCurrentSession() {
    final controller = _chatController;
    final sessionId = controller.selectedSessionId;
    final workspace = controller.currentSession?.workspacePath;
    final options = _currentComposerDraft().codexRunOptions;
    return (file, {message}) => _handleSendAudio(file, message: message,
      originController: controller, originSessionId: sessionId,
      originWorkspace: workspace, originOptions: options);
  }

  Future<bool> _handleSendAudio(XFile audioFile, {String? message,
    ChatController? originController, String? originSessionId,
    String? originWorkspace, CodexRunOptions? originOptions,
  }) async {
    final controller = originController ?? _chatController;
    if (controller == _chatController &&
        originSessionId == controller.selectedSessionId &&
        !await _maybeActivateProjectFactoryBuildMode(message)) {
      return false;
    }
    final sessionIdBeforeSend = originSessionId ?? controller.selectedSessionId;
    final workspacePathBeforeSend =
        originWorkspace ?? controller.currentSession?.workspacePath;
    final codexRunOptions = originOptions ?? _currentComposerDraft().codexRunOptions;
    final didSend = await controller.enqueueAudio(
      audioFile,
      message: message,
      sessionIdOverride: sessionIdBeforeSend,
      workspacePathOverride: workspacePathBeforeSend,
      codexRunOptions: codexRunOptions.isEmpty ? null : codexRunOptions,
    );
    if (didSend &&
        (sessionIdBeforeSend == null ||
            _chatController.selectedSessionId == sessionIdBeforeSend)) {
      _updateStickToBottom(true);
      _scrollToBottom();
    }
    return didSend;
  }

  Future<void> _handleCancelJob(String jobId) async {
    final didCancel = await _chatController.cancelJob(jobId);
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          didCancel ? 'Ejecución detenida.' : 'No se pudo detener la ejecución.',
        ),
        duration: const Duration(seconds: 2),
      ),
    );
  }

  Future<void> _handleRetryJob(String jobId) async {
    final didRetry = await _chatController.retryJob(jobId);
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(didRetry ? 'Retry queued.' : 'Could not retry the job.'),
        duration: const Duration(seconds: 2),
      ),
    );
  }

  Future<void> _handleRecoverUnknownSubmission(String messageId) async {
    final didRecover = await _chatController.recoverMessage(
      messageId,
      action: MessageRecoveryAction.retry,
    );
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          didRecover
              ? 'Follow-up retry queued.'
              : 'Could not retry the uncertain follow-up.',
        ),
        duration: const Duration(seconds: 2),
      ),
    );
  }

  Future<void> _handleCancelUnknownSubmission(String messageId) async {
    final didCancel = await _chatController.recoverMessage(
      messageId,
      action: MessageRecoveryAction.cancel,
    );
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          didCancel
              ? 'Uncertain follow-up dismissed.'
              : 'Could not dismiss the uncertain follow-up.',
        ),
        duration: const Duration(seconds: 2),
      ),
    );
  }

  void _handleSuggestedReply(String value) {
    _textController
      ..text = value
      ..selection = TextSelection.collapsed(offset: value.length);
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Suggestion inserted into the composer.'),
        duration: Duration(seconds: 1),
      ),
    );
  }

  void _handleProjectCharterChangeRequest(String value) {
    _textController
      ..text = value
      ..selection = TextSelection.collapsed(offset: value.length);
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Project charter request inserted into the composer.'),
        duration: Duration(seconds: 1),
      ),
    );
  }

  Future<void> _handleMessageLinkTap(String target) async {
    final trimmedTarget = target.trim();
    if (isInternalChatLink(trimmedTarget)) {
      final sessionId = internalChatSessionId(trimmedTarget);
      if (sessionId != null) {
        await _chatController.selectSession(
          sessionId,
          preserveCurrentOnError: true,
        );
      }
      if (mounted &&
          (sessionId == null ||
              _chatController.selectedSessionId != sessionId)) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('No se pudo abrir esa conversación en este servidor.'),
        ));
      }
      return;
    }
    if (isServerFileLink(trimmedTarget)) {
      final session = _chatController.currentSession;
      if (session == null) return;
      await Navigator.of(context).push<void>(MaterialPageRoute(
        builder: (_) => SessionFileScreen(
          apiClient: _projectDocumentsClient(),
          sessionId: session.id,
          target: trimmedTarget,
          onExternalLink: _handleMessageLinkTap,
        ),
      ));
      return;
    }
    final uri = _parseMessageTarget(trimmedTarget);

    if (uri == null) {
      await _copyLinkTarget(
        trimmedTarget,
        message: 'Invalid link target. Copied instead.',
      );
      return;
    }

    try {
      final launched = await launchUrl(uri, mode: _launchModeForUri(uri));
      if (launched) {
        return;
      }
    } catch (_) {
      // Fall back to copying the target if the platform cannot open it.
    }

    await _copyLinkTarget(
      trimmedTarget,
      message: 'Could not open link here. Copied target instead.',
    );
  }

  Uri? _parseMessageTarget(String target) {
    if (target.isEmpty) {
      return null;
    }

    final parsed = Uri.tryParse(target);
    if (parsed != null && parsed.hasScheme) {
      return parsed;
    }

    if (target.startsWith('/')) {
      return Uri.file(target);
    }

    if (RegExp(r'^[A-Za-z]:[\\/]').hasMatch(target)) {
      return Uri.file(target);
    }

    return parsed;
  }

  LaunchMode _launchModeForUri(Uri uri) {
    return switch (uri.scheme) {
      'http' || 'https' => LaunchMode.externalApplication,
      _ => LaunchMode.platformDefault,
    };
  }

  Future<void> _copyLinkTarget(String target, {required String message}) async {
    await Clipboard.setData(ClipboardData(text: target));
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message), duration: const Duration(seconds: 2)),
    );
  }

  List<ChatMessage> _visibleMessagesForCurrentSession() {
    final currentSession = _chatController.currentSession;
    if (currentSession == null) {
      return _chatController.messages;
    }
    if (_notificationSessionId == currentSession.id && _notificationMessageId != null &&
        _chatBodyView == _ChatBodyView.conversation) {
      final index = _chatController.messages.indexWhere((m) => m.id == _notificationMessageId);
      if (index >= 0) return _chatController.messages.sublist(index);
    }
    if (_chatBodyView == _ChatBodyView.agentSummaries) {
      return _chatController.messages
          .where((message) => message.agentId == AgentId.summary)
          .toList(growable: false);
    }
    return filterVisibleMessages(
      _chatController.messages,
      displayMode: currentSession.agentConfiguration.displayMode,
    );
  }

  List<_ChatTimelineEntry> _buildTimelineEntries(List<ChatMessage> messages) {
    final entries = <_ChatTimelineEntry>[];
    DateTime? previousMessageDate;

    for (final message in messages) {
      final messageDate = message.createdAt.toLocal();
      if (previousMessageDate == null ||
          !isSameChatCalendarDay(previousMessageDate, messageDate)) {
        entries.add(_ChatTimelineEntry.separator(messageDate));
      }
      entries.add(_ChatTimelineEntry.message(message));
      previousMessageDate = messageDate;
    }

    return entries;
  }

  bool _shouldShowProjectFactoryApprovalCta(
    SessionDetail session,
    ChatMessage message,
    List<ChatMessage> visibleMessages,
  ) {
    if (message.isUser ||
        message.agentId != AgentId.generator ||
        message.status != ChatMessageStatus.completed) {
      return false;
    }
    if (!isProjectFactoryIntakeConfiguration(session.agentConfiguration)) {
      return false;
    }
    if (!_projectFactoryGuidedIntakeAllowsBuild(session.id) &&
        !projectFactoryHasBuildReadyMarker(session.messages)) {
      return false;
    }
    if (_projectFactoryInitBySession.containsKey(session.id) ||
        _loadingProjectFactoryInitSessions.contains(session.id)) {
      return false;
    }
    for (final candidate in visibleMessages.reversed) {
      if (!candidate.isUser &&
          candidate.agentId == AgentId.generator &&
          candidate.status == ChatMessageStatus.completed) {
        return candidate.id == message.id;
      }
    }
    return false;
  }

  int _summaryMessageCountForCurrentSession() {
    final currentSession = _chatController.currentSession;
    if (currentSession == null) {
      return 0;
    }
    return currentSession.messages
        .where((message) => message.agentId == AgentId.summary)
        .length;
  }

  int _turnSummaryCountForCurrentSession() {
    final currentSession = _chatController.currentSession;
    if (currentSession == null) {
      return 0;
    }
    return currentSession.turnSummaries.length;
  }

  _ChatBodyView _preferredSummaryView() {
    final currentSession = _chatController.currentSession;
    if (currentSession == null) {
      return _ChatBodyView.conversation;
    }
    if (currentSession.turnSummariesEnabled ||
        currentSession.turnSummaries.isNotEmpty) {
      return _ChatBodyView.turnSummaries;
    }
    if (_summaryMessageCountForCurrentSession() > 0) {
      return _ChatBodyView.agentSummaries;
    }
    return _ChatBodyView.conversation;
  }

  void _setChatBodyView(_ChatBodyView nextView) {
    if (_chatBodyView == nextView) {
      return;
    }
    setState(() {
      _chatBodyView = nextView;
    });
  }

  bool _isMessageCollapsed(ChatMessage message) {
    final sessionId = _chatController.currentSession?.id;
    if (sessionId == null) {
      return false;
    }
    return _collapsedMessageIdsBySession[sessionId]?.contains(message.id) ??
        false;
  }

  void _toggleMessageCollapsed(ChatMessage message) {
    final sessionId = _chatController.currentSession?.id;
    if (sessionId == null) {
      return;
    }
    setState(() {
      final collapsedIds = _collapsedMessageIdsBySession.putIfAbsent(
        sessionId,
        () => <String>{},
      );
      if (!collapsedIds.remove(message.id)) {
        collapsedIds.add(message.id);
      }
      if (collapsedIds.isEmpty) {
        _collapsedMessageIdsBySession.remove(sessionId);
      }
    });
  }

  Future<void> _handleShowAllMessages() async {
    final currentSession = _chatController.currentSession;
    if (currentSession == null || _isUpdatingFilteredMessagesView) {
      return;
    }

    setState(() {
      _isUpdatingFilteredMessagesView = true;
      _filteredMessagesViewErrorText = null;
    });

    final didUpdate = await _chatController.updateAgentConfiguration(
      currentSession.agentConfiguration.copyWith(
        displayMode: AgentDisplayMode.showAll,
      ),
    );

    if (!mounted) {
      return;
    }

    setState(() {
      _isUpdatingFilteredMessagesView = false;
      _filteredMessagesViewErrorText = didUpdate
          ? null
          : _chatController.errorText ?? 'Could not show all messages.';
    });
  }

  Future<void> _openNewProjectFactory() async {
    final client = _projectFactoryClient();
    final capabilities = _activeServerCapabilities;
    if (capabilities != null && !capabilities.supportsProjectFactory) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'New project needs an updated bridge backend. Restart or update the backend, then try again.',
          ),
        ),
      );
      return;
    }
    ProjectFactoryOptions options;
    try {
      options = await client.getProjectFactoryOptions();
    } on ProjectFactoryUnavailableException catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(error.message)));
      return;
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not load new project options.\n$error')),
      );
      return;
    }
    if (!mounted) {
      return;
    }

    if (options.scaffoldEnabled) {
      final creationMode = await showDialog<String>(
        context: context,
        builder: (context) => _ProjectCreationModeDialog(
          defaultMode: options.defaultCreationMode,
        ),
      );
      if (creationMode == null || !mounted) {
        return;
      }
      if (creationMode == 'scaffold') {
        await _openProjectScaffold(client, options);
        return;
      }
    }

    final projectBasics = await _promptNewProjectBasics();
    if (projectBasics == null || !mounted) {
      return;
    }

    final draft = await _findOrCreateProjectFactoryGuidedDraft(
      client,
      options,
      projectTitle: projectBasics.title,
      initialAdminEmails: projectBasics.adminEmails,
    );
    if (draft == null || !mounted) {
      return;
    }
    await _startNewProjectFactoryChat(
      options,
      draft: draft,
      projectTitle: projectBasics.title,
    );
  }

  Future<void> _openProjectScaffold(
    ApiClient client,
    ProjectFactoryOptions options,
  ) async {
    final request = await showDialog<ProjectScaffoldDraftRequest>(
      context: context,
      builder: (context) => ProjectScaffoldDialog(options: options),
    );
    if (request == null || !mounted) {
      return;
    }
    try {
      var draft = await client.createProjectScaffoldDraft(request);
      if (!mounted) {
        return;
      }
      final approved = await showDialog<bool>(
        context: context,
        builder: (context) => ProjectScaffoldConfirmationDialog(draft: draft),
      );
      if (approved != true || !mounted) {
        return;
      }
      draft = await client.confirmProjectScaffoldDraft(draft);
      var job = await client.startProjectScaffoldJob(draft.draftId);
      if (!job.isTerminal && mounted) {
        job = await showDialog<ProjectScaffoldJob>(
              context: context,
              barrierDismissible: false,
              builder: (_) => ProjectScaffoldProgressDialog(
                initialJob: job,
                pollJob: client.getProjectScaffoldJob,
              ),
            ) ??
            job;
      }
      if (!mounted) {
        return;
      }
      await showDialog<void>(
        context: context,
        builder: (dialogContext) => ProjectScaffoldResultDialog(
          job: job,
          onRetry: job.canRetry
              ? () async {
                  Navigator.of(dialogContext).pop();
                  final retried =
                      await client.retryProjectScaffoldJob(job.scaffoldJobId);
                  if (mounted) {
                    await showDialog<void>(
                      context: context,
                      builder: (_) => ProjectScaffoldResultDialog(job: retried),
                    );
                  }
                }
              : null,
          onStartProduct: job.canStartProduct
              ? () async {
                  Navigator.of(dialogContext).pop();
                  await _startProductFromScaffold(client, request.name, job);
                }
              : null,
        ),
      );
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not create the scaffold.\n$error')),
      );
    }
  }

  Future<void> _startProductFromScaffold(
    ApiClient client,
    String title,
    ProjectScaffoldJob job,
  ) async {
    await _chatController.createNewSession(
      title: title,
      workspacePath: job.workspacePath,
    );
    final session = _chatController.currentSession;
    if (session == null) {
      throw StateError('Could not create a Product session.');
    }
    await client.startProductFromScaffold(
      jobId: job.scaffoldJobId,
      sessionId: session.id,
    );
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Product mode started from the existing scaffold.'),
      ),
    );
  }

  Future<void> _openDomainFactoryMode({
    String? workspacePathOverride,
    bool showSnackbars = true,
  }) async {
    final currentSession = _chatController.currentSession;
    if (currentSession == null) {
      if (showSnackbars) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content:
                Text('Open a project chat before starting Domain Factory.'),
          ),
        );
      }
      return;
    }
    final capabilities = _activeServerCapabilities;
    if (capabilities != null && !capabilities.supportsDomainFactory) {
      if (showSnackbars) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Domain Factory needs an updated bridge backend. Restart or update the backend, then try again.',
            ),
          ),
        );
      }
      return;
    }

    if (showSnackbars) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Starting Domain Factory mode...')),
      );
    }
    final started = await _chatController.startDomainFactoryMode(
      workspacePathOverride: workspacePathOverride,
    );
    if (!mounted) {
      return;
    }
    _updateStickToBottom(true);
    _scrollToBottom();
    if (showSnackbars) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            started
                ? 'Domain Factory mode is ready for implementation.'
                : _chatController.errorText ??
                    'Domain Factory is blocked. Check the chat message for details.',
          ),
        ),
      );
    }
  }

  Future<_NewProjectBasics?> _promptNewProjectBasics() async {
    return showDialog<_NewProjectBasics>(
      context: context,
      builder: (context) => const _NewProjectBasicsDialog(),
    );
  }

  Future<void> _startNewProjectFactoryChat(
    ProjectFactoryOptions options, {
    required ProjectFactoryDraft draft,
    required String projectTitle,
  }) async {
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Starting a New project chat...')),
    );
    await _chatController.createNewSession(title: projectTitle);
    if (!mounted) {
      return;
    }
    final session = _chatController.currentSession;
    if (session == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            _chatController.errorText ?? 'Could not start New project chat.',
          ),
        ),
      );
      return;
    }

    final didConfigure = await _chatController.updateAgentConfiguration(
      buildProjectFactoryIntakeConfiguration(session.agentConfiguration),
    );
    if (!mounted) {
      return;
    }
    if (!didConfigure) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            _chatController.errorText ??
                'Could not configure New project agents.',
          ),
        ),
      );
      return;
    }

    _projectFactoryDraftIdBySession[session.id] = draft.draftId;
    _projectFactoryGuidedIntakeBySession[session.id] = draft.guidedIntake;
    _hydratedProjectFactoryIntakeSessions.add(session.id);
    setState(() {
      _projectFactoryGuidedIntakeErrorText = null;
    });

    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text(
          'New Project intake started. Approve the contract to create the baseline.',
        ),
      ),
    );
  }

  ApiClient _projectFactoryClient() {
    return widget.projectFactoryClientOverride ??
        ApiClient(baseUrl: _activeServer?.baseUrl ?? widget.initialApiBaseUrl);
  }

  ApiClient _projectDocumentsClient() {
    return widget.projectDocumentsClientOverride ??
        ApiClient(baseUrl: _activeServer?.baseUrl ?? widget.initialApiBaseUrl);
  }

  Future<void> _hydrateProjectFactoryIntakeForSession(
    SessionDetail session,
  ) async {
    if (_projectFactoryDraftIdBySession.containsKey(session.id) ||
        _loadingProjectFactoryIntakeSessions.contains(session.id) ||
        _hydratedProjectFactoryIntakeSessions.contains(session.id)) {
      return;
    }
    if (!isProjectFactoryIntakeConfiguration(session.agentConfiguration)) {
      return;
    }

    setState(() {
      _loadingProjectFactoryIntakeSessions.add(session.id);
      _projectFactoryGuidedIntakeErrorText = null;
    });

    try {
      final drafts = await _projectFactoryClient().listProjectFactoryDrafts(
        limit: 100,
      );
      final draft = _matchProjectFactoryDraftForSession(session, drafts);
      if (!mounted || _chatController.selectedSessionId != session.id) {
        return;
      }
      setState(() {
        _hydratedProjectFactoryIntakeSessions.add(session.id);
        _loadingProjectFactoryIntakeSessions.remove(session.id);
        if (draft != null) {
          _projectFactoryDraftIdBySession[session.id] = draft.draftId;
          _projectFactoryGuidedIntakeBySession[session.id] = draft.guidedIntake;
        }
      });
    } catch (error) {
      if (!mounted || _chatController.selectedSessionId != session.id) {
        return;
      }
      setState(() {
        _hydratedProjectFactoryIntakeSessions.add(session.id);
        _loadingProjectFactoryIntakeSessions.remove(session.id);
        _projectFactoryGuidedIntakeErrorText =
            'Could not load New Project intake. $error';
      });
    }
  }

  ProjectFactoryDraftSummary? _matchProjectFactoryDraftForSession(
    SessionDetail session,
    List<ProjectFactoryDraftSummary> drafts,
  ) {
    final titleKey = _projectFactoryLookupKey(session.title);
    final titleSlug = _projectFactorySlugKey(session.title);
    for (final draft in drafts) {
      if (_projectFactoryLookupKey(draft.name) == titleKey ||
          _projectFactorySlugKey(draft.slug ?? '') == titleSlug ||
          _projectFactorySlugKey(
                  _fallbackWorkspaceName(draft.targetPath ?? '')) ==
              titleSlug) {
        return draft;
      }
    }
    return null;
  }

  Future<ProjectFactoryDraft?> _findOrCreateProjectFactoryGuidedDraft(
    ApiClient client,
    ProjectFactoryOptions options, {
    required String projectTitle,
    required List<String> initialAdminEmails,
  }) async {
    try {
      return await client.createProjectFactoryDraft(
        ProjectFactoryDraftRequest(
          name: projectTitle,
          businessType: options.businessTypes.isNotEmpty
              ? options.businessTypes.first
              : 'general',
          primaryGoal: 'Build a new application',
          platforms: options.defaultPlatforms.isNotEmpty
              ? options.defaultPlatforms
              : const <String>['ios', 'android', 'web'],
          backend: options.defaultBackend,
          frontendStrategy: options.defaultFrontendStrategy,
          guidedIntakeEnabled: true,
          initialAdminEmails: initialAdminEmails,
        ),
      );
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
              content: Text('Could not create guided intake draft.\n$error')),
        );
      }
      return null;
    }
  }

  Future<ProjectFactoryInitJob?> _startOrResumeProjectFactoryInitForDraft({
    required ApiClient client,
    required String draftId,
    required String sessionId,
  }) async {
    setState(() {
      _loadingProjectFactoryInitSessions.add(sessionId);
      _projectFactoryInitErrorText = null;
    });
    try {
      final initJob = await client.startProjectFactoryInit(
        draftId: draftId,
        chatSessionId: sessionId,
      );
      if (!mounted) {
        return initJob;
      }
      setState(() {
        _projectFactoryInitBySession[sessionId] = initJob;
        _loadingProjectFactoryInitSessions.remove(sessionId);
      });
      _scheduleProjectFactoryInitPoll(
        client: client,
        sessionId: sessionId,
        initJob: initJob,
      );
      return initJob;
    } catch (error) {
      if (!mounted) {
        return null;
      }
      setState(() {
        _loadingProjectFactoryInitSessions.remove(sessionId);
        _projectFactoryInitErrorText =
            'Could not start deterministic init. $error';
      });
      return null;
    }
  }

  void _scheduleProjectFactoryInitPoll({
    required ApiClient client,
    required String sessionId,
    required ProjectFactoryInitJob initJob,
    int attempt = 0,
  }) {
    _projectFactoryInitPollTimers.remove(sessionId)?.cancel();
    if (!_shouldPollProjectFactoryInit(initJob) || attempt >= 120) {
      _deferDomainFactoryStartAfterInit(sessionId, initJob);
      return;
    }
    _projectFactoryInitPollTimers[sessionId] = Timer(
      const Duration(seconds: 2),
      () async {
        if (!mounted) {
          return;
        }
        try {
          final latest =
              await client.getProjectFactoryInitJob(initJob.initJobId);
          if (!mounted) {
            return;
          }
          setState(() {
            _projectFactoryInitBySession[sessionId] = latest;
          });
          if (_shouldPollProjectFactoryInit(latest)) {
            _scheduleProjectFactoryInitPoll(
              client: client,
              sessionId: sessionId,
              initJob: latest,
              attempt: attempt + 1,
            );
            return;
          }
          unawaited(_maybeStartDomainFactoryAfterInit(sessionId, latest));
        } catch (error) {
          if (!mounted) {
            return;
          }
          setState(() {
            _projectFactoryInitErrorText =
                'Could not refresh deterministic init. $error';
          });
        }
      },
    );
  }

  void _deferDomainFactoryStartAfterInit(
    String sessionId,
    ProjectFactoryInitJob initJob,
  ) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          unawaited(_maybeStartDomainFactoryAfterInit(sessionId, initJob));
        }
      });
    });
  }

  bool _shouldPollProjectFactoryInit(ProjectFactoryInitJob job) {
    return !job.isReady &&
        !job.isBlockedWithContext &&
        job.status != 'failed' &&
        job.status != 'cancelled';
  }

  Future<void> _maybeStartDomainFactoryAfterInit(
    String sessionId,
    ProjectFactoryInitJob initJob,
  ) async {
    final canStartImplementation = initJob.readyForBusinessLlm ||
        initJob.isReady ||
        initJob.isBlockedWithContext ||
        initJob.canContinueWithBlockedContext;
    if (!canStartImplementation) {
      return;
    }
    if (_startingDomainFactoryAfterInitSessions.contains(sessionId)) {
      return;
    }
    final workspacePath = initJob.generatedWorkspacePath ??
        initJob.workspacePath ??
        initJob.projectPath;
    if (workspacePath == null || workspacePath.isEmpty) {
      return;
    }
    _startingDomainFactoryAfterInitSessions.add(sessionId);
    try {
      await _openDomainFactoryMode(
        workspacePathOverride: workspacePath,
        showSnackbars: false,
      );
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Baseline ready. Domain Factory implementation mode started.',
          ),
        ),
      );
    } finally {
      _startingDomainFactoryAfterInitSessions.remove(sessionId);
    }
  }

  Future<void> _answerProjectFactoryGuidedIntake(
    String sessionId,
    String questionId,
    Object? value,
  ) async {
    final draftId = _projectFactoryDraftIdBySession[sessionId];
    if (draftId == null) {
      return;
    }
    setState(() {
      _loadingProjectFactoryIntakeSessions.add(sessionId);
      _projectFactoryGuidedIntakeErrorText = null;
    });
    try {
      var intake =
          await _projectFactoryClient().answerProjectFactoryGuidedIntake(
        draftId: draftId,
        questionId: questionId,
        value: value,
      );
      if (intake.readyForConfirmation) {
        intake =
            await _projectFactoryClient().previewProjectFactoryGuidedIntake(
          draftId,
        );
      }
      if (!mounted) {
        return;
      }
      setState(() {
        _projectFactoryGuidedIntakeBySession[sessionId] = intake;
        _loadingProjectFactoryIntakeSessions.remove(sessionId);
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _loadingProjectFactoryIntakeSessions.remove(sessionId);
        _projectFactoryGuidedIntakeErrorText =
            'Could not save guided intake answer. $error';
      });
    }
  }

  Future<void> _previewProjectFactoryGuidedIntake(String sessionId) async {
    final draftId = _projectFactoryDraftIdBySession[sessionId];
    if (draftId == null) {
      return;
    }
    setState(() {
      _loadingProjectFactoryIntakeSessions.add(sessionId);
      _projectFactoryGuidedIntakeErrorText = null;
    });
    try {
      final intake =
          await _projectFactoryClient().previewProjectFactoryGuidedIntake(
        draftId,
      );
      if (!mounted) {
        return;
      }
      setState(() {
        _projectFactoryGuidedIntakeBySession[sessionId] = intake;
        _loadingProjectFactoryIntakeSessions.remove(sessionId);
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _loadingProjectFactoryIntakeSessions.remove(sessionId);
        _projectFactoryGuidedIntakeErrorText =
            'Could not preview guided intake contract. $error';
      });
    }
  }

  bool _projectFactoryGuidedIntakeAllowsBuild(String sessionId) {
    final intake = _projectFactoryGuidedIntakeBySession[sessionId];
    return intake?.buildAllowed == true || intake?.readyForConfirmation == true;
  }

  Future<void> _handleProjectFactoryApprovalButton() async {
    final shouldSendAsMessage =
        await _maybeActivateProjectFactoryBuildMode('ok');
    if (!mounted || !shouldSendAsMessage) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('New Project contract is not ready to approve yet.'),
      ),
    );
  }

  Future<ProjectFactoryGuidedIntake?> _confirmProjectFactoryGuidedIntake(
    String sessionId,
  ) async {
    final draftId = _projectFactoryDraftIdBySession[sessionId];
    if (draftId == null) {
      return null;
    }
    final current = _projectFactoryGuidedIntakeBySession[sessionId];
    if (current?.buildAllowed == true) {
      return current;
    }
    setState(() {
      _loadingProjectFactoryIntakeSessions.add(sessionId);
      _projectFactoryGuidedIntakeErrorText = null;
    });
    try {
      final intake =
          await _projectFactoryClient().confirmProjectFactoryGuidedIntake(
        draftId,
      );
      if (!mounted) {
        return intake;
      }
      setState(() {
        _projectFactoryGuidedIntakeBySession[sessionId] = intake;
        _loadingProjectFactoryIntakeSessions.remove(sessionId);
      });
      return intake;
    } catch (error) {
      if (!mounted) {
        return null;
      }
      setState(() {
        _loadingProjectFactoryIntakeSessions.remove(sessionId);
        _projectFactoryGuidedIntakeErrorText =
            'Could not approve guided intake contract. $error';
      });
      return null;
    }
  }

  Future<void> _openProjectFactoryHistory() async {
    final activeBaseUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    final client = ApiClient(baseUrl: activeBaseUrl);
    await showDialog<void>(
      context: context,
      builder: (context) => ProjectFactoryHistoryDialog(
        listJobs: () => client.listProjectFactoryJobs(),
        getJob: client.getProjectFactoryJob,
        onOpenProjectPath: (path) async {
          await _openProjectFactoryTargetPath(path);
        },
        listWebPreviews: () => client.listWebPreviews(),
        listWebPreviewInvites: client.listWebPreviewInvites,
        createWebPreviewInvite: client.createWebPreviewInvite,
        resendWebPreviewInvite: client.resendWebPreviewInvite,
        expireWebPreviewInvite: client.expireWebPreviewInvite,
        revokeWebPreviewInvite: client.revokeWebPreviewInvite,
        syncWebPreviewInvite: client.syncWebPreviewInvite,
        disableWebPreview: ({required previewId, ttlSeconds, reason}) =>
            client.disableWebPreview(previewId: previewId, reason: reason),
        expireWebPreview: ({required previewId, ttlSeconds, reason}) =>
            client.expireWebPreview(previewId: previewId, reason: reason),
        extendWebPreview: ({required previewId, ttlSeconds, reason}) =>
            client.extendWebPreview(
          previewId: previewId,
          ttlSeconds: ttlSeconds,
          reason: reason,
        ),
      ),
    );
  }

  Future<bool> _maybeActivateProjectFactoryBuildMode(String? message) async {
    if (!isProjectFactoryBuildConfirmation(message)) {
      return true;
    }
    final session = _chatController.currentSession;
    if (!isProjectFactoryIntakeConfiguration(session?.agentConfiguration)) {
      return true;
    }
    if (!projectFactoryHasBuildReadyMarker(session!.messages) &&
        !_projectFactoryGuidedIntakeAllowsBuild(session.id)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'New project is still collecting specs and diagram details.',
          ),
        ),
      );
      return true;
    }

    final approved = await _confirmProjectFactoryGuidedIntake(session.id);
    if (!mounted) {
      return false;
    }
    if (approved == null || approved.buildAllowed != true) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            _projectFactoryGuidedIntakeErrorText ??
                'Could not approve the New Project contract.',
          ),
        ),
      );
      return false;
    }
    final draftId = _projectFactoryDraftIdBySession[session.id];
    if (draftId == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('New Project draft is missing.')),
      );
      return false;
    }
    final initJob = await _startOrResumeProjectFactoryInitForDraft(
      client: _projectFactoryClient(),
      draftId: draftId,
      sessionId: session.id,
    );
    if (!mounted) {
      return false;
    }
    if (initJob == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            _projectFactoryInitErrorText ??
                'Could not start deterministic project init.',
          ),
        ),
      );
      return false;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text(
          'Contract approved. Deterministic baseline init started.',
        ),
      ),
    );
    return false;
  }

  // Legacy kickoff prompt kept until Plan 7 replaces it with init context packs.
  // ignore: unused_element
  String _projectFactoryKickoffPrompt(ProjectFactoryOptions options) {
    final workflow = options.creationWorkflow;
    final generatorRuns = workflow['generator_runs'] ?? 20;
    final reviewerRuns = workflow['reviewer_runs'] ?? 20;
    final platforms = options.defaultPlatforms.join(', ');
    final businessTypes = options.businessTypes.join(', ');
    final frontendStrategies = options.frontendStrategies
        .map((strategy) => strategy['id'] as String? ?? '')
        .where((id) => id.isNotEmpty)
        .join(', ');
    return '''
Estamos en modo New Project Factory dentro de un chat normal.

Primero respondeme al usuario, no generes archivos todavia. Tu primera respuesta debe explicar: "vamos a hacer un nuevo proyecto" y pedir lo minimo necesario para inferir o confirmar:
- nombre del proyecto;
- business type/rubro;
- primary goal;
- plataformas;
- backend;
- logo/icono;
- colores, estilo visual y referencias de look and feel;
- arquitectura visual/navegacion/pantallas esperadas, si ya las sabe;
- roles/permisos especiales si aplican;
- emails iniciales de administradores para enviar invites de Web Preview;
- entidades principales del dominio para DER/ERD;
- actores y permisos principales para diagrama de clases/componentes;
- integraciones externas esperadas para componentes/deployment;
- si hay imagenes adjuntas en este chat, usalas como referencia visual nativa.

Defaults si el usuario no modifica nada:
- plataformas: $platforms;
- backend: ${options.defaultBackend};
- frontendStrategy: ${options.defaultFrontendStrategy};
- frontend strategies soportadas: ${frontendStrategies.isEmpty ? 'flutter, svelte' : frontendStrategies};
- logo: generate;
- roles base: owner, admin, manager, staff, customer, guest;
- auth: login/registro + Google pending credentials;
- admin/domain management: incluido;
- notificaciones: incluido;
- workflow al confirmar: $generatorRuns generator passes y $reviewerRuns reviewer passes; cada generator pass va seguido inmediatamente por su reviewer pass antes del siguiente generator.
- business types sugeridos si necesita elegir: $businessTypes.
- first release default: Initial Preview Release, no produccion.
- admin emails iniciales: requeridos antes del marker build-ready; si faltan, preguntalos y no avances.
- flutter soporta APK preview, Workbench en APK y registro Bridge.
- svelte es web-first sobre Cloudflare Worker/D1; no prometas APK ni Bridge installable si no hay wrapper explicito.

Si el usuario no sabe el nombre, rubro o titulo, proponelo a partir de lo que cuente. Para colores, look and feel, navegacion y pantallas, si el usuario no lo define, inferilo desde el dominio y referencias; si la decision es riesgosa, propone una direccion recomendada con rationale breve antes del build. Antes de crear nada, devolve un preview corto del proyecto que vas a armar y pedi confirmacion explicita tipo "ok, dale para adelante".

Contrato semi-obligatorio antes del build:
- Trabaja como intake guiado con estados: collecting, ready_for_review, changes_requested, confirmed, build_started o blocked.
- Si falta informacion para armar spec, plan, tasks, release, assets o diagramas baseline, hace una o pocas preguntas concretas.
- Cada pregunta debe traer 2-4 respuestas sugeridas, marcar recomendada cuando aplique y permitir una opcion tipo "lo inferis vos".
- Para cada respuesta, deja claro si es user, inferred, default, asset, prior_context o system y si la confianza es low, medium o high.
- Los diagramas baseline a validar son: componentes, clases, DER/ERD y deployment. Agrega otros si el dominio lo pide.
- El preview previo al build debe incluir: brief normalizado, slug, business type, objetivo, plataformas, backend, entidades del dominio, roles/permisos, admin emails iniciales, assets/logo/icono, Workbench/SDD, defaults asumidos, blockers externos, riesgos, validacion y que hara generator/reviewer.
- En release/runtime profile, describi el Initial Preview Release por defecto: URL `https://preview.nienfos.com/<slug>`, API real `https://preview.nienfos.com/<slug>/api`, runtime profile `preview`, API runtime `cloudflare_preview`, persistencia Cloudflare D1, invite emails/admin links, expiracion/default TTL, delivery provider o manual-link fallback, APK `android-preview-v*`, Bridge registration en Codex Mobile Apps, checks de health/smoke/APK/Bridge, produccion pendiente/no solicitada y mock/demo solamente si el usuario lo pide explicitamente.
- Persisti el contrato en la conversacion: cuando cambie algo, muestra una version resumida del contrato y los pendientes.
- No incluyas la linea $kProjectFactoryReadyForBuildMarker hasta que el contrato este ready_for_review y el usuario haya validado explicitamente ese preview.
- Si el usuario pide construir antes de readiness, responde solo con las preguntas o blockers minimos que faltan.
- Cuando ya este validado y solo falte que el usuario confirme el arranque, termina tu respuesta con una linea exacta: $kProjectFactoryReadyForBuildMarker

Durante intake el reviewer esta apagado a proposito. Cuando el usuario confirme despues de ese marker, recien ahi ejecuta la creacion real usando Project Factory del bridge y el repo actual: draft/manifest, reference assets desde imagenes adjuntas del chat cuando existan, specs/plan/tasks, diagramas baseline, backend FastAPI, Flutter, auth/RBAC/admin/notificaciones, validacion y apertura del workspace. Mantene la conversacion practica y anda trabajando con el reviewer durante el build.
''';
  }

  // Kept for the Project Factory history/fallback dialog.
  // ignore: unused_element
  Future<Workspace> _openProjectFactoryTargetPath(String targetPath) async {
    await _chatController.refreshWorkspaces();
    final workspace = _chatController.workspaces.firstWhere(
      (item) => item.path == targetPath,
      orElse: () =>
          Workspace(name: _fallbackWorkspaceName(targetPath), path: targetPath),
    );
    await _pinWorkspaceToSidebar(workspace);
    await _createNewChatForWorkspace(workspace);
    return workspace;
  }

  Future<void> _openWorkspacePicker() async {
    if (_isOpeningWorkspacePicker) {
      return;
    }

    setState(() {
      _isOpeningWorkspacePicker = true;
    });

    Object? agentProfilesError;
    try {
      if (_chatController.workspaces.isEmpty) {
        await _chatController.refreshWorkspaces();
      }
      if (_chatController.agentProfiles.isEmpty) {
        try {
          await _chatController.refreshAgentProfiles();
        } catch (error) {
          agentProfilesError = error;
        }
      }
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Could not load projects for a new chat.\n$error'),
        ),
      );
      return;
    } finally {
      if (mounted) {
        setState(() {
          _isOpeningWorkspacePicker = false;
        });
      }
    }
    if (!mounted) {
      return;
    }

    if (_chatController.workspaces.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'No projects were found on this server. Add folders under PROJECTS_ROOT first.',
          ),
        ),
      );
      return;
    }

    if (agentProfilesError != null && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Agent profiles are unavailable. Using the built-in Generator profile for this new chat.\n$agentProfilesError',
          ),
        ),
      );
    }

    final draft = await _showNewChatPicker();

    if (draft != null) {
      await _pinWorkspaceToSidebar(draft.workspace);
      await _createNewChatForWorkspace(
        draft.workspace,
        agentProfileId: draft.agentProfile.id,
        turnSummariesEnabled: draft.turnSummariesEnabled,
      );
    }
  }

  Future<_NewChatDraft?> _showNewChatPicker() {
    final availableProfiles = _chatController.agentProfiles.isNotEmpty
        ? _chatController.agentProfiles
        : <AgentProfile>[_fallbackAgentProfile()];
    final sheet = _NewChatSheet(
      workspaces: _chatController.workspaces.where((w) => !isTeamWorkspace(w.path)).toList(),
      agentProfiles: availableProfiles,
      pinnedWorkspacePaths:
          _sidebarWorkspaces.map((workspace) => workspace.path).toSet(),
    );

    final prefersDialog = kIsWeb || MediaQuery.sizeOf(context).width >= 900;
    if (prefersDialog) {
      return showDialog<_NewChatDraft>(
        context: context,
        builder: (context) {
          return Dialog(
            backgroundColor: const Color(0xFF191B1F),
            insetPadding: const EdgeInsets.symmetric(
              horizontal: 24,
              vertical: 24,
            ),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 720, maxHeight: 760),
              child: sheet,
            ),
          );
        },
      );
    }

    return showModalBottomSheet<_NewChatDraft>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      backgroundColor: const Color(0xFF191B1F),
      constraints: BoxConstraints(
        maxWidth: 720,
        maxHeight: MediaQuery.sizeOf(context).height * 0.82,
      ),
      builder: (context) => sheet,
    );
  }

  Future<void> _createNewChatForWorkspace(
    Workspace workspace, {
    String? agentProfileId,
    bool turnSummariesEnabled = false,
  }) async {
    final fleet = _fleetOverview;
    if (fleet != null && fleet.hosts.length > 1) {
      final handled = await _placeNewChat(
        workspace,
        agentProfileId: agentProfileId,
        turnSummariesEnabled: turnSummariesEnabled,
      );
      if (handled) return;
    }
    await _chatController.createNewSessionWithProfile(
      workspacePath: workspace.path,
      agentProfileId: agentProfileId,
      turnSummariesEnabled: turnSummariesEnabled,
    );
    if (!mounted) {
      return;
    }

    final errorText = _chatController.errorText;
    if (errorText != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Could not start a chat for ${workspace.name}.\n$errorText',
          ),
          duration: const Duration(seconds: 4),
        ),
      );
    }
  }

  Future<void> _openRenameChatSheet(ChatSessionSummary session) async {
    final draft = await showModalBottomSheet<_RenameChatDraft>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      backgroundColor: const Color(0xFF191B1F),
      constraints: BoxConstraints(
        maxWidth: 640,
        maxHeight: MediaQuery.sizeOf(context).height * 0.86,
      ),
      builder: (context) => _RenameChatSheet(
        initialTitle: session.title,
        voiceEnabled: _resolvedAudioInputEnabled(),
        voiceStatusText: _resolveVoiceStatusText(),
        audioRecorderFactory:
            widget.audioRecorderFactoryOverride ?? AudioNoteRecorder.new,
        onBeginRecording: _handleBeginRecording,
      ),
    );

    if (!mounted || draft == null) {
      return;
    }

    var didUpdate = false;
    try {
      switch (draft.kind) {
        case _RenameChatDraftKind.manual:
          didUpdate = await _chatController.renameSession(
            session.id,
            title: draft.title!,
          );
          break;
        case _RenameChatDraftKind.generatedText:
          didUpdate = await _chatController.generateSessionTitle(
            session.id,
            instructions: draft.instructions,
          );
          break;
        case _RenameChatDraftKind.generatedAudio:
          didUpdate = await _chatController.generateSessionTitleFromAudio(
            session.id,
            draft.audioFile!,
            instructions: draft.instructions,
          );
          break;
      }
    } finally {
      final audioFile = draft.audioFile;
      if (audioFile != null) {
        final recorder =
            widget.audioRecorderFactoryOverride?.call() ?? AudioNoteRecorder();
        await recorder.cleanup(audioFile);
        await recorder.dispose();
      }
    }

    if (!mounted) {
      return;
    }
    final errorText = _chatController.errorText;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          didUpdate
              ? 'Chat renamed.'
              : 'Could not rename chat.${errorText == null ? '' : '\n$errorText'}',
        ),
        duration: const Duration(seconds: 3),
      ),
    );
  }

  Future<void> _openSaveCurrentAgentProfile() async {
    final currentSession = _chatController.currentSession;
    if (currentSession == null) {
      return;
    }

    final generator = currentSession.agentConfiguration.byId(AgentId.generator);
    if (generator == null) {
      return;
    }

    final draft = await showModalBottomSheet<_SaveAgentProfileDraft>(
      context: context,
      isScrollControlled: true,
      backgroundColor: const Color(0xFF191B1F),
      builder: (context) => _SaveAgentProfileSheet(
        initialName: generator.label,
        initialColorHex: currentSession.agentProfileColor,
      ),
    );

    if (draft == null) {
      return;
    }

    final profile = await _chatController.createAgentProfile(
      name: draft.name,
      description: draft.description,
      colorHex: draft.colorHex,
      configuration: currentSession.agentConfiguration,
    );
    if (!mounted || profile == null) {
      return;
    }

    await _chatController.applyAgentProfile(profile.id);
    if (!mounted) {
      return;
    }

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('Saved ${profile.name} for future chats.')),
    );
  }

  Future<void> _pinWorkspaceToSidebar(Workspace workspace) async {
    final alreadyPinned = _sidebarWorkspaces.any(
      (item) => item.path == workspace.path,
    );
    if (alreadyPinned) {
      return;
    }

    final updatedWorkspaces = <Workspace>[..._sidebarWorkspaces, workspace];
    setState(() {
      _sidebarWorkspaces = updatedWorkspaces;
    });

    final activeBaseUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    await _serverProfileStore.saveSidebarWorkspaces(
      activeBaseUrl,
      updatedWorkspaces,
    );
  }

  Future<void> _removeWorkspaceFromSidebar(Workspace workspace) async {
    final updatedWorkspaces = _sidebarWorkspaces
        .where((item) => item.path != workspace.path)
        .toList(growable: false);
    if (updatedWorkspaces.length == _sidebarWorkspaces.length) {
      return;
    }

    setState(() {
      _sidebarWorkspaces = updatedWorkspaces;
    });

    final activeBaseUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    await _serverProfileStore.saveSidebarWorkspaces(
      activeBaseUrl,
      updatedWorkspaces,
    );
  }

  Future<void> _initializeServerProfiles() async {
    final profiles = await _serverProfileStore.loadProfiles(
      defaultBaseUrl: widget.initialApiBaseUrl,
    );
    final activeProfileId = await _serverProfileStore.loadActiveProfileId();
    final sidebarExpanded = await _serverProfileStore.loadSidebarExpanded();
    final sidebarCollapsed = await _serverProfileStore.loadSidebarCollapsed();
    final sidebarWidth = await _serverProfileStore.loadSidebarWidth();
    final audioRepliesEnabled = await _serverProfileStore
        .loadAudioRepliesEnabled(widget.initialApiBaseUrl);
    final audioReplyPlaybackSpeed = await _serverProfileStore
        .loadAudioReplyPlaybackSpeed(widget.initialApiBaseUrl);
    final resolvedActiveProfile = profiles.firstWhere(
      (profile) => profile.id == activeProfileId,
      orElse: () => profiles.first,
    );

    setState(() {
      _serverProfiles = profiles;
      _activeServer = resolvedActiveProfile;
      _activeServerHealth = null;
      _sidebarExpanded = sidebarExpanded;
      _sidebarCollapsed = sidebarCollapsed;
      _sidebarWidth = sidebarWidth;
      _audioRepliesEnabled = audioRepliesEnabled;
      _audioReplyPlaybackSpeed = audioReplyPlaybackSpeed;
    });
    await _replyPlaybackService.setPlaybackSpeed(audioReplyPlaybackSpeed);

    final didConnect = await _switchToServer(
      resolvedActiveProfile,
      initialize: true,
    );
    if (didConnect) {
      return;
    }

    final localProfile = profiles.firstWhere(
      (profile) => profile.id == 'default-server',
      orElse: () => ServerProfile(
        id: 'default-server',
        name: 'Local',
        baseUrl: widget.initialApiBaseUrl,
      ),
    );
    if (localProfile.baseUrl == resolvedActiveProfile.baseUrl) {
      return;
    }

    await _switchToServer(localProfile, initialize: true);
  }

  Future<bool> _switchToServer(
    ServerProfile profile, {
    bool initialize = false,
  }) async {
    final client = ApiClient(baseUrl: profile.baseUrl);
    final nextController = ChatController(
      apiClient: client,
      outbox: MessageOutbox.forServer(client),
      negotiateOutbox: true,
      notificationService: widget.notificationService,
    );
    final sidebarWorkspaces = await _serverProfileStore.loadSidebarWorkspaces(
      profile.baseUrl,
    );
    final sessionReadMarkers = await _serverProfileStore.loadSessionReadMarkers(
      profile.baseUrl,
    );
    final audioRepliesEnabled =
        await _serverProfileStore.loadAudioRepliesEnabled(profile.baseUrl);
    final audioReplyPlaybackSpeed =
        await _serverProfileStore.loadAudioReplyPlaybackSpeed(profile.baseUrl);
    nextController.addListener(_handleChatControllerChanged);

    final previousController = _chatController;
    await _replyPlaybackService.setServer(client);
    await _replyPlaybackService.setPlaybackSpeed(audioReplyPlaybackSpeed);
    setState(() {
      _sessionSearchDebounce?.cancel();
      client.setSessionFilter(archived: _showArchivedChatsInSidebar, search: _sessionSearch);
      _chatController = nextController;
      _runsMonitor?.attach(client);
      if (widget.enableServerBootstrap) nextController.startLiveSync();
      _activeServer = profile;
      _activeServerHealth = null;
      _prodUpdateStatus = null;
      _activeServerCapabilities = null;
      _activeCodexTooling = null;
      _sidebarWorkspaces = sidebarWorkspaces;
      _visibleSessionLimitsByGroup.clear();
      _sessionReadMarkers = sessionReadMarkers;
      _serverErrorText = null;
      _codexToolingErrorText = null;
      _audioRepliesEnabled = audioRepliesEnabled;
      _audioReplyPlaybackSpeed = audioReplyPlaybackSpeed;
      _isLoadingCodexTooling = true;
    });
    widget.onActiveServerBaseUrlChanged?.call(profile.baseUrl);
    _lastObservedSessionId = null;
    _updateStickToBottom(true);
    await _serverProfileStore.saveActiveProfileId(profile.id);
    if (_fleetOverview != null) setState(() => _fleetOverview = null);
    unawaited(_refreshFleet());

    var didConnect = false;
    try {
      final healthFuture = client.getHealth();
      final capabilitiesFuture = client.getCapabilities();
      // Handle the optional request immediately; DEV may reject it
      // before the health and capabilities requests complete.
      final prodUpdateFuture = client.getProdUpdateStatus().then<ProdUpdateStatus?>(
        (value) => value,
        onError: (Object _, StackTrace __) => null,
      );
      final initializeFuture = _chatController.initialize();
      final health = await healthFuture;
      final capabilities = await capabilitiesFuture;
      ProdUpdateStatus? prodUpdateStatus;
      try {
        prodUpdateStatus = await prodUpdateFuture;
      } catch (_) {
        prodUpdateStatus = null;
      }
      await initializeFuture;
      CodexToolingSnapshot? codexTooling;
      String? codexToolingErrorText;
      try {
        codexTooling = await client.getCodexTooling(
          workspacePath: _chatController.currentSession?.workspacePath,
        );
      } catch (error) {
        codexToolingErrorText =
            'Codex tooling is unavailable on this backend.\n$error';
      }
      if (mounted) {
        setState(() {
          _activeServerHealth = health;
          _prodUpdateStatus = prodUpdateStatus;
          _activeServerCapabilities = capabilities;
          _activeCodexTooling = codexTooling;
          _codexToolingErrorText = codexToolingErrorText;
          _isLoadingCodexTooling = false;
        });
      }
      _replyPlaybackService.setCapabilities(capabilities);
      didConnect = true;
    } catch (error) {
      _replyPlaybackService.setCapabilities(null);
      setState(() {
        _activeServerHealth = null;
        _activeServerCapabilities = null;
        _activeCodexTooling = null;
        _serverErrorText = 'Failed to connect to ${profile.name}.\n$error';
        _codexToolingErrorText = null;
        _isLoadingCodexTooling = false;
      });
    }

    if (!identical(previousController, nextController)) {
      previousController
        ..removeListener(_handleChatControllerChanged)
        ..dispose();
    }
    return didConnect;
  }

  Future<void> _refreshCodexTooling({bool showLoading = false}) async {
    final activeServer = _activeServer;
    if (activeServer == null) {
      return;
    }

    if (showLoading && mounted) {
      setState(() {
        _isLoadingCodexTooling = true;
        _codexToolingErrorText = null;
      });
    }

    try {
      final snapshot =
          await ApiClient(baseUrl: activeServer.baseUrl).getCodexTooling(
        workspacePath: _chatController.currentSession?.workspacePath,
      );
      if (!mounted) {
        return;
      }
      setState(() {
        _activeCodexTooling = snapshot;
        _codexToolingErrorText = null;
        _isLoadingCodexTooling = false;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _activeCodexTooling = null;
        _codexToolingErrorText =
            'Codex tooling is unavailable on this backend.\n$error';
        _isLoadingCodexTooling = false;
      });
    }
  }

  Future<void> _openInstallableAppsSheet() async {
    final activeServer = _activeServer;
    if (activeServer == null) {
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('No active bridge server.')));
      return;
    }
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (context) => FractionallySizedBox(
        heightFactor: 0.82,
        child: InstallableAppsSheet(
          apiClient: ApiClient(baseUrl: activeServer.baseUrl),
        ),
      ),
    );
  }

  Future<CodexToolingSnapshot?> _installCodexMcpApp(CodexMcpApp app) async {
    if (widget.codexMcpAppInstallerOverride != null) {
      final snapshot = await widget.codexMcpAppInstallerOverride!(app);
      if (mounted) {
        setState(() {
          _activeCodexTooling = snapshot;
          _codexToolingErrorText = null;
        });
      }
      return snapshot;
    }
    final activeServer = _activeServer;
    if (activeServer == null) {
      return _activeCodexTooling;
    }

    final client = ApiClient(baseUrl: activeServer.baseUrl);
    await client.installCodexMcpApp(app.appId);
    final snapshot = await client.getCodexTooling(
      workspacePath: _chatController.currentSession?.workspacePath,
    );
    if (mounted) {
      setState(() {
        _activeCodexTooling = snapshot;
        _codexToolingErrorText = null;
      });
    }
    return snapshot;
  }

  Future<void> _openMcpAppHost(CodexMcpApp app, {String? focusHint}) async {
    if (!mounted) {
      return;
    }
    final apps = _activeCodexTooling?.mcpApps ?? <CodexMcpApp>[app];
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        fullscreenDialog: true,
        builder: (context) => _McpAppHostScreen(
          apps: apps,
          initialAppId: app.appId,
          focusHint: focusHint,
        ),
      ),
    );
  }

  Future<bool> _maybeHandleOpenMcpAppCommand(String rawMessage) async {
    if ((_activeCodexTooling?.mcpApps.isEmpty ?? true) &&
        _activeServer != null) {
      await _refreshCodexTooling(showLoading: false);
    }
    final request = _matchMcpAppOpenCommand(rawMessage, _activeCodexTooling);
    if (request == null) {
      return false;
    }
    await _openMcpAppHost(request.app, focusHint: request.focusHint);
    if (!mounted) {
      return true;
    }
    _textController.clear();
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text('Opened ${request.app.name}.'),
        duration: const Duration(seconds: 1),
      ),
    );
    return true;
  }

  AgentProfile _fallbackAgentProfile() {
    return const AgentProfile(
      id: 'default',
      name: 'Generator',
      description: 'Default implementation agent for general coding work.',
      colorHex: '#55D6BE',
      prompt:
          'You are the primary implementation Codex. Continue the task directly, produce concrete progress, and keep the output practical.',
      configuration: kDefaultAgentConfiguration,
      isBuiltin: true,
    );
  }

  Future<void> _openAgentStudio() async {
    final currentSession = _chatController.currentSession;
    if (currentSession == null) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Open or create a chat before configuring agents.'),
        ),
      );
      return;
    }

    final draft = await showModalBottomSheet<_AgentStudioDraft>(
      context: context,
      isScrollControlled: true,
      backgroundColor: const Color(0xFF191B1F),
      builder: (context) {
        return _AgentStudioSheet(session: currentSession);
      },
    );

    if (draft == null) {
      return;
    }

    final didUpdate = await _chatController.updateAgentStudioSettings(
      configuration: draft.configuration,
      turnSummariesEnabled: draft.turnSummariesEnabled,
    );
    if (!mounted || didUpdate) {
      return;
    }

    final errorText =
        _chatController.errorText ?? 'Failed to save agent settings.';
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(SnackBar(content: Text(errorText)));
  }

  Future<void> _openReplyModePicker() async {
    await showModalBottomSheet<void>(
      context: context,
      backgroundColor: const Color(0xFF191B1F),
      builder: (context) {
        var sheetAudioRepliesEnabled = _audioRepliesEnabled;
        var sheetPlaybackSpeed = _audioReplyPlaybackSpeed;
        return StatefulBuilder(
          builder: (context, setSheetState) {
            return SafeArea(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  const ListTile(
                    title: Text('Reply mode'),
                    subtitle: Text(
                      'Choose whether assistant replies stay as text or are spoken aloud',
                    ),
                  ),
                  ListTile(
                    leading: Icon(
                      sheetAudioRepliesEnabled
                          ? Icons.radio_button_unchecked_rounded
                          : Icons.radio_button_checked_rounded,
                    ),
                    title: const Text('Text replies'),
                    subtitle: const Text('Keep assistant responses silent'),
                    onTap: () async {
                      await _setAudioRepliesEnabled(false);
                      setSheetState(() {
                        sheetAudioRepliesEnabled = false;
                      });
                    },
                  ),
                  ListTile(
                    leading: Icon(
                      sheetAudioRepliesEnabled
                          ? Icons.radio_button_checked_rounded
                          : Icons.radio_button_unchecked_rounded,
                    ),
                    title: const Text('Audio replies'),
                    subtitle: Text(
                      'Speak assistant responses at ${_formatPlaybackSpeed(sheetPlaybackSpeed)}',
                    ),
                    onTap: () async {
                      await _setAudioRepliesEnabled(true);
                      setSheetState(() {
                        sheetAudioRepliesEnabled = true;
                      });
                    },
                  ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 4, 16, 20),
                    child: Align(
                      alignment: Alignment.centerLeft,
                      child: Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: _audioReplyPlaybackSpeeds.map((speed) {
                          final selected =
                              (sheetPlaybackSpeed - speed).abs() < 0.01;
                          return ChoiceChip(
                            label: Text(_formatPlaybackSpeed(speed)),
                            selected: selected,
                            onSelected: (_) async {
                              await _setAudioReplyPlaybackSpeed(speed);
                              setSheetState(() {
                                sheetPlaybackSpeed = speed;
                              });
                            },
                          );
                        }).toList(),
                      ),
                    ),
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }

  Future<void> _setAudioRepliesEnabled(bool nextValue) async {
    if (nextValue == _audioRepliesEnabled) {
      return;
    }

    final activeBaseUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    await _serverProfileStore.saveAudioRepliesEnabled(activeBaseUrl, nextValue);
    if (!mounted) {
      return;
    }

    if (nextValue) {
      final currentSession = _chatController.currentSession;
      if (currentSession != null) {
        _replyPlaybackService.seedSession(currentSession);
      }
    } else {
      await _replyPlaybackService.stop();
    }

    setState(() {
      _audioRepliesEnabled = nextValue;
    });
  }

  Future<void> _setAudioReplyPlaybackSpeed(double speed) async {
    final normalizedSpeed = _normalizeAudioReplyPlaybackSpeed(speed);
    if ((normalizedSpeed - _audioReplyPlaybackSpeed).abs() < 0.01) {
      return;
    }

    final activeBaseUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    await _serverProfileStore.saveAudioReplyPlaybackSpeed(
      activeBaseUrl,
      normalizedSpeed,
    );
    await _replyPlaybackService.setPlaybackSpeed(normalizedSpeed);
    if (!mounted) {
      return;
    }

    setState(() {
      _audioReplyPlaybackSpeed = normalizedSpeed;
    });
  }

  double _normalizeAudioReplyPlaybackSpeed(double speed) {
    return _audioReplyPlaybackSpeeds.reduce((closest, candidate) {
      final closestDistance = (closest - speed).abs();
      final candidateDistance = (candidate - speed).abs();
      return candidateDistance < closestDistance ? candidate : closest;
    });
  }

  String _formatPlaybackSpeed(double speed) {
    if (speed == speed.roundToDouble()) {
      return '${speed.toInt()}x';
    }
    return '${speed.toStringAsFixed(2).replaceFirst(RegExp(r'0$'), '')}x';
  }

  Future<void> _handleBeginRecording() async {
    await _replyPlaybackService.handleBeginRecording();
  }

  Future<void> _openServerManager() async {
    final result = await showModalBottomSheet<ServerProfile>(
      context: context,
      backgroundColor: const Color(0xFF191B1F),
      isScrollControlled: true,
      builder: (context) => _ServerManagerSheet(
        profiles: _serverProfiles,
        activeProfileId: _activeServer?.id,
        onAddServer: _addServerProfile,
      ),
    );

    if (result != null &&
        (_activeServer == null || result.id != _activeServer!.id)) {
      await _switchToServer(result);
    }
  }

  Future<void> _toggleSidebarExpanded() async {
    final nextValue = !_sidebarExpanded;
    setState(() {
      _sidebarExpanded = nextValue;
    });
    await _serverProfileStore.saveSidebarExpanded(nextValue);
  }

  // ------------------------------------------------------------ flota de equipos
  Future<void> _refreshFleet() async {
    if (_fleetRefreshing || !mounted) return;
    final controller = _chatController;
    _fleetRefreshing = true;
    try {
      final overview = await controller.apiClient.fleetOverview(limit: 100);
      if (!mounted || controller != _chatController) return;
      setState(() => _fleetOverview = overview);
      if (overview != null) _notifyFleetQuestions(overview);
    } catch (_) {
      // Informativo: si no responde se conserva lo último que se vio.
    } finally {
      _fleetRefreshing = false;
    }
  }

  void _notifyFleetQuestions(FleetOverview overview) {
    for (final q in overview.questions) {
      if (!_fleetNotifiedQuestions.add(q.id)) continue;
      unawaited(widget.notificationService.showChatCompleted(
        ChatCompletedNotification(
          id: q.id.hashCode & 0x7fffffff,
          title: q.questionText ?? '¿Lo corro en la Lenovo?',
          body: 'Sin respuesta va a ${q.fallbackLabel ?? 'Batata'} en '
              '${((q.secondsLeft ?? 180) / 60).ceil()} min. Abrí la app para responder.',
          channel: ChatNotificationChannel.generic,
        ),
      ).catchError((Object _) {}));
    }
  }

  Widget _buildFleetPanel(BuildContext context) {
    return FleetPanel(
      key: const ValueKey('fleet-panel'),
      overview: _fleetOverview!,
      busyQuestionIds: _fleetBusyQuestions,
      selectedSessionId: _chatController.selectedSessionId,
      showSessionsElsewhere: false,
      onOpenSession: (session) {
        _closeSidebarIfDrawer(context);
        unawaited(_openFleetSession(session));
      },
      onAnswer: (question, choice) => unawaited(_answerFleetQuestion(question, choice)),
    );
  }

  Color _fleetHostColorFor(String host) {
    for (final h in _fleetOverview?.hosts ?? const <FleetHost>[]) {
      if (h.name == host) return fleetHostColor(h);
    }
    return const Color(0xFF55D6BE);
  }

  String _normalizeUrl(String url) => url.trim().replaceAll(RegExp(r'/+$'), '');

  Future<void> _openFleetSession(FleetSession session) async {
    final url = session.appUrl;
    if (url == null || url.isEmpty) {
      _showNotificationNotice('No sé cómo llegar a ${session.hostLabel} desde la app.');
      return;
    }
    final target = _normalizeUrl(url);
    final active = _normalizeUrl(_activeServer?.baseUrl ?? widget.initialApiBaseUrl);
    if (target != active) {
      ServerProfile? profile =
          _serverProfiles.where((p) => _normalizeUrl(p.baseUrl) == target).firstOrNull;
      try {
        profile ??= await _addServerProfile(session.hostLabel, target);
      } catch (error) {
        _showNotificationNotice('No pude conectar con ${session.hostLabel}.');
        return;
      }
      if (profile == null || !await _switchToServer(profile)) return;
    }
    await _chatController.refreshSessions();
    await _chatController.selectSession(session.id);
  }

  Future<void> _answerFleetQuestion(FleetPlacement question, String choice) async {
    setState(() => _fleetBusyQuestions.add(question.id));
    try {
      final url = question.answerUrl;
      final client = url == null || url.isEmpty
          ? _chatController.apiClient
          : ApiClient(baseUrl: _normalizeUrl(url));
      final result = await client.answerPlacement(question.id, choice);
      if (result.isPlaced) {
        _showNotificationNotice('Chat nuevo en ${result.resultLabel}: ${result.reason ?? ''}');
      } else if (result.isFailed) {
        _showNotificationNotice('No se pudo crear el chat: ${result.error ?? ''}');
      }
    } catch (error) {
      _showNotificationNotice('No pude responder la pregunta: $error');
    } finally {
      if (mounted) setState(() => _fleetBusyQuestions.remove(question.id));
      unawaited(_refreshFleet());
    }
  }

  /// Chat nuevo con el selector de equipo. Devuelve false si hay que crearlo como antes.
  Future<bool> _placeNewChat(
    Workspace workspace, {
    String? agentProfileId,
    bool turnSummariesEnabled = false,
  }) async {
    final client = _chatController.apiClient;
    FleetPlacement placement;
    try {
      placement = await client.createPlacement(
        workspacePath: workspace.path,
        agentProfileId: agentProfileId,
        turnSummariesEnabled: turnSummariesEnabled,
        originHost: _fleetOverview?.self,
        clientRequestId: 'app-${DateTime.now().microsecondsSinceEpoch}',
      );
    } catch (_) {
      return false;
    }
    if (!mounted) return true;
    if (placement.isQuestion) {
      final resolved = await showDialog<FleetPlacement>(
        context: context,
        builder: (_) => FleetPlacementDialog(client: client, initial: placement),
      );
      unawaited(_refreshFleet());
      if (resolved == null) return true; // sigue pendiente en el panel de equipos
      placement = resolved;
    }
    final sessionId = placement.resultSessionId;
    if (placement.isFailed || sessionId == null) {
      _showNotificationNotice(
          'No se pudo crear el chat en ${placement.resultLabel ?? 'otro equipo'}. ${placement.error ?? ''}');
      return true;
    }
    _showNotificationNotice('Chat nuevo en ${placement.resultLabel}: ${placement.reason ?? ''}');
    await _openFleetSession(FleetSession(
      host: placement.resultHost ?? '',
      hostLabel: placement.resultLabel ?? '',
      appUrl: placement.resultHost == _fleetOverview?.self
          ? (_activeServer?.baseUrl ?? widget.initialApiBaseUrl)
          : placement.resultAppUrl,
      id: sessionId,
      title: '',
      workspaceName: workspace.name,
      running: false,
    ));
    unawaited(_refreshFleet());
    return true;
  }

  Future<ServerProfile?> _addServerProfile(String name, String baseUrl) async {
    final normalizedBaseUrl = baseUrl.trim().replaceAll(RegExp(r'/$'), '');
    final client = ApiClient(baseUrl: normalizedBaseUrl);
    final health = await client.getHealth();
    final profile = ServerProfile(
      id: DateTime.now().microsecondsSinceEpoch.toString(),
      name: name.trim().isNotEmpty ? name.trim() : health.serverName,
      baseUrl: normalizedBaseUrl,
    );

    final existingIndex = _serverProfiles.indexWhere(
      (server) => server.baseUrl == normalizedBaseUrl,
    );
    final updatedProfiles = List<ServerProfile>.from(_serverProfiles);
    if (existingIndex >= 0) {
      updatedProfiles[existingIndex] = profile;
    } else {
      updatedProfiles.add(profile);
    }

    await _serverProfileStore.saveProfiles(updatedProfiles);
    setState(() {
      _serverProfiles = updatedProfiles;
    });

    return profile;
  }

  Widget _buildAppBarTitle({required bool isCompactAppBar}) {
    final currentSession = _chatController.currentSession;
    // One compact line (title + environment + agent) and a muted meta line.
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(
          children: <Widget>[
            Flexible(
              child: Text(
                currentSession?.title ?? 'Codex Remote',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                    fontSize: 16, fontWeight: FontWeight.w600, letterSpacing: -0.1),
              ),
            ),
            // En el celular las etiquetas se achican antes que pisar los botones
            // de la derecha; el equipo ya figura en el subtítulo («Corre en …»).
            Flexible(
              flex: isCompactAppBar ? 2 : 0,
              child: FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.centerLeft,
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    if (!isCompactAppBar &&
                        _fleetOverview != null &&
                        _fleetOverview!.selfLabel.isNotEmpty) ...[
                      const SizedBox(width: 8),
                      FleetHostBadge(
                        key: const ValueKey('fleet-current-host'),
                        label: _fleetOverview!.selfLabel,
                      ),
                    ],
                    if (_activeServerHealth?.environmentIdentity != null) ...[
                      const SizedBox(width: 8),
                      _EnvironmentIdentityBadge(
                        identity: _activeServerHealth!.environmentIdentity!,
                      ),
                    ],
                    if (!isCompactAppBar && currentSession != null) ...[
                      const SizedBox(width: 6),
                      _AgentProfilePill(
                        label: currentSession.agentProfileName,
                        color: _colorFromHex(currentSession.agentProfileColor),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 2),
        Text(
          _buildAppBarSubtitle(isCompactAppBar: isCompactAppBar),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 12, color: AppPalette.textMuted),
        ),
      ],
    );
  }

  String _buildAppBarSubtitle({required bool isCompactAppBar}) {
    final segments = <String>[
      _fleetOverview != null && _fleetOverview!.selfLabel.isNotEmpty
          ? 'Corre en ${_fleetOverview!.selfLabel}'
          : _activeServer != null
              ? 'Servidor: ${_activeServer!.name}'
              : 'Los comandos corren en esta máquina',
    ];
    final currentSession = _chatController.currentSession;
    if (currentSession != null) {
      segments.add(currentSession.workspaceName);
      final placementReason =
          _fleetOverview?.sessionById(currentSession.id)?.placementReason;
      if (placementReason != null && placementReason.isNotEmpty) {
        segments.add('Equipo elegido: $placementReason');
      }
      final statusLine = currentSession.conversationProduct?.statusLine.trim();
      if (statusLine != null && statusLine.isNotEmpty) {
        segments.add(statusLine);
      }
    }
    final usageLabel = _activeCodexTooling?.status.usageLabel?.trim();
    if (usageLabel != null && usageLabel.isNotEmpty) {
      segments.add(usageLabel);
    }
    if (!isCompactAppBar) {
      if (_activeServerHealth != null) {
        segments.add(
          _activeServerHealth!.audioTranscriptionReady
              ? 'Audio listo'
              : 'Audio no disponible',
        );
      }
    }
    return segments.join('  •  ');
  }

  List<Widget> _buildAppBarActions({required bool isCompactAppBar}) {
    final hasSummaryMessages = _summaryMessageCountForCurrentSession() > 0;
    final hasTurnSummaries = _turnSummaryCountForCurrentSession() > 0;
    final canShowAnySummary = hasSummaryMessages ||
        hasTurnSummaries ||
        (_chatController.currentSession?.turnSummariesEnabled ?? false);
    final showingSummaryView = _chatBodyView != _ChatBodyView.conversation;
    final activeBase = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    final primaryActions = <Widget>[
      if (widget.enableServerBootstrap || widget.claudeUsageHttpClient != null)
        ClaudeUsageButton(
          compact: isCompactAppBar,
          httpClient: widget.claudeUsageHttpClient,
          baseUrls: <String>[
            activeBase,
            ..._serverProfiles.map((p) => p.baseUrl).where((u) => u != activeBase),
          ],
        ),
      AgentProposalsButton(
        key: ValueKey('proposals:${_activeServer?.baseUrl ?? widget.initialApiBaseUrl}'),
        baseUrl: _activeServer?.baseUrl ?? widget.initialApiBaseUrl,
        autoStart: widget.enableServerBootstrap && _activeServer != null,
        notificationService: widget.notificationService,
        onOpenChat: (id) => _chatController.selectSession(id),
      ),
      // On phones these live in the overflow menu so the title stays legible.
      if (!isCompactAppBar)
        AgentStudioStatusButton(
          session: _chatController.currentSession,
          onPressed: () async {
            await _openAgentStudio();
          },
        ),
      if (!isCompactAppBar)
      IconButton(
        onPressed: !showingSummaryView && !canShowAnySummary
            ? null
            : () {
                if (showingSummaryView) {
                  _setChatBodyView(_ChatBodyView.conversation);
                  return;
                }
                _setChatBodyView(_preferredSummaryView());
              },
        icon: Icon(
          showingSummaryView
              ? Icons.chat_bubble_outline_rounded
              : Icons.summarize_outlined,
        ),
        tooltip: showingSummaryView ? 'Show full chat' : 'View summary',
      ),
    ];
    final overflowMenu = PopupMenuButton<_AppBarOverflowAction>(
          tooltip: 'Más acciones',
          icon: const Icon(Icons.more_vert),
          onSelected: (action) {
            unawaited(_handleAppBarOverflowAction(action));
          },
          itemBuilder: (context) => <PopupMenuEntry<_AppBarOverflowAction>>[
            if (isCompactAppBar)
              _buildAppBarOverflowMenuItem(
                action: _AppBarOverflowAction.agentStudio,
                icon: Icons.smart_toy_outlined,
                label: 'Agente y modelo',
              ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.newChat,
              icon: Icons.add,
              label: 'Choose project for new chat',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.newProject,
              icon: Icons.create_new_folder_outlined,
              label: 'New project',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.projectHistory,
              icon: Icons.history,
              label: 'Project history',
            ),
            const PopupMenuDivider(),
            _buildAppBarOverflowMenuItem(action: _AppBarOverflowAction.objectiveTeam, icon: Icons.hub_outlined, label: 'Equipo por objetivos'),
            _buildAppBarOverflowMenuItem(action: _AppBarOverflowAction.deployments,
              icon: Icons.cloud_outlined, label: 'Deploys · Workspace'),
            _buildAppBarOverflowMenuItem(action: _AppBarOverflowAction.notifications,
              icon: Icons.notifications_outlined, label: 'Notificaciones'),
            _buildAppBarOverflowMenuItem(action:_AppBarOverflowAction.work,icon:Icons.playlist_play_rounded,label:'Backlog · Workspace'),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.apps,
              icon: Icons.apps_rounded,
              label: 'Apps',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.secrets,
              icon: Icons.lock_outline_rounded,
              label: 'Secrets',
              enabled: _chatController.currentSession != null,
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.conversationContext,
              icon: Icons.topic_outlined,
              label: 'What are we doing?',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.summaryView,
              icon: showingSummaryView
                  ? Icons.chat_bubble_outline_rounded
                  : Icons.summarize_outlined,
              label: showingSummaryView ? 'Show full chat' : 'View summary',
              enabled: showingSummaryView ||
                  (_chatController.currentSession != null && canShowAnySummary),
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.codexTools,
              icon: Icons.tune_rounded,
              label: _codexSelectionCount(_currentComposerDraft().codexRunOptions) > 0
                  ? 'Codex tools (${_codexSelectionCount(_currentComposerDraft().codexRunOptions)} activas)'
                  : 'Codex tools',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.saveCurrentAgent,
              icon: Icons.bookmark_add_outlined,
              label: 'Save current agent',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.replyMode,
              icon: _audioRepliesEnabled
                  ? Icons.volume_up_rounded
                  : Icons.volume_mute_rounded,
              label: _audioRepliesEnabled
                  ? 'Audio replies ${_formatPlaybackSpeed(_audioReplyPlaybackSpeed)}'
                  : 'Text replies enabled',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.operations,
              icon: Icons.monitor_heart_outlined,
              label: 'Operations',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.relevo,
              icon: Icons.swap_horiz_rounded,
              label: 'Pasar a otro equipo',
            ),
            _buildAppBarOverflowMenuItem(
              action: _AppBarOverflowAction.servers,
              icon: Icons.computer,
              label: 'Servers',
            ),
          ],
        );
    if (isCompactAppBar) {
      primaryActions.add(IconButton(
        onPressed: () async {
          await _openWorkspacePicker();
        },
        icon: const Icon(Icons.add),
        tooltip: 'Nuevo chat',
      ));
      primaryActions.add(overflowMenu);
      return primaryActions;
    }
    return <Widget>[
      ...primaryActions,
      const SizedBox(width: 4),
      Padding(
        padding: const EdgeInsets.symmetric(vertical: 10),
        child: FilledButton.tonalIcon(
          onPressed: () async {
            await _openWorkspacePicker();
          },
          icon: const Icon(Icons.add, size: 18),
          label: const Text('Nuevo chat'),
        ),
      ),
      overflowMenu,
      const SizedBox(width: 8),
    ];
  }

  PopupMenuItem<_AppBarOverflowAction> _buildAppBarOverflowMenuItem({
    required _AppBarOverflowAction action,
    required IconData icon,
    required String label,
    bool enabled = true,
  }) {
    return PopupMenuItem<_AppBarOverflowAction>(
      value: action,
      enabled: enabled,
      child: Row(
        children: <Widget>[
          Icon(icon, size: 18),
          const SizedBox(width: 12),
          Expanded(child: Text(label, overflow: TextOverflow.ellipsis)),
        ],
      ),
    );
  }

  Future<void> _openVoiceMode({bool announceNotices = false}) async {
    if (_voiceModeOpen) return;
    _voiceModeOpen = true;
    final api = await _voiceModeApi();
    if (!mounted) {
      _voiceModeOpen = false;
      return;
    }
    try {
      await Navigator.of(context).push<void>(MaterialPageRoute(
        fullscreenDialog: true,
        builder: (_) => VoiceModeScreen(
          forceListen: announceNotices,
          onStartCall: CarCall.supported
              ? (roleId, roleLabel) =>
                  CarCall.start(roleId: roleId, roleLabel: roleLabel)
              : null,
          noticePreference: _delegatedNavigation?.noticePreference ??
              const SharedPrefsDelegatedNoticePreference(),
          controllerFactory: () => VoiceModeController(
            backend: ApiVoiceBackend(api),
            microphone: RecordVoiceMicrophone(),
            speaker: AudioPlayerVoiceSpeaker(equipoAudio: true),
            cue: ChimeVoiceCue(equipoAudio: true),
            announceNoticesOnStart: announceNotices,
            readStore: SharedPrefsVoiceReadStore(api.baseUrl),
            // From the Equipo button the mic starts off: Bruno often opens it
            // only to look. «Escuchar» on a notice keeps it hands-free.
            startMuted: !announceNotices,
            // Talking over the reply cuts it (Android: echo-cancelled mic).
            bargeIn: !kIsWeb && defaultTargetPlatform == TargetPlatform.android,
          )..dropMode = 'equipo',
        ),
      ));
    } finally {
      _voiceModeOpen = false;
    }
    if (mounted) {
      unawaited(_chatController.refreshSessions());
    }
  }

  /// Voice mode lives on Bridges that have it (today the Mac): use the active
  /// one if it answers /voice/roles, otherwise the first saved Bridge that does.
  Future<ApiClient> _voiceModeApi() async {
    final active = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    final candidates = <String>[
      active,
      for (final profile in _serverProfiles)
        if (_normalizeUrl(profile.baseUrl) != _normalizeUrl(active)) profile.baseUrl,
    ];
    for (final url in candidates) {
      final api = ApiClient(baseUrl: url);
      try {
        final roles =
            await api.listVoiceRoles().timeout(const Duration(seconds: 3));
        if (roles.isNotEmpty) {
          // Android Auto calls and the car screen use this same Bridge.
          unawaited(CarCall.rememberBridge(url));
          return api;
        }
      } catch (_) {
        // This Bridge has no voice mode (or is offline): try the next one.
      }
    }
    return ApiClient(baseUrl: active);
  }

  Future<void> _openObjectiveTeam() async {
    final client = ObjectiveTeamClient(_activeServer?.baseUrl ?? widget.initialApiBaseUrl);
    try {
      await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => ObjectiveTeamScreen(
        client: client, onOpenChat: (id) => _chatController.selectSession(id),
        onRequestAttention: (project, message) async {
          final matches = _chatController.workspaces.where((w) => w.name == project && !isTeamWorkspace(w.path)).toList();
          if (matches.length != 1) throw StateError('No se pudo identificar un único proyecto');
          final previous = _chatController.currentSession?.id;
          await _chatController.createNewSession(workspacePath: matches.single.path, title: 'Atender ejecución · $project');
          final session = _chatController.currentSession;
          if (session == null || session.id == previous || session.workspacePath != matches.single.path || _chatController.errorText != null) {
            throw StateError('No se pudo crear la consulta');
          }
          await _pinWorkspaceToSidebar(matches.single);
          // Existing outbox handles submission and uncertain responses; never retry here.
          final saved = await _chatController.sendMessage(message, sessionIdOverride: session.id, workspacePathOverride: session.workspacePath);
          if (!saved) throw StateError('El pedido no se pudo guardar para envío');
          if (mounted) {
            ScaffoldMessenger.of(context).showSnackBar(const SnackBar(duration: Duration(seconds: 8), content: Text('Pedido guardado para envío. Consultá el envío y la respuesta en este chat. La alerta seguirá hasta resolver el impedimento.')));
          }
        })));
    } finally { client.close(); }
  }

  Future<void> _openDeployments([Workspace? workspace]) async {
    final client = WorkClient(_activeServer?.baseUrl ?? widget.initialApiBaseUrl);
    try {
      await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => DeploymentsScreen(
        client: client, workspacePath: workspace?.path, projectName: workspace?.name)));
    } finally {
      client.close();
    }
  }

  Future<void> _openProjectNotifications(Workspace workspace) async {
    final sessions = _chatController.sessions.where((s) => s.workspacePath == workspace.path);
    final selected = _chatController.currentSession;
    final sessionId = selected?.workspacePath == workspace.path ? selected?.id
        : sessions.isEmpty ? null : sessions.first.id;
    await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => NotificationSettingsScreen(
      server: _activeServer?.baseUrl ?? widget.initialApiBaseUrl,
      service: widget.notificationService, sessionId: sessionId, projectName: workspace.name)));
  }

  Future<void> _openWork([Workspace? workspace]) async {
    await Navigator.of(context).push(MaterialPageRoute<void>(builder:(_)=>WorkScreen(
      baseUrl:_activeServer?.baseUrl ?? widget.initialApiBaseUrl,
      workspacePath:workspace?.path,
      projectName:workspace?.name,
      onOpenChat:(id)=>_chatController.selectSession(id),
    )));
  }

  Future<void> _handleAppBarOverflowAction(_AppBarOverflowAction action) async {
    switch (action) {
      case _AppBarOverflowAction.objectiveTeam:
        await _openObjectiveTeam();
        return;
      case _AppBarOverflowAction.deployments:
        await _openDeployments();
        return;
      case _AppBarOverflowAction.notifications:
        await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => NotificationSettingsScreen(
          server: _activeServer?.baseUrl ?? widget.initialApiBaseUrl, service: widget.notificationService)));
        return;

      case _AppBarOverflowAction.work:
        await _openWork();
        break;
      case _AppBarOverflowAction.apps:
        await _openInstallableAppsSheet();
        return;
      case _AppBarOverflowAction.secrets:
        await _openProjectSecretsSheet();
        return;
      case _AppBarOverflowAction.conversationContext:
        await _openConversationContextSheet();
        return;
      case _AppBarOverflowAction.summaryView:
        if (_chatBodyView != _ChatBodyView.conversation) {
          _setChatBodyView(_ChatBodyView.conversation);
          return;
        }
        final currentSession = _chatController.currentSession;
        if (currentSession == null) {
          return;
        }
        final hasSummaryMessages = _summaryMessageCountForCurrentSession() > 0;
        final hasTurnSummaries = _turnSummaryCountForCurrentSession() > 0;
        if (!hasSummaryMessages &&
            !hasTurnSummaries &&
            !currentSession.turnSummariesEnabled) {
          return;
        }
        _setChatBodyView(_preferredSummaryView());
        return;
      case _AppBarOverflowAction.codexTools:
        await _openCodexToolsSheet();
        return;
      case _AppBarOverflowAction.saveCurrentAgent:
        await _openSaveCurrentAgentProfile();
        return;
      case _AppBarOverflowAction.replyMode:
        await _openReplyModePicker();
        return;
      case _AppBarOverflowAction.operations:
        await _openOperations();
        return;
      case _AppBarOverflowAction.relevo:
        await Navigator.of(context).push<void>(
          MaterialPageRoute<void>(
            builder: (context) => RelevoScreen(client: _chatController.apiClient),
          ),
        );
        return;
      case _AppBarOverflowAction.servers:
        await _openServerManager();
        return;
      case _AppBarOverflowAction.newProject:
        await _openNewProjectFactory();
        return;
      case _AppBarOverflowAction.projectHistory:
        await _openProjectFactoryHistory();
        return;
      case _AppBarOverflowAction.newChat:
        await _openWorkspacePicker();
        return;
      case _AppBarOverflowAction.agentStudio:
        await _openAgentStudio();
        return;
    }
  }

  Future<void> _openOperations() async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (context) => OperationsScreen(
          bridgeBaseUrl: _activeServer?.baseUrl ?? widget.initialApiBaseUrl,
        ),
      ),
    );
  }

  Future<void> _openProjectSecretsSheet() async {
    final session = _chatController.currentSession;
    if (session == null || session.workspacePath.trim().isEmpty) return;
    final activeBaseUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => ProjectSecretsSheet(
        apiClient: ApiClient(baseUrl: activeBaseUrl),
        workspacePath: session.workspacePath,
        workspaceName: session.workspaceName,
      ),
    );
  }

  int _codexSelectionCount(CodexRunOptions options) {
    var count = 0;
    if (options.profile?.trim().isNotEmpty ?? false) {
      count += 1;
    }
    if (options.searchEnabled) {
      count += 1;
    }
    count += options.skillIds.length;
    count += options.mcpServerIds.length;
    if (options.configOverrides.isNotEmpty) {
      count += 1;
    }
    return count;
  }

  Future<void> _openCodexToolsSheet() async {
    await _refreshCodexTooling(showLoading: true);
    if (!mounted) {
      return;
    }

    final currentDraft = _currentComposerDraft();
    final currentSession = _chatController.currentSession;
    final result = await showModalBottomSheet<CodexRunOptions>(
      context: context,
      isScrollControlled: true,
      backgroundColor: const Color(0xFF191B1F),
      builder: (context) => _CodexToolsSheet(
        initialOptions: currentDraft.codexRunOptions,
        tooling: _activeCodexTooling,
        errorText: _codexToolingErrorText,
        loading: _isLoadingCodexTooling,
        agentProfileId: currentSession?.agentProfileId,
        agentProfileName: currentSession?.agentProfileName,
        onInstallApp: _installCodexMcpApp,
        onOpenApp: _openMcpAppHost,
      ),
    );
    if (result == null) {
      return;
    }

    _updateCurrentComposerDraft(
      _ComposerDraft(
        text: currentDraft.text,
        attachments: currentDraft.attachments,
        codexRunOptions: result,
      ),
    );
  }

  Future<void> _openConversationContextSheet() async {
    final session = _chatController.currentSession;
    final product = session?.conversationProduct;
    if (session == null || product == null) {
      return;
    }
    await showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (context) {
        final maxSheetHeight = MediaQuery.sizeOf(context).height * 0.72;

        Widget buildSection(String label, String? value) {
          final trimmed = value?.trim();
          if (trimmed == null || trimmed.isEmpty) {
            return const SizedBox.shrink();
          }
          return Padding(
            padding: const EdgeInsets.only(bottom: 14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(
                  label,
                  style: Theme.of(context).textTheme.labelLarge?.copyWith(
                        color: const Color(0xFF939BAD),
                        fontWeight: FontWeight.w700,
                      ),
                ),
                const SizedBox(height: 4),
                Text(
                  trimmed,
                  style: const TextStyle(color: Colors.white, height: 1.35),
                ),
              ],
            ),
          );
        }

        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 20),
            child: ConstrainedBox(
              constraints: BoxConstraints(maxHeight: maxSheetHeight),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    session.title,
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    product.statusLine,
                    style: const TextStyle(
                      color: Color(0xFF55D6BE),
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 16),
                  Flexible(
                    child: SingleChildScrollView(
                      key: const ValueKey<String>(
                        'conversation-context-scroll-view',
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: <Widget>[
                          buildSection('Summary', product.description),
                          buildSection('Latest update', product.latestUpdate),
                          buildSection('Current focus', product.currentFocus),
                          buildSection('Next step', product.nextStep),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  ChatController _buildController(String baseUrl) {
    final client = ApiClient(baseUrl: baseUrl);
    return ChatController(
      apiClient: client,
      outbox: MessageOutbox.forServer(client),
      negotiateOutbox: true,
      notificationService: widget.notificationService,
    );
  }

  String _resolveVoiceStatusText() {
    if (!(_activeServerCapabilities?.supportsAudioInput ?? true)) {
      return 'This server does not currently accept audio input.';
    }

    final health = _activeServerHealth;
    if (health == null) {
      return 'Audio status unavailable.';
    }

    if (health.audioTranscriptionReady) {
      return 'Audio transcription ready via ${health.audioTranscriptionResolvedBackend}.';
    }

    return health.audioTranscriptionDetail ??
        'Audio transcription is not available on this server.';
  }

  bool _resolvedAudioInputEnabled() {
    final capabilities = _activeServerCapabilities;
    if (capabilities != null && !capabilities.supportsAudioInput) {
      return false;
    }
    return _activeServerHealth?.audioTranscriptionReady ?? true;
  }

  bool _resolvedFileAttachmentsEnabled() {
    final capabilities = _activeServerCapabilities;
    if (capabilities == null) {
      return true;
    }
    return capabilities.supportsAttachmentBatch ||
        capabilities.supportsDocumentInput;
  }

  _ComposerDraft _currentComposerDraft() {
    return _sessionDrafts[_draftKeyForSelectedSession()] ??
        const _ComposerDraft();
  }

  ValueChanged<_ComposerDraft> _draftUpdaterForCurrentSession({bool onlyIfUnchanged = false}) {
    final key = _draftKeyForSelectedSession();
    final original = _currentComposerDraft();
    return (draft) {
      if (!mounted) return;
      final current = _sessionDrafts[key] ?? const _ComposerDraft();
      if (onlyIfUnchanged && (current.text != original.text ||
          !_sameDraftAttachments(current.attachments, original.attachments) ||
          !_sameCodexRunOptions(current.codexRunOptions, original.codexRunOptions))) {
        return;
      }
      setState(() {
        if (draft.isEmpty) { _sessionDrafts.remove(key); }
        else { _sessionDrafts[key] = draft; }
      });
    };
  }

  void _updateCurrentComposerDraft(_ComposerDraft draft) {
    final key = _draftKeyForSelectedSession();
    final previous = _sessionDrafts[key];
    final isUnchanged = previous?.text == draft.text &&
        _sameCodexRunOptions(
          previous?.codexRunOptions ?? const CodexRunOptions(),
          draft.codexRunOptions,
        ) &&
        _sameDraftAttachments(
          previous?.attachments ?? const <_PendingAttachmentDraft>[],
          draft.attachments,
        );
    if (isUnchanged) {
      return;
    }
    setState(() {
      if (draft.isEmpty) {
        _sessionDrafts.remove(key);
      } else {
        _sessionDrafts[key] = draft;
      }
    });
  }

  String _draftKeyForSelectedSession() {
    final sessionId = _chatController.selectedSessionId;
    if (sessionId != null && sessionId.isNotEmpty) {
      return 'session::$sessionId';
    }
    final serverBaseUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    final workspacePath = _chatController.currentSession?.workspacePath ?? '';
    return 'draft::$serverBaseUrl::$workspacePath';
  }

  bool _sameDraftAttachments(
    List<_PendingAttachmentDraft> left,
    List<_PendingAttachmentDraft> right,
  ) {
    if (identical(left, right)) {
      return true;
    }
    if (left.length != right.length) {
      return false;
    }
    for (var index = 0; index < left.length; index += 1) {
      if (left[index].identityKey != right[index].identityKey) {
        return false;
      }
    }
    return true;
  }

  bool _sameCodexRunOptions(CodexRunOptions left, CodexRunOptions right) {
    if (left.profile != right.profile ||
        left.searchEnabled != right.searchEnabled ||
        left.skillIds.length != right.skillIds.length ||
        left.mcpServerIds.length != right.mcpServerIds.length ||
        left.configOverrides.length != right.configOverrides.length) {
      return false;
    }
    for (var index = 0; index < left.skillIds.length; index += 1) {
      if (left.skillIds[index] != right.skillIds[index]) {
        return false;
      }
    }
    for (var index = 0; index < left.mcpServerIds.length; index += 1) {
      if (left.mcpServerIds[index] != right.mcpServerIds[index]) {
        return false;
      }
    }
    for (var index = 0; index < left.configOverrides.length; index += 1) {
      if (left.configOverrides[index] != right.configOverrides[index]) {
        return false;
      }
    }
    return true;
  }

  List<Widget> _buildSessionGroups({required bool archivedOnly}) {
    final groupedSessions = <String, List<ChatSessionSummary>>{};
    final sessionGroups = <Widget>[];

    for (final session in _chatController.sessions) {
      if (isTeamWorkspace(session.workspacePath)) continue;
      groupedSessions
          .putIfAbsent(session.workspacePath, () => <ChatSessionSummary>[])
          .add(session);
    }

    final visibleWorkspaces = _sidebarWorkspaces.where((w) => !isTeamWorkspace(w.path)).toList();
    final visibleWorkspacePaths =
        visibleWorkspaces.map((workspace) => workspace.path).toSet();
    final knownWorkspacesByPath = <String, Workspace>{
      for (final workspace in _chatController.workspaces)
        workspace.path: workspace,
    };
    for (final workspacePath in groupedSessions.keys) {
      if (visibleWorkspacePaths.contains(workspacePath)) {
        continue;
      }
      visibleWorkspacePaths.add(workspacePath);
      visibleWorkspaces.add(
        knownWorkspacesByPath[workspacePath] ??
            Workspace(
              name: _fallbackWorkspaceName(workspacePath),
              path: workspacePath,
            ),
      );
    }

    // Flota: los proyectos con chats en otros equipos (Mac, Batata, Lenovo)
    // también se listan, con sus chats adentro y el equipo donde corren.
    final fleet = _fleetOverview;
    final remoteByProject = fleet == null || archivedOnly
        ? const <String, List<FleetSession>>{}
        : fleet.sessionsElsewhereByProject(query: _sessionSearch);
    if (remoteByProject.isNotEmpty) {
      final visibleKeys =
          visibleWorkspaces.map((w) => fleetProjectKey(w.path)).toSet();
      final knownByKey = <String, Workspace>{
        for (final w in _chatController.workspaces) fleetProjectKey(w.path): w,
      };
      for (final entry in remoteByProject.entries) {
        if (!visibleKeys.add(entry.key)) continue;
        final first = entry.value.first;
        visibleWorkspaces.add(knownByKey[entry.key] ??
            Workspace(
              name: first.workspaceName.isNotEmpty
                  ? first.workspaceName
                  : entry.key,
              path: (first.workspacePath ?? '').isNotEmpty
                  ? first.workspacePath!
                  : entry.key,
            ));
      }
      // Lo más reciente primero, mezclando equipos.
      DateTime latestFor(Workspace w) {
        DateTime best = DateTime(0);
        for (final sess in groupedSessions[w.path] ?? const <ChatSessionSummary>[]) {
          final t = sess.latestActivityAt;
          if (t.isAfter(best)) best = t;
        }
        for (final r in remoteByProject[fleetProjectKey(w.path)] ?? const <FleetSession>[]) {
          final t = r.latestActivityAt;
          if (t.isAfter(best)) best = t;
        }
        return best;
      }
      final pinnedPaths = _sidebarWorkspaces.map((w) => w.path).toSet();
      final pinned = visibleWorkspaces.where((w) => pinnedPaths.contains(w.path)).toList();
      final rest = visibleWorkspaces.where((w) => !pinnedPaths.contains(w.path)).toList()
        ..sort((a, b) => latestFor(b).compareTo(latestFor(a)));
      visibleWorkspaces
        ..clear()
        ..addAll(pinned)
        ..addAll(rest);
    }

    for (final workspace in visibleWorkspaces) {
      final sessions =
          groupedSessions[workspace.path] ?? <ChatSessionSummary>[];
      final visibleSessions = sessions
          .where(
            (session) =>
                archivedOnly ? session.isArchived : !session.isArchived,
          )
          .toList(growable: false)
        ..sort(_compareSessionSummariesByRecentActivity);
      final remoteSessions =
          remoteByProject[fleetProjectKey(workspace.path)] ?? const <FleetSession>[];
      // Chats de este equipo y de los otros equipos intercalados en una sola
      // lista: lo último que se escribió va arriba, sin importar el equipo.
      final mergedEntries = mergeProjectChatEntries(visibleSessions, remoteSessions);
      final displayedSessionCount = _visibleSessionCountForGroup(
        workspace.path,
        archivedOnly: archivedOnly,
        sessionIds: [for (final e in mergedEntries) e.id],
      );
      final displayedEntries =
          mergedEntries.take(displayedSessionCount).toList(growable: false);
      final hiddenSessionCount = math.max(
        0,
        mergedEntries.length - displayedEntries.length,
      );
      if ((archivedOnly || _sessionSearch.trim().isNotEmpty) &&
          visibleSessions.isEmpty &&
          remoteSessions.isEmpty) {
        continue;
      }
      final projectHostLabels = fleet == null || archivedOnly
          ? const <String>[]
          : fleet.projectHostLabels(fleetProjectKey(workspace.path),
              hasLocalChats: visibleSessions.isNotEmpty);
      final totalChatCount = visibleSessions.length + remoteSessions.length;
      final hasSelected = visibleSessions.any(
        (session) => session.id == _chatController.selectedSessionId,
      );
      final activeJobCount = visibleSessions.fold(
        0,
        (total, session) =>
            total + _chatController.activeJobCountForSession(session.id),
      );
      final activeChatCount = visibleSessions
          .where(
            (session) =>
                _chatController.activeJobCountForSession(session.id) > 0,
          )
          .length;
      final outgoingUploadCount = visibleSessions.fold(
        0,
        (total, session) =>
            total +
            (_chatController
                    .outgoingUploadSummaryForSession(session.id)
                    ?.totalCount ??
                0),
      );
      final outgoingChatCount = visibleSessions
          .where(
            (session) =>
                _chatController.outgoingUploadSummaryForSession(session.id) !=
                null,
          )
          .length;
      final hasBackgroundActivity =
          activeJobCount > 0 || outgoingUploadCount > 0;
      final unreadChatsCount = visibleSessions
          .where((session) => _unreadCountForSession(session) > 0)
          .length;
      final projectCardColor =
          hasSelected ? const Color(0xFF202227) : const Color(0xFF1A1C20);
      final projectBorderColor = activeJobCount > 0
          ? const Color(0x44FFC857)
          : outgoingUploadCount > 0
              ? const Color(0x333F5EF7)
              : unreadChatsCount > 0
                  ? const Color(0x3355D6BE)
                  : const Color(0xFF2C2F36);

      sessionGroups.add(
        Container(
          margin: const EdgeInsets.fromLTRB(10, 6, 10, 6),
          decoration: BoxDecoration(
            color: projectCardColor,
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: projectBorderColor),
          ),
          child: Material(
            type: MaterialType.transparency,
            child: Theme(
              data: Theme.of(
                context,
              ).copyWith(dividerColor: Colors.transparent),
              child: ExpansionTile(
                // While searching, every project with matches opens so the
                // results are visible without extra taps.
                key: PageStorageKey<String>(
                    'workspace-${workspace.path}${_sessionSearch.trim().isEmpty ? '' : '-search'}'),
                initiallyExpanded:
                    hasSelected || _sessionSearch.trim().isNotEmpty,
                tilePadding: const EdgeInsets.only(left: 12, right: 6),
                childrenPadding: const EdgeInsets.only(bottom: 10),
                iconColor: const Color(0xFFA6ADBC),
                collapsedIconColor: const Color(0xFFA6ADBC),
                title: Row(
                  children: <Widget>[
                    Container(
                      width: 30,
                      height: 30,
                      decoration: BoxDecoration(
                        color: activeJobCount > 0
                            ? const Color(0x33FFC857)
                            : outgoingUploadCount > 0
                                ? const Color(0x223F5EF7)
                                : const Color(0xFF25282D),
                        borderRadius: BorderRadius.circular(9),
                      ),
                      alignment: Alignment.center,
                      child: Icon(
                        Icons.folder_rounded,
                        size: 18,
                        color: activeJobCount > 0
                            ? const Color(0xFFFFC857)
                            : outgoingUploadCount > 0
                                ? const Color(0xFF8CA8FF)
                                : unreadChatsCount > 0
                                    ? const Color(0xFF55D6BE)
                                    : const Color(0xFFA6ADBC),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: <Widget>[
                          Text(
                            workspace.name,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              color: activeJobCount > 0
                                  ? const Color(0xFFFFC857)
                                  : outgoingUploadCount > 0
                                      ? const Color(0xFFDCE5FF)
                                      : unreadChatsCount > 0
                                          ? const Color(0xFF55D6BE)
                                          : const Color(0xFFE7EEF9),
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          const SizedBox(height: 2),
                          // The full path is long and rarely useful at a
                          // glance: keep it in a tooltip, show the count.
                          Tooltip(
                            message: workspace.path,
                            child: Text(
                              archivedOnly
                                  ? '${visibleSessions.length} archivado${visibleSessions.length == 1 ? '' : 's'}'
                                  : '$totalChatCount chat${totalChatCount == 1 ? '' : 's'}',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                color: Color(0xFF939BAD),
                                fontSize: 12,
                              ),
                            ),
                          ),
                          if (projectHostLabels.isNotEmpty) ...[
                            const SizedBox(height: 4),
                            FleetProjectHosts(
                              key: ValueKey('project-hosts-${workspace.path}'),
                              overview: fleet!,
                              labels: projectHostLabels,
                            ),
                          ],
                          if (hasBackgroundActivity) ...[
                            const SizedBox(height: 6),
                            _ProjectStatusPill(
                              active: hasBackgroundActivity,
                              label: _formatProjectActivityLabel(
                                activeJobCount: activeJobCount,
                                activeChatCount: activeChatCount,
                                outgoingUploadCount: outgoingUploadCount,
                                outgoingChatCount: outgoingChatCount,
                              ),
                            ),
                          ],
                        ],
                      ),
                    ),
                    if (hasBackgroundActivity)
                      Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: Text(
                          (activeJobCount + outgoingUploadCount).toString(),
                          style: TextStyle(
                            color: activeJobCount > 0
                                ? const Color(0xFFFFC857)
                                : const Color(0xFF8CA8FF),
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                    if (unreadChatsCount > 0)
                      Container(
                        margin: const EdgeInsets.only(right: 4),
                        padding: const EdgeInsets.symmetric(
                          horizontal: 6,
                          vertical: 1,
                        ),
                        decoration: BoxDecoration(
                          color: const Color(0xFF55D6BE),
                          borderRadius: BorderRadius.circular(999),
                        ),
                        child: Text(
                          unreadChatsCount.toString(),
                          style: const TextStyle(
                            color: Color(0xFF0E0F11),
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                    PopupMenuButton<_PinnedWorkspaceAction>(
                      tooltip: 'Project actions for ${workspace.name}',
                      icon: const Icon(Icons.more_horiz_rounded),
                      onSelected: (_PinnedWorkspaceAction action) async {
                        switch (action) {
                          case _PinnedWorkspaceAction.deployments:
                            _closeSidebarIfDrawer(context);
                            await _openDeployments(workspace);
                            return;
                          case _PinnedWorkspaceAction.notifications:
                            _closeSidebarIfDrawer(context);
                            await _openProjectNotifications(workspace);
                            return;
                          case _PinnedWorkspaceAction.backlog:
                            _closeSidebarIfDrawer(context);
                            await _openWork(workspace);
                            return;
                          case _PinnedWorkspaceAction.newChat:
                            _closeSidebarIfDrawer(context);
                            await _createNewChatForWorkspace(workspace);
                            return;
                          case _PinnedWorkspaceAction.remove:
                            await _removeWorkspaceFromSidebar(workspace);
                            return;
                        }
                      },
                      itemBuilder: (context) =>
                          <PopupMenuEntry<_PinnedWorkspaceAction>>[
                        PopupMenuItem<_PinnedWorkspaceAction>(
                          value: _PinnedWorkspaceAction.newChat,
                          child: Text('New chat in ${workspace.name}'),
                        ),
                        const PopupMenuItem<_PinnedWorkspaceAction>(
                          value: _PinnedWorkspaceAction.deployments,
                          child: Text('Deploys · Dev / QA / Pro'),
                        ),
                        const PopupMenuItem<_PinnedWorkspaceAction>(
                          value: _PinnedWorkspaceAction.notifications,
                          child: Text('Notificaciones del proyecto'),
                        ),
                        const PopupMenuItem<_PinnedWorkspaceAction>(
                          value: _PinnedWorkspaceAction.backlog,
                          child: Text('Backlog del proyecto'),
                        ),
                        const PopupMenuItem<_PinnedWorkspaceAction>(
                          value: _PinnedWorkspaceAction.remove,
                          child: Text('Unpin project'),
                        ),
                      ],
                    ),
                  ],
                ),
                children: <Widget>[
                  Padding(padding: const EdgeInsets.symmetric(horizontal: 12), child: Wrap(spacing: 8, children: [
                    TextButton.icon(onPressed: () async {
                      _closeSidebarIfDrawer(context);
                      await _openDeployments(workspace);
                    }, icon: const Icon(Icons.cloud_outlined, size: 18), label: const Text('Deploys')),
                    TextButton.icon(onPressed: () async {
                      _closeSidebarIfDrawer(context);
                      await _openProjectNotifications(workspace);
                    }, icon: const Icon(Icons.notifications_outlined, size: 18), label: const Text('Notificaciones')),
                    TextButton.icon(onPressed: () async {
                      _closeSidebarIfDrawer(context);
                      await _openWork(workspace);
                    }, icon: const Icon(Icons.playlist_play_rounded, size: 18), label: const Text('Backlog')),
                  ])),
                  ...visibleSessions.isEmpty && remoteSessions.isEmpty
                    ? <Widget>[
                        Padding(
                          padding: EdgeInsets.fromLTRB(24, 0, 24, 16),
                          child: Align(
                            alignment: Alignment.centerLeft,
                            child: Text(
                              archivedOnly
                                  ? 'No archived chats in this project'
                                  : 'No active chats in this project',
                              style: const TextStyle(color: Color(0xFF939BAD)),
                            ),
                          ),
                        ),
                      ]
                    : <Widget>[
                        ...displayedEntries.map(
                          (entry) => entry.remote != null
                              ? Padding(
                                  padding: const EdgeInsets.only(left: 10, right: 10),
                                  child: FleetSessionTile(
                                    session: entry.remote!,
                                    hostColor: _fleetHostColorFor(entry.remote!.host),
                                    selected: entry.remote!.id ==
                                        _chatController.selectedSessionId,
                                    onTap: () {
                                      _closeSidebarIfDrawer(context);
                                      unawaited(_openFleetSession(entry.remote!));
                                    },
                                  ),
                                )
                              : Builder(builder: (context) {
                          final session = entry.local!;
                          return Padding(
                            padding: const EdgeInsets.only(left: 10, right: 10),
                            child: _SessionTile(
                              activeJobSummary: _chatController
                                  .activeJobSummaryForSession(session.id),
                              outgoingUploadSummary: _chatController
                                  .outgoingUploadSummaryForSession(session.id),
                              session: session,
                              unreadCount: _unreadCountForSession(session),
                              selected: session.id ==
                                  _chatController.selectedSessionId,
                              hostLabel: fleet != null &&
                                      fleet.selfLabel.isNotEmpty &&
                                      remoteSessions.isNotEmpty
                                  ? fleet.selfLabel
                                  : null,
                              onTap: () async {
                                _closeSidebarIfDrawer(context);
                                await _chatController.selectSession(session.id);
                              },
                              onRename: () async {
                                _closeSidebarIfDrawer(context);
                                await _openRenameChatSheet(session);
                              },
                              onArchiveToggle: () async {
                                await _chatController.setSessionArchived(
                                  session.id,
                                  archived: !archivedOnly,
                                );
                              },
                            ),
                          );
                        }),
                        ),
                        if (hiddenSessionCount > 0)
                          Padding(
                            padding: const EdgeInsets.fromLTRB(10, 8, 10, 0),
                            child: OutlinedButton.icon(
                              onPressed: () {
                                _showMoreSessionsForGroup(
                                  workspace.path,
                                  archivedOnly: archivedOnly,
                                );
                              },
                              icon: const Icon(Icons.expand_more_rounded),
                              label: Text(
                                'Show ${math.min(_sessionGroupPageSize, hiddenSessionCount)} more',
                              ),
                            ),
                          ),
                      ],
                ],
              ),
            ),
          ),
        ),
      );
    }

    if (_chatController.hasMoreSessions) {
      sessionGroups.add(Padding(
        padding: const EdgeInsets.all(16),
        child: OutlinedButton.icon(
          key: const ValueKey('load-more-sessions'),
          onPressed: _chatController.isLoadingSessionList
              ? null : _chatController.loadMoreSessions,
          icon: const Icon(Icons.expand_more),
          label: const Text('Load older chats'),
        ),
      ));
    }
    return sessionGroups;
  }

  int _visibleSessionCountForGroup(
    String workspacePath, {
    required bool archivedOnly,
    required List<String> sessionIds,
  }) {
    final groupKey = _sessionGroupKey(
      workspacePath,
      archivedOnly: archivedOnly,
    );
    var limit = _visibleSessionLimitsByGroup[groupKey] ?? _sessionGroupPageSize;
    final selectedSessionId = _chatController.selectedSessionId;
    if (selectedSessionId != null) {
      final selectedIndex = sessionIds.indexOf(selectedSessionId);
      if (selectedIndex >= limit) {
        limit = selectedIndex + 1;
      }
    }
    return math.min(limit, sessionIds.length);
  }

  void _showMoreSessionsForGroup(
    String workspacePath, {
    required bool archivedOnly,
  }) {
    final groupKey = _sessionGroupKey(
      workspacePath,
      archivedOnly: archivedOnly,
    );
    final currentLimit =
        _visibleSessionLimitsByGroup[groupKey] ?? _sessionGroupPageSize;
    setState(() {
      _visibleSessionLimitsByGroup[groupKey] =
          currentLimit + _sessionGroupPageSize;
    });
  }

  String _sessionGroupKey(String workspacePath, {required bool archivedOnly}) {
    return '${archivedOnly ? 'archived' : 'active'}::$workspacePath';
  }

  int _compareSessionSummariesByRecentActivity(
    ChatSessionSummary left,
    ChatSessionSummary right,
  ) {
    final latestComparison = right.latestActivityAt.compareTo(
      left.latestActivityAt,
    );
    if (latestComparison != 0) {
      return latestComparison;
    }
    final createdComparison = right.createdAt.compareTo(left.createdAt);
    if (createdComparison != 0) {
      return createdComparison;
    }
    return right.id.compareTo(left.id);
  }

  String _fallbackWorkspaceName(String workspacePath) {
    final trimmed = workspacePath.trim();
    if (trimmed.isEmpty) {
      return 'Unknown project';
    }
    final parts = trimmed.split('/').where((part) => part.isNotEmpty).toList();
    if (parts.isEmpty) {
      return trimmed;
    }
    return parts.last;
  }

  String _projectFactoryLookupKey(String value) {
    return value.trim().toLowerCase().replaceAll(RegExp(r'\s+'), ' ');
  }

  String _projectFactorySlugKey(String value) {
    return value
        .trim()
        .toLowerCase()
        .replaceAll(RegExp(r'[^a-z0-9]+'), '-')
        .replaceAll(RegExp(r'^-+|-+$'), '');
  }

  void _handleChatControllerChanged() {
    _markCurrentSessionAsRead();
    final currentSessionId = _chatController.selectedSessionId;
    final currentMessages = _chatController.currentSession?.messages;
    final newestMessageId = currentMessages == null || currentMessages.isEmpty
        ? null
        : currentMessages.last.id;
    final sessionChanged = currentSessionId != _lastObservedSessionId;
    final firstRealMessageLoad = !sessionChanged &&
        currentSessionId != null &&
        newestMessageId != null &&
        _lastObservedNewestMessageId == null;
    if (sessionChanged) {
      _notificationMessageId = null;
      _notificationSessionId = null;
      _lastObservedSessionId = currentSessionId;
      _lastObservedNewestMessageId = newestMessageId;
      final currentSession = _chatController.currentSession;
      if (currentSession != null) {
        _replyPlaybackService.seedSession(currentSession);
      }
      if (_isUpdatingFilteredMessagesView ||
          _filteredMessagesViewErrorText != null) {
        setState(() {
          _isUpdatingFilteredMessagesView = false;
          _filteredMessagesViewErrorText = null;
          _chatBodyView = _ChatBodyView.conversation;
        });
      } else if (_chatBodyView != _ChatBodyView.conversation) {
        setState(() {
          _chatBodyView = _ChatBodyView.conversation;
        });
      }
      _updateStickToBottom(true);
    } else if (newestMessageId != _lastObservedNewestMessageId) {
      _lastObservedNewestMessageId = newestMessageId;
    }

    final currentSession = _chatController.currentSession;
    if (currentSession != null) {
      unawaited(_hydrateProjectFactoryIntakeForSession(currentSession));
    }

    if (_stickToBottom) {
      _scrollToBottom(jumpToBottom: sessionChanged || firstRealMessageLoad);
    }

    unawaited(
      _replyPlaybackService.maybeSpeakLatestAssistantReply(
        enabled: _audioRepliesEnabled,
        session: _chatController.currentSession,
      ),
    );
  }

  int _unreadCountForSession(ChatSessionSummary session) {
    if (session.id == _chatController.selectedSessionId ||
        session.hasPendingMessages) {
      return 0;
    }

    final lastReadAt = _sessionReadMarkers[session.id];
    if (lastReadAt == null) {
      return 0;
    }

    return session.updatedAt.isAfter(lastReadAt) ? 1 : 0;
  }

  int _totalUnreadChatsCount() {
    final sidebarPaths =
        _sidebarWorkspaces.map((workspace) => workspace.path).toSet();
    return _chatController.sessions
        .where((session) => sidebarPaths.contains(session.workspacePath))
        .where((session) => _unreadCountForSession(session) > 0)
        .length;
  }

  int _totalActivePinnedProjectsCount() {
    return _sidebarWorkspaces
        .where(
          (workspace) => _activeOperationCountForWorkspace(workspace.path) > 0,
        )
        .length;
  }

  int _totalActivePinnedJobsCount() {
    return _sidebarWorkspaces.fold(
      0,
      (total, workspace) =>
          total + _activeOperationCountForWorkspace(workspace.path),
    );
  }

  int _activeOperationCountForWorkspace(String workspacePath) {
    return _chatController.sessions
        .where((session) => session.workspacePath == workspacePath)
        .fold(
          0,
          (total, session) =>
              total +
              _chatController.activeJobCountForSession(session.id) +
              (_chatController
                      .outgoingUploadSummaryForSession(session.id)
                      ?.totalCount ??
                  0),
        );
  }

  Future<void> _markCurrentSessionAsRead() async {
    final currentSession = _chatController.currentSession;
    if (currentSession == null || !_appResumed) return;
    final server = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    final project = '$server:${currentSession.workspacePath}';
    _notificationNavigation?.setVisibleChat(server, currentSession.id);
    final wholeProject = project != _lastReadProject;
    _lastReadProject = project;
    // Also clears OS notifications when the read timestamp is unchanged.
    unawaited(_notificationNavigation?.readChat(server, currentSession.id,
        currentSession.workspacePath, wholeProject: wholeProject));

    final lastReadAt = _sessionReadMarkers[currentSession.id];
    if (lastReadAt != null && !currentSession.updatedAt.isAfter(lastReadAt)) {
      return;
    }

    final updatedMarkers = <String, DateTime>{
      ..._sessionReadMarkers,
      currentSession.id: currentSession.updatedAt,
    };
    setState(() {
      _sessionReadMarkers = updatedMarkers;
    });

    final activeBaseUrl = _activeServer?.baseUrl ?? widget.initialApiBaseUrl;
    await _serverProfileStore.saveSessionReadMarkers(
      activeBaseUrl,
      updatedMarkers,
    );
  }

  bool _handleScrollNotification(ScrollNotification notification) {
    if (notification.metrics.axis != Axis.vertical) {
      return false;
    }
    if (notification is ScrollUpdateNotification ||
        notification is ScrollEndNotification ||
        notification is UserScrollNotification) {
      _updateStickToBottom(_isNearBottom(notification.metrics));
      if (_isNearTop(notification.metrics)) {
        unawaited(_loadOlderMessagesFromTop());
      }
    }
    return false;
  }

  bool _isNearBottom(ScrollMetrics metrics) {
    return metrics.extentAfter < 72;
  }

  bool _isNearTop(ScrollMetrics metrics) {
    return metrics.extentBefore < 96;
  }

  bool get _shouldShowOlderMessagesRow {
    return _chatBodyView == _ChatBodyView.conversation &&
        (_chatController.hasOlderMessages ||
            _chatController.isLoadingOlderMessages ||
            _chatController.olderMessagesError != null);
  }

  Future<void> _loadOlderMessagesFromTop() async {
    if (!_shouldShowOlderMessagesRow ||
        _chatController.isLoadingOlderMessages ||
        !_scrollController.hasClients) {
      return;
    }
    final beforeMaxExtent = _scrollController.position.maxScrollExtent;
    final beforeOffset = _scrollController.offset;
    final loaded = await _chatController.loadOlderMessages();
    if (!loaded || !mounted) {
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scrollController.hasClients) {
        return;
      }
      final delta =
          _scrollController.position.maxScrollExtent - beforeMaxExtent;
      _scrollController.jumpTo(beforeOffset + delta);
    });
  }

  void _updateStickToBottom(bool value) {
    if (_stickToBottom == value) {
      return;
    }
    setState(() {
      _stickToBottom = value;
    });
  }

  void _scrollToBottom({bool jumpToBottom = false}) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scrollController.hasClients) {
        return;
      }

      final maxScrollExtent = _scrollController.position.maxScrollExtent;
      if (jumpToBottom || maxScrollExtent == 0) {
        _scrollController.jumpTo(maxScrollExtent);
        return;
      }

      _scrollController.animateTo(
        maxScrollExtent,
        duration: const Duration(milliseconds: 250),
        curve: Curves.easeOut,
      );
    });
  }
}

class _SessionTile extends StatelessWidget {
  const _SessionTile({
    required this.activeJobSummary,
    required this.outgoingUploadSummary,
    required this.session,
    required this.unreadCount,
    required this.selected,
    required this.onTap,
    required this.onRename,
    required this.onArchiveToggle,
    this.hostLabel,
  });

  /// Equipo donde corre el chat; sólo se muestra si el proyecto está repartido.
  final String? hostLabel;
  final SessionActiveJobSummary? activeJobSummary;
  final SessionOutgoingUploadSummary? outgoingUploadSummary;
  final ChatSessionSummary session;
  final int unreadCount;
  final bool selected;
  final VoidCallback onTap;
  final VoidCallback onRename;
  final VoidCallback onArchiveToggle;

  @override
  Widget build(BuildContext context) {
    final isActive = activeJobSummary != null;
    final isUploading = outgoingUploadSummary != null;
    final tileBackgroundColor = selected
        ? const Color(0xFF26282E)
        : isActive
            ? const Color(0x1455D6BE)
            : isUploading
                ? const Color(0x123F5EF7)
                : Colors.transparent;
    final tileBorderColor = selected
        ? const Color(0xFF2F3F68)
        : isActive
            ? const Color(0x2855D6BE)
            : isUploading
                ? const Color(0x283F5EF7)
                : Colors.transparent;
    final titleColor = selected
        ? Colors.white
        : isActive
            ? const Color(0xFFE3FBF5)
            : isUploading
                ? const Color(0xFFEAF0FF)
                : null;
    final isWhatsAppIntake =
        const {
          'whatsapp_intake_planner',
          'whatsapp_intake_conversation',
          'whatsapp_intake_execution',
        }.contains(session.agentProfileId);
    final timelineColor = isActive || isUploading
        ? const Color(0xFFA8C7C0)
        : const Color(0xFF939BAD);
    final displayTitle = _sessionDisplayTitle(session);

    return AnimatedContainer(
      duration: const Duration(milliseconds: 180),
      margin: const EdgeInsets.symmetric(vertical: 2),
      decoration: BoxDecoration(
        color: tileBackgroundColor,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: tileBorderColor),
      ),
      child: Material(
        type: MaterialType.transparency,
        child: ListTile(
          selected: selected,
          selectedTileColor: Colors.transparent,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(16),
          ),
          title: Row(children: <Widget>[
            Flexible(
              child: Text(
                displayTitle,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  color: session.isArchived
                      ? const Color(0xFFCBCED7)
                      : isWhatsAppIntake
                          ? _colorFromHex(session.agentProfileColor)
                          : titleColor,
                  fontSize: 15,
                  fontWeight: isActive ? FontWeight.w700 : FontWeight.w600,
                ),
              ),
            ),
            if (hostLabel != null) ...[
              const SizedBox(width: 6),
              FleetHostBadge(label: hostLabel!),
            ],
          ]),
          subtitle: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              const SizedBox(height: 6),
              _SessionMomentLine(
                icon: Icons.schedule_rounded,
                label: 'Último',
                value: _formatSessionMoment(context, session.latestActivityAt),
                color: session.isArchived
                    ? const Color(0xFF8891A6)
                    : timelineColor,
              ),
              const SizedBox(height: 3),
              _SessionMomentLine(
                icon: Icons.flag_outlined,
                label: 'Inicio',
                value: _formatSessionMoment(context, session.createdAt),
                color: session.isArchived
                    ? const Color(0xFF8891A6)
                    : const Color(0xFF939BAD),
                // Origen de los chats que abre un rol: chiquito y en gris.
                note: executionOriginText(session.originRole, session.title),
              ),
            ],
          ),
          trailing: Row(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              if (session.hasPendingMessages)
                const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              else if (isUploading)
                Icon(
                  _outgoingUploadIcon(outgoingUploadSummary!),
                  color: const Color(0xFF8CA8FF),
                )
              else if (unreadCount > 0)
                const Icon(
                  Icons.mark_chat_unread_rounded,
                  color: Color(0xFF55D6BE),
                ),
              PopupMenuButton<String>(
                padding: EdgeInsets.zero,
                tooltip: 'Acciones del chat',
                onSelected: (value) {
                  if (value == 'rename') {
                    onRename();
                    return;
                  }
                  if (value == 'toggle-archive') {
                    onArchiveToggle();
                  }
                },
                itemBuilder: (context) => <PopupMenuEntry<String>>[
                  const PopupMenuItem<String>(
                    value: 'rename',
                    child: Row(
                      children: <Widget>[
                        Icon(Icons.edit_outlined, size: 18),
                        SizedBox(width: 12),
                        Text('Renombrar chat'),
                      ],
                    ),
                  ),
                  PopupMenuItem<String>(
                    value: 'toggle-archive',
                    child: Row(
                      children: <Widget>[
                        Icon(
                          session.isArchived
                              ? Icons.unarchive_outlined
                              : Icons.archive_outlined,
                          size: 18,
                        ),
                        const SizedBox(width: 12),
                        Text(
                          session.isArchived
                              ? 'Desarchivar chat'
                              : 'Archivar chat',
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ],
          ),
          onTap: onTap,
        ),
      ),
    );
  }
}

class _SessionMomentLine extends StatelessWidget {
  const _SessionMomentLine({
    required this.icon,
    required this.label,
    required this.value,
    required this.color,
    this.note,
  });

  final IconData icon;
  final String label;
  final String value;
  final Color color;
  final String? note;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: <Widget>[
        Icon(icon, size: 13, color: color),
        const SizedBox(width: 6),
        Text(
          label,
          style: TextStyle(
            color: color,
            fontSize: 11,
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(width: 6),
        Expanded(
          child: Text.rich(
            TextSpan(
              text: value,
              children: <InlineSpan>[
                if (note != null)
                  TextSpan(
                    text: '  ·  ${note!}',
                    style: TextStyle(
                      color: color.withValues(alpha: 0.75),
                      fontSize: 10.5,
                    ),
                  ),
              ],
            ),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(color: color, fontSize: 12),
          ),
        ),
      ],
    );
  }
}

String _sessionDisplayTitle(ChatSessionSummary session) {
  final title = executionDisplayTitle(session.title.trim());
  if (title.isEmpty || title.toLowerCase() == 'new chat') {
    return 'Untitled chat';
  }
  return title;
}

String _formatSessionMoment(BuildContext context, DateTime timestamp) {
  final localTimestamp = timestamp.toLocal();
  final dayLabel = formatChatDaySeparatorLabel(context, localTimestamp);
  final timeLabel = formatChatMessageTime(context, localTimestamp);
  return '$dayLabel, $timeLabel';
}

String _formatProjectActivityLabel({
  required int activeJobCount,
  required int activeChatCount,
  required int outgoingUploadCount,
  required int outgoingChatCount,
}) {
  final segments = <String>[];
  if (activeJobCount > 0) {
    segments.add(
      '$activeJobCount active job${activeJobCount == 1 ? '' : 's'} in $activeChatCount chat${activeChatCount == 1 ? '' : 's'}',
    );
  }
  if (outgoingUploadCount > 0) {
    segments.add(
      '$outgoingUploadCount upload${outgoingUploadCount == 1 ? '' : 's'} in $outgoingChatCount chat${outgoingChatCount == 1 ? '' : 's'}',
    );
  }
  if (segments.isEmpty) {
    return 'Sin actividad';
  }
  return segments.join(' • ');
}

IconData _outgoingUploadIcon(SessionOutgoingUploadSummary summary) {
  if (summary.audioCount == summary.totalCount) {
    return Icons.graphic_eq_rounded;
  }
  if (summary.imageCount == summary.totalCount) {
    return Icons.image_rounded;
  }
  return Icons.cloud_upload_rounded;
}

class _MenuStatusBadge extends StatelessWidget {
  const _MenuStatusBadge({
    required this.label,
    required this.backgroundColor,
    required this.foregroundColor,
  });

  final String label;
  final Color backgroundColor;
  final Color foregroundColor;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: backgroundColor,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: foregroundColor,
          fontSize: 11,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}

class _ProjectStatusPill extends StatelessWidget {
  const _ProjectStatusPill({required this.active, required this.label});

  final bool active;
  final String label;

  @override
  Widget build(BuildContext context) {
    final backgroundColor =
        active ? const Color(0xFF3D2D08) : const Color(0xFF212328);
    final foregroundColor =
        active ? const Color(0xFFFFC857) : const Color(0xFF939BAD);

    return SizedBox(
      width: double.infinity,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          color: backgroundColor,
          borderRadius: BorderRadius.circular(999),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.max,
          children: <Widget>[
            Container(
              width: 8,
              height: 8,
              decoration: BoxDecoration(
                color: foregroundColor,
                shape: BoxShape.circle,
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  color: foregroundColor,
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ServerManagerSheet extends StatefulWidget {
  const _ServerManagerSheet({
    required this.profiles,
    required this.activeProfileId,
    required this.onAddServer,
  });

  final List<ServerProfile> profiles;
  final String? activeProfileId;
  final Future<ServerProfile?> Function(String name, String baseUrl)
      onAddServer;

  @override
  State<_ServerManagerSheet> createState() => _ServerManagerSheetState();
}

class _ServerManagerSheetState extends State<_ServerManagerSheet> {
  final TextEditingController _nameController = TextEditingController();
  final TextEditingController _urlController = TextEditingController();
  String? _errorText;
  bool _saving = false;

  @override
  void dispose() {
    _nameController.dispose();
    _urlController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(
          bottom: MediaQuery.of(context).viewInsets.bottom,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            const ListTile(
              title: Text('Servers'),
              subtitle: Text('Choose which computer to control'),
            ),
            Flexible(
              child: ListView(
                shrinkWrap: true,
                children: <Widget>[
                  ...widget.profiles.map(
                    (profile) => ListTile(
                      leading: Icon(
                        profile.id == widget.activeProfileId
                            ? Icons.radio_button_checked
                            : Icons.radio_button_off,
                      ),
                      title: Text(profile.name),
                      subtitle: Text(profile.baseUrl),
                      onTap: () => Navigator.of(context).pop(profile),
                    ),
                  ),
                  const Divider(),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
                    child: TextField(
                      controller: _nameController,
                      decoration: const InputDecoration(
                        labelText: 'Server name',
                        hintText: 'Personal laptop',
                      ),
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
                    child: TextField(
                      controller: _urlController,
                      decoration: const InputDecoration(
                        labelText: 'Base URL',
                        hintText:
                            'http://batata-default-string.tail0302c4.ts.net',
                      ),
                    ),
                  ),
                  if (_errorText != null)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
                      child: Text(
                        _errorText!,
                        style: const TextStyle(color: Color(0xFFFFB4A8)),
                      ),
                    ),
                  Padding(
                    padding: const EdgeInsets.all(16),
                    child: SizedBox(
                      width: double.infinity,
                      child: FilledButton(
                        onPressed: _saving ? null : _handleAddServer,
                        child: Text(_saving ? 'Connecting...' : 'Add Server'),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _handleAddServer() async {
    setState(() {
      _saving = true;
      _errorText = null;
    });

    try {
      final profile = await widget.onAddServer(
        _nameController.text,
        _urlController.text,
      );
      if (profile != null && mounted) {
        Navigator.of(context).pop(profile);
      }
    } catch (error) {
      setState(() {
        _errorText = '$error';
      });
    } finally {
      if (mounted) {
        setState(() {
          _saving = false;
        });
      }
    }
  }
}

class _EmptyState extends StatelessWidget {
  const _EmptyState({required this.onCreateChat});

  final Future<void> Function() onCreateChat;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
        child: SingleChildScrollView(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                const Text(
                  '¿En qué trabajamos?',
                  style: TextStyle(fontSize: 24, fontWeight: FontWeight.w600),
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: 12),
                const Text(
                  'Cada chat es una sesión real del agente (Codex o Claude) en esta máquina: '
                  'los mensajes siguientes continúan esa sesión. Escribí abajo o usá / para comandos.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: Color(0xFF939BAD), height: 1.5),
                ),
                const SizedBox(height: 20),
                FilledButton.icon(
                  onPressed: () async {
                    await onCreateChat();
                  },
                  icon: const Icon(Icons.add_comment_outlined),
                  label: const Text('Nuevo chat'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _FilteredMessagesPlaceholder extends StatelessWidget {
  const _FilteredMessagesPlaceholder({
    required this.displayMode,
    required this.isUpdating,
    required this.errorText,
    required this.onShowAllMessages,
  });

  final AgentDisplayMode displayMode;
  final bool isUpdating;
  final String? errorText;
  final Future<void> Function() onShowAllMessages;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              const Text(
                'Messages hidden in this view',
                style: TextStyle(fontSize: 24, fontWeight: FontWeight.w600),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 12),
              Text(
                _filteredMessagesPlaceholderText(displayMode),
                textAlign: TextAlign.center,
                style: const TextStyle(color: Color(0xFF939BAD), height: 1.5),
              ),
              const SizedBox(height: 20),
              FilledButton.icon(
                onPressed: isUpdating
                    ? null
                    : () async {
                        await onShowAllMessages();
                      },
                icon: isUpdating
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.visibility_rounded),
                label: Text(
                  isUpdating ? 'Updating view...' : 'Show all messages',
                ),
              ),
              if (errorText != null) ...<Widget>[
                const SizedBox(height: 12),
                Text(
                  errorText!,
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: Color(0xFFFFB4B4), height: 1.4),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _OlderMessagesRow extends StatelessWidget {
  const _OlderMessagesRow({
    required this.isLoading,
    required this.errorText,
    required this.onRetry,
  });

  final bool isLoading;
  final String? errorText;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final hasError = errorText != null;
    if (!hasError) {
      return Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: Center(
          child: SizedBox(
            width: 36,
            height: 36,
            child: Center(
              child: isLoading
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
            ),
          ),
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: const Color(0xFF17181C),
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: const Color(0xFF2C2F36)),
            ),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  if (isLoading)
                    const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  else
                    const Icon(
                      Icons.error_outline_rounded,
                      size: 18,
                      color: Color(0xFFFFB4A8),
                    ),
                  const SizedBox(width: 10),
                  const Flexible(
                    child: Text(
                      'Older messages failed to load.',
                      style: TextStyle(color: Color(0xFFDCE5FF)),
                    ),
                  ),
                  const SizedBox(width: 8),
                  TextButton(onPressed: onRetry, child: const Text('Reintentar')),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _GuidedProjectIntakeCard extends StatelessWidget {
  const _GuidedProjectIntakeCard({
    required this.readyForBuild,
    required this.onShowContract,
    this.isLoading = false,
    this.errorText,
  });

  final bool readyForBuild;
  final VoidCallback onShowContract;
  final bool isLoading;
  final String? errorText;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: const Color(0xFF181A1D),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: const Color(0xFF343840)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                const Icon(Icons.fact_check_rounded, color: Color(0xFF55D6BE)),
                const SizedBox(width: 10),
                const Expanded(
                  child: Text(
                    'New Project contract',
                    style: TextStyle(
                      color: Colors.white,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
                _StatusPill(
                  label: readyForBuild ? 'Ready' : 'Collecting',
                  backgroundColor: readyForBuild
                      ? const Color(0xFF0B3D25)
                      : const Color(0xFF2A2440),
                  foregroundColor: readyForBuild
                      ? const Color(0xFFB7F5CF)
                      : const Color(0xFFD9CCFF),
                ),
              ],
            ),
            const SizedBox(height: 10),
            const Text(
              'Name, goal, platforms, backend, roles, entities, assets, release, Workbench/SDD, web preview, Android plan, blockers, risks.',
              style: TextStyle(color: Color(0xFFCBCED7), height: 1.35),
            ),
            if (isLoading) ...<Widget>[
              const SizedBox(height: 10),
              const LinearProgressIndicator(minHeight: 2),
            ],
            if (errorText != null) ...<Widget>[
              const SizedBox(height: 10),
              Text(
                errorText!,
                style: const TextStyle(color: Color(0xFFFFB4B4), height: 1.35),
              ),
            ],
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: <Widget>[
                OutlinedButton.icon(
                  onPressed: onShowContract,
                  icon: const Icon(Icons.article_outlined),
                  label: const Text('Preview'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _ProjectFactoryApprovalButton extends StatelessWidget {
  const _ProjectFactoryApprovalButton({required this.onPressed});

  final Future<void> Function() onPressed;

  @override
  Widget build(BuildContext context) {
    return FilledButton.icon(
      key: const ValueKey<String>('project-factory-ok-dale-button'),
      onPressed: () {
        unawaited(onPressed());
      },
      style: FilledButton.styleFrom(
        backgroundColor: const Color(0xFF55D6BE),
        foregroundColor: const Color(0xFF0E0F11),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
      ),
      icon: const Icon(Icons.check_circle_rounded, size: 18),
      label: const Text(
        'Ok dale',
        style: TextStyle(fontWeight: FontWeight.w800),
      ),
    );
  }
}

class ProjectFactoryInitCard extends StatelessWidget {
  const ProjectFactoryInitCard({
    super.key,
    required this.initJob,
    required this.isLoading,
    this.errorText,
  });

  final ProjectFactoryInitJob? initJob;
  final bool isLoading;
  final String? errorText;

  @override
  Widget build(BuildContext context) {
    final job = initJob;
    final status = job?.status ?? (isLoading ? 'running' : 'queued');
    final currentPhase = job?.currentPhase ?? 'init_preflight';
    final blockers = job?.blockers ?? const <Map<String, dynamic>>[];
    return DecoratedBox(
      decoration: BoxDecoration(
        color: const Color(0xFF0E1A22),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: const Color(0xFF214557)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                const Icon(Icons.account_tree_rounded,
                    color: Color(0xFF65D6FF)),
                const SizedBox(width: 10),
                const Expanded(
                  child: Text(
                    'Deterministic baseline init',
                    style: TextStyle(
                      color: Colors.white,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
                _StatusPill(
                  label: _initStatusLabel(status),
                  backgroundColor: _initStatusBackground(status),
                  foregroundColor: _initStatusForeground(status),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              'Current phase: ${_humanizeInitPhase(currentPhase)}',
              style: const TextStyle(color: Color(0xFFCBCED7), height: 1.35),
            ),
            const SizedBox(height: 6),
            const Text(
              'Preparing repo, preview infrastructure, runtime profile, Workbench, feedback, release wiring, and first-chat context before business work starts.',
              style: TextStyle(color: Color(0xFF9FA6B6), height: 1.35),
            ),
            if (isLoading) ...<Widget>[
              const SizedBox(height: 10),
              const LinearProgressIndicator(minHeight: 2),
            ],
            if (blockers.isNotEmpty) ...<Widget>[
              const SizedBox(height: 10),
              ...blockers.take(2).map(
                    (blocker) => Text(
                      blocker['message'] as String? ?? 'Init blocker',
                      style: const TextStyle(
                        color: Color(0xFFFFD7A8),
                        height: 1.35,
                      ),
                    ),
                  ),
            ],
            if (errorText != null) ...<Widget>[
              const SizedBox(height: 10),
              Text(
                errorText!,
                style: const TextStyle(color: Color(0xFFFFB4B4), height: 1.35),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _SummaryViewBanner extends StatelessWidget {
  const _SummaryViewBanner({
    required this.summaryCount,
    required this.onShowFullChat,
  });

  final int summaryCount;
  final VoidCallback onShowFullChat;

  @override
  Widget build(BuildContext context) {
    final label = summaryCount == 1
        ? 'Showing 1 summary update'
        : 'Showing $summaryCount summary updates';
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: const Color(0xFF2A2D33),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: const Color(0xFF66A8FF), width: 1.2),
      ),
      child: Row(
        children: <Widget>[
          const Icon(Icons.summarize_outlined, color: Color(0xFFAED3FF)),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              '$label. Tap a summary to inspect what was completed at that point in the run.',
              style: const TextStyle(color: Colors.white, height: 1.35),
            ),
          ),
          const SizedBox(width: 12),
          TextButton(
            onPressed: onShowFullChat,
            child: const Text('Show full chat'),
          ),
        ],
      ),
    );
  }
}

class _SummaryMessagesPlaceholder extends StatelessWidget {
  const _SummaryMessagesPlaceholder({required this.onShowFullChat});

  final VoidCallback onShowFullChat;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              const Text(
                'No summaries yet',
                style: TextStyle(fontSize: 24, fontWeight: FontWeight.w600),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 12),
              const Text(
                'Summary view is enabled for this chat, but the summarizer has not produced an update yet.',
                textAlign: TextAlign.center,
                style: TextStyle(color: Color(0xFF939BAD), height: 1.5),
              ),
              const SizedBox(height: 20),
              FilledButton.icon(
                onPressed: onShowFullChat,
                icon: const Icon(Icons.chat_bubble_outline_rounded),
                label: const Text('Show full chat'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _TurnSummaryBanner extends StatelessWidget {
  const _TurnSummaryBanner({
    required this.summaryCount,
    required this.enabled,
    required this.onShowFullChat,
  });

  final int summaryCount;
  final bool enabled;
  final VoidCallback onShowFullChat;

  @override
  Widget build(BuildContext context) {
    final label = summaryCount == 1
        ? 'Showing 1 chat summary'
        : 'Showing $summaryCount chat summaries';
    final suffix = enabled
        ? 'New summaries are generated automatically for this chat.'
        : 'Automatic generation is off for this chat.';
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: const Color(0xFF3B2A10),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: const Color(0xFFFFC857), width: 1.2),
      ),
      child: Row(
        children: <Widget>[
          const Icon(Icons.history_edu_outlined, color: Color(0xFFFFE08A)),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              '$label. $suffix Each entry includes the source messages it was built from.',
              style: const TextStyle(color: Colors.white, height: 1.35),
            ),
          ),
          const SizedBox(width: 12),
          TextButton(
            onPressed: onShowFullChat,
            child: const Text('Show full chat'),
          ),
        ],
      ),
    );
  }
}

class _TurnSummariesPlaceholder extends StatelessWidget {
  const _TurnSummariesPlaceholder({
    required this.enabled,
    required this.onShowFullChat,
  });

  final bool enabled;
  final VoidCallback onShowFullChat;

  @override
  Widget build(BuildContext context) {
    final message = enabled
        ? 'The chat summary is enabled, but the first summary has not been created yet.'
        : 'The chat summary is disabled for this chat. Enable it from Agents to start collecting summaries.';
    return Center(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              const Text(
                'No chat summaries yet',
                style: TextStyle(fontSize: 24, fontWeight: FontWeight.w600),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 12),
              Text(
                message,
                textAlign: TextAlign.center,
                style: const TextStyle(color: Color(0xFF939BAD), height: 1.5),
              ),
              const SizedBox(height: 20),
              FilledButton.icon(
                onPressed: onShowFullChat,
                icon: const Icon(Icons.chat_bubble_outline_rounded),
                label: const Text('Show full chat'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _TurnSummaryCard extends StatefulWidget {
  const _TurnSummaryCard({required this.summary});

  final ChatTurnSummary summary;

  @override
  State<_TurnSummaryCard> createState() => _TurnSummaryCardState();
}

class _TurnSummaryCardState extends State<_TurnSummaryCard> {
  static const int _initialVisibleSourceCount = 8;
  static const int _sourcePageSize = 16;

  bool _showSources = false;
  int _visibleSourceCount = _initialVisibleSourceCount;

  @override
  Widget build(BuildContext context) {
    final summary = widget.summary;
    final sourceMessages = summary.sourceMessages;
    final visibleSources = sourceMessages.take(_visibleSourceCount);
    final remainingSourceCount = math.max(
      0,
      sourceMessages.length - _visibleSourceCount,
    );
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF1D1F23),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: const Color(0xFF33405D)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              const Icon(Icons.article_outlined, color: Color(0xFFFFC857)),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  formatChatMessageTime(context, summary.createdAt),
                  style: const TextStyle(
                    color: Color(0xFFFFE08A),
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              Text(
                sourceMessages.length == 1
                    ? '1 source'
                    : '${sourceMessages.length} sources',
                style: const TextStyle(color: Color(0xFFB0B6C3), fontSize: 12),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Text(
            summary.content,
            style: const TextStyle(color: Colors.white, height: 1.45),
          ),
          const SizedBox(height: 8),
          if (sourceMessages.isEmpty)
            const Text(
              'Source message metadata is unavailable for this summary.',
              style: TextStyle(color: Color(0xFFCBCED7), height: 1.4),
            )
          else ...<Widget>[
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: () {
                  setState(() {
                    _showSources = !_showSources;
                    if (!_showSources) {
                      _visibleSourceCount = _initialVisibleSourceCount;
                    }
                  });
                },
                icon: Icon(
                  _showSources
                      ? Icons.expand_less_rounded
                      : Icons.expand_more_rounded,
                ),
                label: Text(
                  _showSources
                      ? 'Hide source messages'
                      : 'Show ${sourceMessages.length == 1 ? 'source message' : '${sourceMessages.length} source messages'}',
                ),
              ),
            ),
            if (_showSources) ...<Widget>[
              const SizedBox(height: 6),
              const Text(
                'Provenance',
                style: TextStyle(
                  color: Color(0xFFB0B6C3),
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              Column(
                children: visibleSources.map((message) {
                  final agentLabel = (message.agentLabel ?? '').trim();
                  final label = agentLabel.isNotEmpty
                      ? agentLabel
                      : message.isUser
                          ? 'User'
                          : message.agentId.name;
                  final excerpt = (message.content ?? '').trim();
                  final excerptText = excerpt.isNotEmpty
                      ? excerpt.length <= 140
                          ? excerpt
                          : '${excerpt.substring(0, 137)}...'
                      : 'Message text unavailable for this older summary.';
                  return Container(
                    width: double.infinity,
                    margin: const EdgeInsets.only(bottom: 8),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: const Color(0xFF181A1D),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: const Color(0xFF2E3138)),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Text(
                          '$label • ${formatChatMessageTime(context, message.createdAt)}',
                          style: const TextStyle(
                            color: Color(0xFFDCE5FF),
                            fontSize: 12,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(height: 6),
                        Text(
                          excerptText,
                          style: const TextStyle(
                            color: Color(0xFFCBCED7),
                            height: 1.35,
                          ),
                        ),
                      ],
                    ),
                  );
                }).toList(growable: false),
              ),
              if (remainingSourceCount > 0)
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                    onPressed: () {
                      setState(() {
                        _visibleSourceCount += _sourcePageSize;
                      });
                    },
                    icon: const Icon(Icons.add_rounded),
                    label: Text(
                      'Show more ($remainingSourceCount remaining)',
                    ),
                  ),
                ),
            ],
          ],
        ],
      ),
    );
  }
}

String _filteredMessagesPlaceholderText(AgentDisplayMode displayMode) {
  return switch (displayMode) {
    AgentDisplayMode.showAll =>
      'This chat has messages, but none are visible right now.',
    AgentDisplayMode.collapseSpecialists =>
      'This chat already has messages, but the current "Collapse specialists" view is hiding them. Switch chat rendering to "Show all" to inspect the full conversation.',
    AgentDisplayMode.summaryOnly =>
      'This chat already has generator or reviewer messages, but "Summary only" hides them until a summary message exists. Switch chat rendering to "Show all" to inspect the full conversation.',
  };
}

class _DevHandoffDraft {
  const _DevHandoffDraft({
    required this.title,
    required this.problem,
    required this.context,
    required this.acceptanceCriteria,
    required this.proposedSpec,
    required this.proposedPlan,
    required this.proposedTasks,
    required this.regressionTests,
    required this.risks,
    required this.evidence,
    required this.draftToken,
  });

  final String title;
  final String problem;
  final String context;
  final String acceptanceCriteria;
  final String proposedSpec;
  final String proposedPlan;
  final List<String> proposedTasks;
  final List<String> regressionTests;
  final List<String> risks;
  final String evidence;
  final String? draftToken;
}

class _DevHandoffGeneratingDialog extends StatelessWidget {
  const _DevHandoffGeneratingDialog();

  @override
  Widget build(BuildContext context) {
    return const AlertDialog(
      title: Text('Preparing DEV handoff'),
      content: SizedBox(
        width: 360,
        child: Row(
          children: <Widget>[
            SizedBox(
              width: 24,
              height: 24,
              child: CircularProgressIndicator(strokeWidth: 2.5),
            ),
            SizedBox(width: 16),
            Expanded(
              child: Text('Generating a reviewed spec from this chat.'),
            ),
          ],
        ),
      ),
    );
  }
}

class _DevHandoffDialog extends StatefulWidget {
  const _DevHandoffDialog({required this.initialDraft});

  final DevPipelineHandoffRequest initialDraft;

  @override
  State<_DevHandoffDialog> createState() => _DevHandoffDialogState();
}

class _DevHandoffDialogState extends State<_DevHandoffDialog> {
  final _formKey = GlobalKey<FormState>();
  final _titleController = TextEditingController();
  final _problemController = TextEditingController();
  final _contextController = TextEditingController();
  final _criteriaController = TextEditingController();
  final _proposedSpecController = TextEditingController();
  final _proposedPlanController = TextEditingController();
  final _tasksController = TextEditingController();
  final _regressionController = TextEditingController();
  final _risksController = TextEditingController();
  final _evidenceController = TextEditingController();

  @override
  void initState() {
    super.initState();
    final draft = widget.initialDraft;
    _titleController.text = draft.title;
    _problemController.text = draft.problem;
    _contextController.text = draft.context;
    _criteriaController.text = draft.acceptanceCriteria;
    _proposedSpecController.text = draft.proposedSpec ?? '';
    _proposedPlanController.text = draft.proposedPlan ?? '';
    _tasksController.text = draft.proposedTasks.join('\n');
    _regressionController.text = draft.regressionTests.join('\n');
    _risksController.text = draft.risks.join('\n');
    final notes = draft.evidence
        .map((item) => item['text']?.toString().trim() ?? '')
        .where((item) => item.isNotEmpty)
        .toList(growable: false);
    _evidenceController.text = notes.join('\n');
  }

  @override
  void dispose() {
    _titleController.dispose();
    _problemController.dispose();
    _contextController.dispose();
    _criteriaController.dispose();
    _proposedSpecController.dispose();
    _proposedPlanController.dispose();
    _tasksController.dispose();
    _regressionController.dispose();
    _risksController.dispose();
    _evidenceController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('DEV Handoff'),
      content: SizedBox(
        width: 520,
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                _handoffField(_titleController, 'Title'),
                const SizedBox(height: 12),
                _handoffField(_problemController, 'Problem', maxLines: 3),
                const SizedBox(height: 12),
                _handoffField(_contextController, 'Context', maxLines: 4),
                const SizedBox(height: 12),
                _handoffField(
                  _criteriaController,
                  'Acceptance criteria',
                  maxLines: 3,
                ),
                const SizedBox(height: 12),
                _handoffField(
                  _proposedSpecController,
                  'Proposed spec',
                ),
                const SizedBox(height: 12),
                _handoffField(
                  _proposedPlanController,
                  'Proposed plan',
                ),
                const SizedBox(height: 12),
                _handoffField(
                  _tasksController,
                  'Tasks',
                  maxLines: 5,
                ),
                const SizedBox(height: 12),
                _handoffField(
                  _regressionController,
                  'Regression tests',
                  maxLines: 3,
                ),
                const SizedBox(height: 12),
                _handoffField(
                  _risksController,
                  'Risks',
                  maxLines: 3,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _evidenceController,
                  minLines: 2,
                  maxLines: 4,
                  decoration: const InputDecoration(
                    labelText: 'Evidence',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancelar'),
        ),
        FilledButton.icon(
          onPressed: _submit,
          icon: const Icon(Icons.outbox_rounded),
          label: const Text('Queue'),
        ),
      ],
    );
  }

  TextFormField _handoffField(
    TextEditingController controller,
    String label, {
    int maxLines = 1,
  }) {
    return TextFormField(
      controller: controller,
      minLines: maxLines == 1 ? 1 : 2,
      maxLines: maxLines,
      validator: (value) =>
          (value ?? '').trim().isEmpty ? '$label is required.' : null,
      decoration: InputDecoration(
        labelText: label,
        border: const OutlineInputBorder(),
      ),
    );
  }

  void _submit() {
    if (!(_formKey.currentState?.validate() ?? false)) {
      return;
    }
    Navigator.of(context).pop(
      _DevHandoffDraft(
        title: _titleController.text.trim(),
        problem: _problemController.text.trim(),
        context: _contextController.text.trim(),
        acceptanceCriteria: _criteriaController.text.trim(),
        proposedSpec: _proposedSpecController.text.trim(),
        proposedPlan: _proposedPlanController.text.trim(),
        proposedTasks: _nonEmptyLines(_tasksController.text),
        regressionTests: _nonEmptyLines(_regressionController.text),
        risks: _nonEmptyLines(_risksController.text),
        evidence: _evidenceController.text.trim(),
        draftToken: widget.initialDraft.draftToken,
      ),
    );
  }

  List<String> _nonEmptyLines(String value) {
    return value
        .split('\n')
        .map((line) => line.trim())
        .where((line) => line.isNotEmpty)
        .toList(growable: false);
  }
}

class _SlashCommandPalette extends StatelessWidget {
  const _SlashCommandPalette({
    required this.commands,
    required this.selectedIndex,
    required this.errorText,
    required this.onSelected,
    required this.onHighlightChanged,
  });

  final List<SlashCommand> commands;
  final int selectedIndex;
  final String? errorText;
  final ValueChanged<SlashCommand> onSelected;
  final ValueChanged<int> onHighlightChanged;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: const Color(0xFF17181C),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: const Color(0xFF30333A)),
      ),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxHeight: 280),
        child: commands.isEmpty
            ? const Padding(
                padding: EdgeInsets.all(14),
                child: Row(
                  children: <Widget>[
                    Icon(Icons.search_off_rounded, color: Color(0xFF939BAD)),
                    SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'No matching commands',
                        style: TextStyle(color: Color(0xFFDCE5FF)),
                      ),
                    ),
                  ],
                ),
              )
            : ListView.builder(
                shrinkWrap: true,
                itemCount: commands.length + (errorText == null ? 0 : 1),
                itemBuilder: (context, index) {
                  if (errorText != null && index == commands.length) {
                    return Padding(
                      padding: const EdgeInsets.fromLTRB(12, 6, 12, 12),
                      child: Text(
                        errorText!,
                        style: const TextStyle(color: Color(0xFFFFB4A8)),
                      ),
                    );
                  }
                  final command = commands[index];
                  final selected = index == selectedIndex;
                  final enabled = command.isEnabled;
                  return Material(
                    color:
                        selected ? const Color(0xFF25282D) : Colors.transparent,
                    child: InkWell(
                      onTap: () => onSelected(command),
                      onHover: (_) => onHighlightChanged(index),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 12,
                          vertical: 10,
                        ),
                        child: Row(
                          children: <Widget>[
                            Icon(
                              enabled
                                  ? Icons.keyboard_command_key_rounded
                                  : Icons.block_rounded,
                              color: enabled
                                  ? const Color(0xFF55D6BE)
                                  : const Color(0xFF939BAD),
                              size: 18,
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: <Widget>[
                                  Text(
                                    '${command.slash}  ${command.title}',
                                    style: TextStyle(
                                      color: enabled
                                          ? Colors.white
                                          : const Color(0xFF939BAD),
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    command.disabledReason ??
                                        command.description,
                                    style: const TextStyle(
                                      color: Color(0xFFCBCED7),
                                      fontSize: 12,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            Text(
                              command.scope,
                              style: const TextStyle(
                                color: Color(0xFF939BAD),
                                fontSize: 11,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  );
                },
              ),
      ),
    );
  }
}

class _Composer extends StatefulWidget {
  const _Composer({
    required this.sessionId,
    required this.controller,
    required this.draft,
    required this.onDraftChanged,
    this.onBackgroundDraftChanged,
    required this.onSend,
    this.activeJobCount = 0,
    this.queuedJobCount = 0,
    required this.onSendAudio,
    required this.onSendAttachments,
    required this.onBeginRecording,
    required this.onSlashCommand,
    required this.slashCommandContext,
    required this.audioRecorderFactory,
    required this.isBusy,
    required this.voiceEnabled,
    required this.imageAttachmentsEnabled,
    required this.fileAttachmentsEnabled,
    required this.voiceStatusText,
    required this.isProjectFactoryIntake,
  });

  final String? sessionId;
  final TextEditingController controller;
  final _ComposerDraft draft;
  final ValueChanged<_ComposerDraft> onDraftChanged;
  final ValueChanged<_ComposerDraft>? onBackgroundDraftChanged;
  final Future<bool> Function() onSend;
  final int activeJobCount;
  final int queuedJobCount;
  final Future<bool> Function(XFile audioFile, {String? message}) onSendAudio;
  final Future<bool> Function(
    List<_PendingAttachmentDraft> attachments, {
    String? prompt,
  }) onSendAttachments;
  final Future<void> Function() onBeginRecording;
  final Future<bool> Function(String commandId, String payload) onSlashCommand;
  final SlashCommandContext slashCommandContext;
  final AudioNoteRecorder Function() audioRecorderFactory;
  final bool isBusy;
  final bool voiceEnabled;
  final bool imageAttachmentsEnabled;
  final bool fileAttachmentsEnabled;
  final String voiceStatusText;
  final bool isProjectFactoryIntake;

  @override
  State<_Composer> createState() => _ComposerState();
}

class _ComposerState extends State<_Composer> {
  late AudioNoteRecorder _audioRecorder;
  final FocusNode _composerFocusNode = FocusNode();
  bool _refocusAfterBusy = false;
  final ImagePicker _imagePicker = ImagePicker();
  late final ClipboardImagePasteListener _clipboardImagePasteListener;
  Stopwatch? _recordingStopwatch;
  Timer? _recordingTicker;
  bool _hasText = false;
  bool _isRecording = false;
  bool _isSubmittingAttachments = false;
  int _submissionRevision = 0;
  bool _attachmentsExpanded = true;
  bool _didStartRecordingFromPrimaryDrag = false;
  bool _isApplyingDraft = false;
  double _primaryActionDragDy = 0;
  int _selectedSlashCommandIndex = 0;
  String? _slashCommandErrorText;
  final List<_PendingAttachmentDraft> _pendingAttachments =
      <_PendingAttachmentDraft>[];

  @override
  void initState() {
    super.initState();
    _composerFocusNode.onKeyEvent = _handleComposerKeyEvent;
    _audioRecorder = widget.audioRecorderFactory();
    _applyDraft(widget.draft, notifyParent: false);
    _hasText = widget.controller.text.trim().isNotEmpty;
    widget.controller.addListener(_handleTextChanged);
    _clipboardImagePasteListener = attachClipboardImagePasteListener(
      canHandlePaste: _canAcceptPastedImages,
      onImagesPasted: _handlePastedImages,
    );
  }

  @override
  void didUpdateWidget(covariant _Composer oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!oldWidget.isBusy && widget.isBusy) {
      _refocusAfterBusy = _composerFocusNode.hasFocus;
    } else if (oldWidget.isBusy && !widget.isBusy && _refocusAfterBusy) {
      _refocusAfterBusy = false;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _composerFocusNode.requestFocus();
      });
    }
    if (oldWidget.controller != widget.controller) {
      oldWidget.controller.removeListener(_handleTextChanged);
      _hasText = widget.controller.text.trim().isNotEmpty;
      widget.controller.addListener(_handleTextChanged);
    }
    if (oldWidget.sessionId != widget.sessionId) {
      _submissionRevision += 1;
      _isSubmittingAttachments = false;
      _resetRecorderForSessionChange();
    }
    final draftChanged = oldWidget.draft.text != widget.draft.text ||
        oldWidget.draft.codexRunOptions.toJson().toString() !=
            widget.draft.codexRunOptions.toJson().toString() ||
        !_sameDraftAttachments(
          oldWidget.draft.attachments,
          widget.draft.attachments,
        );
    if (oldWidget.sessionId != widget.sessionId || draftChanged) {
      _applyDraft(widget.draft, notifyParent: false);
    }
  }

  @override
  void dispose() {
    _clipboardImagePasteListener.dispose();
    _composerFocusNode.dispose();
    widget.controller.removeListener(_handleTextChanged);
    _recordingTicker?.cancel();
    if (_isRecording) {
      _audioRecorder.cancel();
    }
    _audioRecorder.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final hasPendingAttachment = _pendingAttachments.isNotEmpty;
    final showMicAction = !_hasText && !_isRecording && !hasPendingAttachment;
    final showAddVoiceAction =
        !_isRecording && !showMicAction && widget.voiceEnabled;
    final isDisabled = widget.isBusy || _isSubmittingAttachments;

    return SafeArea(
      top: false,
      child: Container(
        padding: const EdgeInsets.fromLTRB(10, 8, 10, 10),
        decoration: const BoxDecoration(
          color: Color(0xFF0B141A),
          border: Border(top: BorderSide(color: Color(0xFF17232B))),
        ),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final useCompactRecordingLayout =
                _isRecording && constraints.maxWidth < 380;
            final useCompactAttachmentLayout = !_isRecording &&
                hasPendingAttachment &&
                constraints.maxWidth < 430;

            if (useCompactRecordingLayout) {
              return Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  _buildComposerBody(),
                  const SizedBox(height: 10),
                  Row(
                    children: <Widget>[
                      Expanded(
                        child: FilledButton.icon(
                          onPressed: _confirmCancelRecording,
                          style: _actionButtonStyle(
                            backgroundColor: const Color(0xFF1F2C34),
                            foregroundColor: const Color(0xFFE9EDEF),
                          ),
                          icon: const Icon(Icons.close_rounded),
                          label: const Text('Cancelar'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: FilledButton.icon(
                          onPressed: isDisabled ? null : _stopRecordingAndSend,
                          style: _actionButtonStyle(
                            backgroundColor: AppPalette.accent,
                            foregroundColor: const Color(0xFF0B141A),
                          ),
                          icon: const Icon(Icons.send_rounded),
                          label: const Text('Send'),
                        ),
                      ),
                    ],
                  ),
                ],
              );
            }

            if (useCompactAttachmentLayout) {
              return Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  _buildComposerBody(),
                  const SizedBox(height: 10),
                  Row(
                    children: <Widget>[
                      if (showAddVoiceAction) ...<Widget>[
                        FilledButton(
                          onPressed: isDisabled ? null : _toggleRecording,
                          style: _actionButtonStyle(
                            backgroundColor: const Color(0xFF1F2C34),
                            foregroundColor: const Color(0xFF8696A0),
                          ),
                          child: const Icon(Icons.mic_rounded),
                        ),
                        const SizedBox(width: 10),
                      ],
                      Expanded(
                        child: _buildPrimaryActionButton(
                          isDisabled: isDisabled,
                          includeLabel: true,
                        ),
                      ),
                    ],
                  ),
                ],
              );
            }

            return Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: <Widget>[
                Expanded(child: _buildComposerBody()),
                const SizedBox(width: 8),
                if (_isRecording)
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      FilledButton(
                        onPressed: _confirmCancelRecording,
                        style: _actionButtonStyle(
                          backgroundColor: const Color(0xFF1F2C34),
                          foregroundColor: const Color(0xFFE9EDEF),
                          minimumSize: const Size(52, 52),
                        ),
                        child: const Icon(Icons.close_rounded),
                      ),
                      const SizedBox(width: 6),
                      FilledButton(
                        onPressed: isDisabled ? null : _stopRecordingAndSend,
                        style: _actionButtonStyle(
                          backgroundColor: AppPalette.accent,
                          foregroundColor: const Color(0xFF0B141A),
                          minimumSize: const Size(52, 52),
                        ),
                        child: const Icon(Icons.send_rounded),
                      ),
                    ],
                  )
                else if (showMicAction && !widget.voiceEnabled)
                  FilledButton(
                    onPressed: _showVoiceUnavailableMessage,
                    style: _actionButtonStyle(
                      backgroundColor: AppPalette.accent,
                      foregroundColor: const Color(0xFF0B141A),
                    ),
                    child: const Icon(Icons.mic_off_rounded),
                  )
                else if (showMicAction)
                  FilledButton(
                    onPressed: isDisabled ? null : _toggleRecording,
                    style: _actionButtonStyle(
                      backgroundColor: AppPalette.accent,
                      foregroundColor: const Color(0xFF0B141A),
                    ),
                    child: const Icon(Icons.mic_rounded),
                  )
                else
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      if (showAddVoiceAction) ...<Widget>[
                        FilledButton(
                          onPressed: isDisabled ? null : _toggleRecording,
                          style: _actionButtonStyle(
                            backgroundColor: const Color(0xFF1F2C34),
                            foregroundColor: const Color(0xFF8696A0),
                            minimumSize: const Size(52, 52),
                          ),
                          child: const Icon(Icons.mic_rounded),
                        ),
                        const SizedBox(width: 6),
                      ],
                      _buildPrimaryActionButton(
                        isDisabled: isDisabled,
                        minimumSize: const Size(52, 52),
                      ),
                    ],
                  ),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget _buildComposerBody() {
    if (_isRecording) {
      return _VoiceStatusCard(
        icon: Icons.mic_rounded,
        title: 'Recording',
        subtitle: 'Send now or cancel to discard',
        color: AppPalette.accent,
        trailing: _StatusPill(
          label: _formatDuration(),
          backgroundColor: const Color(0xFF0B3D25),
          foregroundColor: const Color(0xFFB7F5CF),
        ),
        titleMaxLines: 1,
        subtitleMaxLines: 1,
      );
    }

    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        if (!widget.draft.codexRunOptions.isEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: _CodexOptionTray(options: widget.draft.codexRunOptions),
          ),
        if (_pendingAttachments.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: _PendingAttachmentTray(
              attachments: _pendingAttachments,
              busy: widget.isBusy,
              isProjectFactoryIntake: widget.isProjectFactoryIntake,
              onRemove: _removePendingAttachment,
              onRoleChanged: _setPendingAttachmentRole,
              onClearAll: _clearPendingAttachments,
              expanded: _attachmentsExpanded,
              onToggleExpanded: _toggleAttachmentsExpanded,
            ),
          ),
        if (_slashQuery != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: _SlashCommandPalette(
              commands: _filteredSlashCommands(_slashQuery!),
              selectedIndex: _selectedSlashCommandIndex,
              errorText: _slashCommandErrorText,
              onSelected: _selectSlashCommand,
              onHighlightChanged: (index) {
                setState(() {
                  _selectedSlashCommandIndex = index;
                  _slashCommandErrorText = null;
                });
              },
            ),
          ),
        if (widget.activeJobCount > 0)
          Padding(
            padding: const EdgeInsets.only(left: 12, bottom: 4),
            child: Wrap(
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 8,
              children: <Widget>[
                Text(
                  '${widget.activeJobCount - widget.queuedJobCount} en curso · ${widget.queuedJobCount} en cola · Enter le escribe al agente sin detenerlo · Esc detiene',
                  style: const TextStyle(color: Color(0xFFC5C9D3), fontSize: 12),
                ),
              ],
            ),
          ),
        TextField(
          controller: widget.controller,
          focusNode: _composerFocusNode,
          minLines: 1,
          maxLines: 6,
          enabled: !widget.isBusy && !_isSubmittingAttachments,
          textInputAction: TextInputAction.send,
          // Keep the cursor in the composer after sending (the default for
          // "send" actions drops focus, forcing a click before every message).
          onEditingComplete: () {},
          onSubmitted: (_) async {
            await _handlePrimaryAction();
          },
          decoration: InputDecoration(
            filled: true,
            fillColor: const Color(0xFF1F2C34),
            hintText: _composerHintText(),
            hintStyle: const TextStyle(color: Color(0xFF8696A0)),
            contentPadding: const EdgeInsets.symmetric(
              horizontal: 14,
              vertical: 13,
            ),
            prefixIcon: IconButton(
              onPressed: _isSubmittingAttachments
                  ? null
                  : (widget.isBusy ? null : _openAttachmentPicker),
              tooltip: 'Add attachment',
              icon: const Icon(Icons.attach_file_rounded),
              color: const Color(0xFF8696A0),
            ),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(28),
              borderSide: BorderSide.none,
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(28),
              borderSide: BorderSide.none,
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(28),
              borderSide: BorderSide.none,
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildPrimaryActionButton({
    required bool isDisabled,
    bool includeLabel = false,
    Size minimumSize = const Size(56, 56),
  }) {
    final canStartVoiceFromSwipe =
        !isDisabled && widget.voiceEnabled && !_isRecording;
    final button = includeLabel
        ? FilledButton.icon(
            onPressed: isDisabled ? null : _handlePrimaryAction,
            style: _actionButtonStyle(
              backgroundColor: AppPalette.accent,
              foregroundColor: const Color(0xFF0B141A),
              minimumSize: minimumSize,
            ),
            icon: const Icon(Icons.arrow_upward_rounded),
            label: const Text('Send'),
          )
        : FilledButton(
            onPressed: isDisabled ? null : _handlePrimaryAction,
            style: _actionButtonStyle(
              backgroundColor: AppPalette.accent,
              foregroundColor: const Color(0xFF0B141A),
              minimumSize: minimumSize,
            ),
            child: const Icon(Icons.arrow_upward_rounded),
          );

    if (!canStartVoiceFromSwipe) {
      return button;
    }

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onVerticalDragStart: (_) {
        _didStartRecordingFromPrimaryDrag = false;
        _primaryActionDragDy = 0;
      },
      onVerticalDragUpdate: (details) {
        _primaryActionDragDy += details.delta.dy;
        if (!_didStartRecordingFromPrimaryDrag && _primaryActionDragDy <= -44) {
          _didStartRecordingFromPrimaryDrag = true;
          unawaited(_startRecording());
        }
      },
      onVerticalDragCancel: _resetPrimaryActionDrag,
      onVerticalDragEnd: (_) {
        _resetPrimaryActionDrag();
      },
      child: button,
    );
  }

  void _resetPrimaryActionDrag() {
    _didStartRecordingFromPrimaryDrag = false;
    _primaryActionDragDy = 0;
  }

  ButtonStyle _actionButtonStyle({
    required Color backgroundColor,
    required Color foregroundColor,
    Size minimumSize = const Size(56, 56),
  }) {
    return FilledButton.styleFrom(
      backgroundColor: backgroundColor,
      foregroundColor: foregroundColor,
      minimumSize: minimumSize,
      padding: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(minimumSize.height / 2),
      ),
    );
  }

  void _handleTextChanged() {
    if (_isApplyingDraft) {
      return;
    }
    final hasText = widget.controller.text.trim().isNotEmpty;
    final slashQuery = _slashQuery;
    if (_hasText != hasText ||
        slashQuery != null ||
        _slashCommandErrorText != null) {
      setState(() {
        _hasText = hasText;
        if (slashQuery != null) {
          final commands = _filteredSlashCommands(slashQuery);
          if (_selectedSlashCommandIndex >= commands.length) {
            _selectedSlashCommandIndex = 0;
          }
        } else {
          _selectedSlashCommandIndex = 0;
          _slashCommandErrorText = null;
        }
      });
    }
    _emitDraftChanged();
  }

  String? get _slashQuery {
    final text = widget.controller.text;
    final selection = widget.controller.selection;
    if (!selection.isValid || !selection.isCollapsed) {
      return null;
    }
    if (!text.startsWith('/')) {
      return null;
    }
    if (text.contains(RegExp(r'\s'))) {
      return null;
    }
    return slashQueryForComposerText(text, selectionValid: true);
  }

  List<SlashCommand> get _slashCommands {
    return buildSlashCommands(widget.slashCommandContext);
  }

  List<SlashCommand> _filteredSlashCommands(String query) {
    return filterSlashCommands(_slashCommands, query);
  }

  KeyEventResult _handleComposerKeyEvent(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
      return KeyEventResult.ignored;
    }
    final query = _slashQuery;
    if (query == null) {
      return KeyEventResult.ignored;
    }
    final commands = _filteredSlashCommands(query);
    final key = event.logicalKey;
    if (key == LogicalKeyboardKey.arrowDown || key == LogicalKeyboardKey.arrowUp) {
      if (commands.isEmpty) return KeyEventResult.handled;
      final delta = key == LogicalKeyboardKey.arrowDown ? 1 : -1;
      setState(() {
        _selectedSlashCommandIndex =
            (_selectedSlashCommandIndex + delta) % commands.length;
        if (_selectedSlashCommandIndex < 0) {
          _selectedSlashCommandIndex += commands.length;
        }
        _slashCommandErrorText = null;
      });
      return KeyEventResult.handled;
    }
    if (key == LogicalKeyboardKey.escape) {
      widget.controller.clear();
      setState(() {
        _selectedSlashCommandIndex = 0;
        _slashCommandErrorText = null;
      });
      return KeyEventResult.handled;
    }
    if (key == LogicalKeyboardKey.tab && commands.isNotEmpty) {
      final command =
          commands[_selectedSlashCommandIndex.clamp(0, commands.length - 1)];
      final completed = '${command.slash} ';
      widget.controller.value = TextEditingValue(
        text: completed,
        selection: TextSelection.collapsed(offset: completed.length),
      );
      return KeyEventResult.handled;
    }
    return KeyEventResult.ignored;
  }

  Future<void> _selectHighlightedSlashCommand() async {
    final query = _slashQuery;
    if (query == null) {
      return;
    }
    final commands = _filteredSlashCommands(query);
    if (commands.isEmpty) {
      setState(() {
        _slashCommandErrorText = 'Unknown slash command.';
      });
      return;
    }
    final index = _selectedSlashCommandIndex.clamp(0, commands.length - 1);
    await _selectSlashCommand(commands[index]);
  }

  Future<void> _selectSlashCommand(SlashCommand command) async {
    if (!command.isEnabled) {
      setState(() {
        _slashCommandErrorText = command.disabledReason ??
            'This command is unavailable in the current context.';
      });
      return;
    }
    setState(() {
      _slashCommandErrorText = null;
      _selectedSlashCommandIndex = 0;
    });
    switch (command.actionKind) {
      case SlashCommandActionKind.insertText:
        widget.controller.text = command.payload;
        widget.controller.selection = TextSelection.collapsed(
          offset: widget.controller.text.length,
        );
        _composerFocusNode.requestFocus();
        break;
      case SlashCommandActionKind.sendMessage:
      case SlashCommandActionKind.openPanel:
      case SlashCommandActionKind.route:
      case SlashCommandActionKind.backend:
      case SlashCommandActionKind.callback:
        widget.controller.clear();
        await widget.onSlashCommand(command.id, command.payload);
        break;
      case SlashCommandActionKind.disabled:
        break;
    }
  }

  Future<void> _toggleRecording() async {
    if (_isRecording) {
      await _stopRecordingAndSend();
      return;
    }
    await _startRecording();
  }

  Future<void> _openAttachmentPicker() async {
    final supportsImages = widget.imageAttachmentsEnabled;
    final supportsFiles = widget.fileAttachmentsEnabled;
    if (!supportsImages && !supportsFiles) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('This server does not currently accept attachments.'),
        ),
      );
      return;
    }

    final choice = await showModalBottomSheet<_AttachmentSourceAction>(
      context: context,
      backgroundColor: const Color(0xFF191B1F),
      builder: (context) {
        return SafeArea(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              const ListTile(
                title: Text('Add attachment'),
                subtitle: Text('Stage it in the composer before sending'),
              ),
              if (supportsImages)
                ListTile(
                  leading: const Icon(Icons.photo_library_outlined),
                  title: const Text('Photo library'),
                  subtitle: const Text('Preview an image and add instructions'),
                  onTap: () =>
                      Navigator.of(context).pop(_AttachmentSourceAction.image),
                ),
              if (supportsFiles)
                ListTile(
                  leading: const Icon(Icons.insert_drive_file_outlined),
                  title: const Text('Browse files'),
                  subtitle: const Text(
                    'Attach documents, CAD (.dxf/.dwg), archives, code, or images',
                  ),
                  onTap: () =>
                      Navigator.of(context).pop(_AttachmentSourceAction.file),
                ),
            ],
          ),
        );
      },
    );

    if (!mounted || choice == null) {
      return;
    }

    switch (choice) {
      case _AttachmentSourceAction.image:
        await _pickImage();
        break;
      case _AttachmentSourceAction.file:
        await _pickDocument();
        break;
    }
  }

  Future<void> _pickImage() async {
    if (!widget.imageAttachmentsEnabled) {
      _showImageAttachmentsDisabledSnackBar();
      return;
    }
    try {
      final pickedImages = await _imagePicker.pickMultiImage(imageQuality: 90);
      if (pickedImages.isEmpty || !mounted) {
        return;
      }
      final attachments = <_PendingAttachmentDraft>[];
      for (final picked in pickedImages) {
        final attachment = await _prepareImageAttachmentDraft(
          file: picked,
          name: picked.name,
        );
        if (attachment != null) {
          attachments.add(attachment);
        }
      }
      if (attachments.isEmpty) {
        return;
      }
      _appendPendingAttachments(attachments);
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$error')));
    }
  }

  Future<void> _pickDocument() async {
    try {
      final result = await FilePicker.platform.pickFiles(
        type: FileType.any,
        allowMultiple: true,
        withData: kIsWeb,
      );
      if (result == null || !mounted) {
        return;
      }
      final attachments = <_PendingAttachmentDraft>[];
      var skippedImageCount = 0;
      for (final file in result.files) {
        final xFile = file.xFile;
        final kind = _resolveAttachmentKind(
          fileName: file.name,
          mimeType: xFile.mimeType,
        );
        if (kind == _AttachmentDraftKind.image &&
            !widget.imageAttachmentsEnabled) {
          skippedImageCount += 1;
          continue;
        }
        if (kind == _AttachmentDraftKind.image) {
          final attachment = await _prepareImageAttachmentDraft(
            file: xFile,
            name: file.name,
            initialBytes: file.bytes,
          );
          if (attachment != null) {
            attachments.add(attachment);
          }
          continue;
        }
        attachments.add(
          _PendingAttachmentDraft(
            file: xFile,
            name: file.name,
            kind: kind,
            sizeBytes: await _resolvePickedFileSize(file: file, xFile: xFile),
          ),
        );
      }
      if (attachments.isEmpty) {
        if (skippedImageCount > 0) {
          _showImageAttachmentsDisabledSnackBar();
          return;
        }
        throw Exception(
          'The selected files are not accessible on this device.',
        );
      }
      _appendPendingAttachments(attachments);
      if (skippedImageCount > 0) {
        _showImageAttachmentsDisabledSnackBar();
      }
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$error')));
    }
  }

  Future<void> _confirmCancelRecording() async {
    if (!_isRecording) {
      return;
    }

    final shouldDiscard = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          title: const Text('Discard voice note?'),
          content: const Text(
            'This recording will be deleted and will not be sent to Codex.',
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('Keep recording'),
            ),
            FilledButton(
              onPressed: () => Navigator.of(context).pop(true),
              child: const Text('Discard'),
            ),
          ],
        );
      },
    );

    if (shouldDiscard == true) {
      await _discardRecording();
    }
  }

  Future<void> _startRecording() async {
    if (_isRecording || widget.isBusy || _isSubmittingAttachments) {
      return;
    }

    try {
      await widget.onBeginRecording();
      await _audioRecorder.start();
      _recordingStopwatch = Stopwatch()..start();
      _recordingTicker?.cancel();
      _recordingTicker = Timer.periodic(const Duration(seconds: 1), (_) {
        if (mounted) {
          setState(() {});
        }
      });
      setState(() {
        _isRecording = true;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$error')));
    }
  }

  Future<void> _stopRecordingAndSend() async {
    if (!_isRecording) {
      return;
    }

    final revision = ++_submissionRevision;
    final prompt = widget.controller.text.trim();
    final sendAudio = widget.onSendAudio;
    final sendAttachments = widget.onSendAttachments;
    final updateOriginDraft = widget.onBackgroundDraftChanged;
    final originOptions = widget.draft.codexRunOptions;
    final stagedAttachments = List<_PendingAttachmentDraft>.from(
      _pendingAttachments,
    );
    final recorder = _audioRecorder;
    _audioRecorder = widget.audioRecorderFactory();
    _recordingTicker?.cancel();
    _recordingStopwatch?.stop();
    _recordingStopwatch = null;
    setState(() { _isRecording = false; _isSubmittingAttachments = true; });
    XFile? stoppedFile;
    try {
      stoppedFile = await recorder.stop();
    } catch (error) {
      if (mounted && revision == _submissionRevision) {
        setState(() { _isSubmittingAttachments = false; });
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('No se pudo finalizar el audio: $error')));
      }
      return;
    } finally {
      // Release this recorder before saving can overlap a new recording.
      try { await recorder.dispose(); } catch (_) { /* Keep a successfully stopped audio available for saving. */ }
    }

    final audioFile = stoppedFile;
    if (mounted && revision == _submissionRevision) {
      setState(() { _isRecording = false; });
    }

    if (audioFile == null) {
      if (mounted && revision == _submissionRevision) {
        setState(() { _isSubmittingAttachments = false; });
      }
      return;
    }

    if (mounted && revision == _submissionRevision) {
      setState(() {
        _isSubmittingAttachments = true;
      });
    }

    var didSend = false;
    var usedAttachmentsFlow = false;
    try {
      if (stagedAttachments.isNotEmpty) {
        usedAttachmentsFlow = true;
        var audioName = 'voice-note.m4a';
        try {
          final resolvedName = audioFile.name.trim();
          if (resolvedName.isNotEmpty) {
            audioName = resolvedName;
          }
        } catch (_) {
          audioName = 'voice-note.m4a';
        }
        final audioAttachment = _PendingAttachmentDraft(
          file: audioFile,
          name: audioName,
          kind: _AttachmentDraftKind.audio,
        );
        final attachments = <_PendingAttachmentDraft>[
          ...stagedAttachments,
          audioAttachment,
        ];
        didSend = await sendAttachments(
          attachments,
          prompt: prompt.isEmpty ? null : prompt,
        );
      } else {
        didSend = await sendAudio(
          audioFile,
          message: prompt.isEmpty ? null : prompt,
        );
      }
    } catch (_) {
      didSend = false;
    } finally {
      if (didSend) await recorder.cleanup(audioFile);
    }
    if (!mounted || revision != _submissionRevision) {
      updateOriginDraft?.call(_ComposerDraft(
        text: didSend ? '' : prompt, codexRunOptions: originOptions,
        attachments: didSend ? const [] : [
          ...stagedAttachments,
          _PendingAttachmentDraft(file: audioFile, name: audioFile.name, kind: _AttachmentDraftKind.audio),
        ],
      ));
      return;
    }
    setState(() {
      _isSubmittingAttachments = false;
    });
    if (didSend) {
      setState(() {
        _pendingAttachments.clear();
        _attachmentsExpanded = true;
      });
      if (widget.controller.text.trim() == prompt) widget.controller.clear();
      _emitDraftChanged();
      return;
    }
    setState(() {
      _pendingAttachments.add(_PendingAttachmentDraft(
        file: audioFile, name: audioFile.name, kind: _AttachmentDraftKind.audio));
    });
    _emitDraftChanged();
    if (usedAttachmentsFlow) { return; }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Voice note send failed.'),
        duration: Duration(seconds: 2),
      ),
    );
  }

  Future<void> _handlePrimaryAction() async {
    if (_isSubmittingAttachments) {
      return;
    }
    if (_slashQuery != null) {
      await _selectHighlightedSlashCommand();
      return;
    }
    if (_pendingAttachments.isNotEmpty) {
      final attachments = List<_PendingAttachmentDraft>.from(
        _pendingAttachments,
      );
      final prompt = widget.controller.text.trim();
      final revision = ++_submissionRevision;
      if (mounted) {
        setState(() {
          _isSubmittingAttachments = true;
        });
      }
      final didSend = await _sendPendingAttachments(
        attachments,
        prompt: prompt.isEmpty ? null : prompt,
      );
      if (!mounted || revision != _submissionRevision) {
        return;
      }
      if (didSend) {
        setState(() {
          _pendingAttachments.clear();
          _isSubmittingAttachments = false;
        });
        if (widget.controller.text.trim() == prompt) widget.controller.clear();
        _emitDraftChanged();
      } else {
        setState(() {
          _isSubmittingAttachments = false;
        });
      }
      return;
    }

    await widget.onSend();
  }

  Future<void> _discardRecording() async {
    if (!_isRecording) {
      return;
    }

    final recorder = _audioRecorder;
    _audioRecorder = widget.audioRecorderFactory();
    _recordingTicker?.cancel();
    _recordingStopwatch?.stop();
    await recorder.cancel();
    await recorder.dispose();

    _recordingStopwatch = null;
    if (mounted) {
      setState(() {
        _isRecording = false;
      });
    }
  }

  void _removePendingAttachment(_PendingAttachmentDraft attachment) {
    setState(() {
      _pendingAttachments.removeWhere(
        (item) => item.identityKey == attachment.identityKey,
      );
    });
    _emitDraftChanged();
  }

  void _setPendingAttachmentRole(
    _PendingAttachmentDraft attachment,
    ProjectAssetRole? role,
  ) {
    final index = _pendingAttachments.indexWhere(
      (item) => item.identityKey == attachment.identityKey,
    );
    if (index < 0) {
      return;
    }
    setState(() {
      _pendingAttachments[index] = _pendingAttachments[index].copyWith(
        projectAssetRole: role,
      );
    });
    _emitDraftChanged();
  }

  void _clearPendingAttachments() {
    if (_pendingAttachments.isEmpty) {
      return;
    }
    setState(() {
      _pendingAttachments.clear();
      _attachmentsExpanded = true;
    });
    _emitDraftChanged();
  }

  void _toggleAttachmentsExpanded() {
    if (_pendingAttachments.isEmpty) {
      return;
    }
    setState(() {
      _attachmentsExpanded = !_attachmentsExpanded;
    });
  }

  bool _appendPendingAttachments(List<_PendingAttachmentDraft> attachments) {
    if (attachments.isEmpty || !mounted) {
      return false;
    }

    final existingPaths =
        _pendingAttachments.map((item) => item.identityKey).toSet();
    final uniqueAttachments = attachments
        .where((attachment) => !existingPaths.contains(attachment.identityKey))
        .toList();
    if (uniqueAttachments.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Those attachments are already in the tray.'),
          duration: Duration(seconds: 1),
        ),
      );
      return false;
    }

    setState(() {
      _pendingAttachments.addAll(uniqueAttachments);
      _attachmentsExpanded = true;
    });
    _emitDraftChanged();
    return true;
  }

  Future<_PendingAttachmentDraft?> _prepareImageAttachmentDraft({
    required XFile file,
    required String name,
    Uint8List? initialBytes,
  }) async {
    final originalBytes = initialBytes ?? await file.readAsBytes();
    if (!mounted) {
      return null;
    }
    final result = await Navigator.of(context).push<_ImageEditorResult>(
      MaterialPageRoute<_ImageEditorResult>(
        fullscreenDialog: true,
        builder: (context) {
          return _ImageEditorScreen(imageBytes: originalBytes, fileName: name);
        },
      ),
    );
    if (!mounted) {
      return null;
    }
    if (result == null) {
      return null;
    }

    final selectedBytes = result.bytes ?? originalBytes;
    final selectedName = result.fileName ?? name;
    final selectedFile = result.bytes == null
        ? file
        : XFile.fromData(
            selectedBytes,
            name: selectedName,
            mimeType: 'image/png',
            path: selectedName,
          );
    return _PendingAttachmentDraft(
      file: selectedFile,
      name: selectedName,
      kind: _AttachmentDraftKind.image,
      sizeBytes: selectedBytes.length,
      previewBytes: selectedBytes,
    );
  }

  Future<int?> _resolvePickedFileSize({
    required PlatformFile file,
    required XFile xFile,
  }) async {
    if (file.size > 0) {
      return file.size;
    }
    try {
      final length = await xFile.length();
      return length > 0 ? length : null;
    } catch (_) {
      return null;
    }
  }

  bool _canAcceptPastedImages() {
    return mounted &&
        _composerFocusNode.hasFocus &&
        widget.imageAttachmentsEnabled &&
        !widget.isBusy &&
        !_isSubmittingAttachments &&
        !_isRecording;
  }

  Future<bool> _sendPendingAttachments(
    List<_PendingAttachmentDraft> attachments, {
    String? prompt,
  }) async {
    final sanitizedAttachments = _filterDisallowedImageAttachments(attachments);
    if (sanitizedAttachments.isEmpty) {
      if (mounted) {
        _showImageAttachmentsDisabledSnackBar();
      }
      return false;
    }

    try {
      final didSend = await widget.onSendAttachments(
        sanitizedAttachments,
        prompt: prompt,
      );
      if (!mounted) {
        return didSend;
      }
      if (!didSend) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Attachment send failed. Draft kept for retry.'),
            duration: Duration(seconds: 2),
          ),
        );
        return false;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Attachment job accepted.'),
          duration: Duration(seconds: 1),
        ),
      );
      return true;
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Attachment send failed. Draft kept for retry. $error',
            ),
            duration: const Duration(seconds: 2),
          ),
        );
      }
      return false;
    }
  }

  void _resetRecorderForSessionChange() {
    if (_isRecording) {
      unawaited(_audioRecorder.cancel());
    }
    _recordingTicker?.cancel();
    _recordingTicker = null;
    _recordingStopwatch = null;
    _audioRecorder.dispose();
    _audioRecorder = widget.audioRecorderFactory();
    if (mounted) {
      setState(() {
        _isRecording = false;
      });
    } else {
      _isRecording = false;
    }
  }

  void _applyDraft(_ComposerDraft draft, {required bool notifyParent}) {
    final nextText = draft.text;
    if (widget.controller.text != nextText) {
      _isApplyingDraft = true;
      try {
        widget.controller.value = TextEditingValue(
          text: nextText,
          selection: TextSelection.collapsed(offset: nextText.length),
        );
      } finally {
        _isApplyingDraft = false;
      }
    }

    final nextAttachments = _filterDisallowedImageAttachments(
      draft.attachments,
    );
    if (mounted) {
      setState(() {
        _hasText = nextText.trim().isNotEmpty;
        _pendingAttachments
          ..clear()
          ..addAll(nextAttachments);
        if (_pendingAttachments.isEmpty) {
          _attachmentsExpanded = true;
        }
      });
    } else {
      _hasText = nextText.trim().isNotEmpty;
      _pendingAttachments
        ..clear()
        ..addAll(nextAttachments);
    }

    if (notifyParent) {
      _emitDraftChanged();
    }
  }

  void _emitDraftChanged() {
    widget.onDraftChanged(
      _ComposerDraft(
        text: widget.controller.text,
        attachments: List<_PendingAttachmentDraft>.from(_pendingAttachments),
        codexRunOptions: widget.draft.codexRunOptions,
      ),
    );
  }

  bool _sameDraftAttachments(
    List<_PendingAttachmentDraft> left,
    List<_PendingAttachmentDraft> right,
  ) {
    if (identical(left, right)) {
      return true;
    }
    if (left.length != right.length) {
      return false;
    }
    for (var index = 0; index < left.length; index += 1) {
      if (left[index].identityKey != right[index].identityKey) {
        return false;
      }
    }
    return true;
  }

  Future<void> _handlePastedImages(
    List<ClipboardImagePastePayload> images,
  ) async {
    if (images.isEmpty || !mounted) {
      return;
    }
    if (!widget.imageAttachmentsEnabled) {
      _showImageAttachmentsDisabledSnackBar();
      return;
    }

    final attachments = <_PendingAttachmentDraft>[];
    for (final image in images) {
      final attachment = await _prepareImageAttachmentDraft(
        file: XFile.fromData(
          image.bytes,
          name: image.fileName,
          mimeType: image.mimeType,
          path: image.fileName,
        ),
        name: image.fileName,
        initialBytes: image.bytes,
      );
      if (attachment != null) {
        attachments.add(attachment);
      }
    }

    if (attachments.isEmpty) {
      return;
    }

    _appendPendingAttachments(attachments);
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          attachments.length == 1
              ? 'Image pasted into the attachment tray.'
              : '${attachments.length} images pasted into the attachment tray.',
        ),
        duration: const Duration(seconds: 1),
      ),
    );
  }

  List<_PendingAttachmentDraft> _filterDisallowedImageAttachments(
    List<_PendingAttachmentDraft> attachments,
  ) {
    if (widget.imageAttachmentsEnabled) {
      return List<_PendingAttachmentDraft>.from(attachments);
    }
    return attachments.where((attachment) => !attachment.isImage).toList();
  }

  void _showImageAttachmentsDisabledSnackBar() {
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Image attachments are disabled on this server.'),
        duration: Duration(seconds: 2),
      ),
    );
  }

  String _composerHintText() {
    if (_pendingAttachments.isEmpty) {
      return 'Escribí un mensaje · / para comandos';
    }
    if (_pendingAttachments.length == 1 && _pendingAttachments.first.isAudio) {
      return 'Add text for this voice note';
    }
    if (_pendingAttachments.length == 1 && _pendingAttachments.first.isVideo) {
      return 'Add text for this video';
    }
    if (_pendingAttachments.length == 1 && _pendingAttachments.first.isImage) {
      return 'Add text for this image';
    }
    if (_pendingAttachments.length == 1 && _pendingAttachments.first.isCad) {
      return 'Add instructions for this CAD file';
    }
    return 'Add text for these attachments';
  }

  _AttachmentDraftKind _resolveAttachmentKind({
    required String fileName,
    String? mimeType,
  }) {
    final normalizedMimeType = mimeType?.trim().toLowerCase();
    if (isCadAttachmentDraftInput(fileName: fileName, mimeType: mimeType)) {
      return _AttachmentDraftKind.cad;
    }
    if (normalizedMimeType != null && normalizedMimeType.startsWith('image/')) {
      return _AttachmentDraftKind.image;
    }
    if (isVideoAttachmentDraftInput(fileName: fileName, mimeType: mimeType)) {
      return _AttachmentDraftKind.video;
    }
    if (isAudioAttachmentDraftInput(fileName: fileName, mimeType: mimeType)) {
      return _AttachmentDraftKind.audio;
    }
    final normalizedName = fileName.toLowerCase();
    if (_looksLikeImagePath(normalizedName)) {
      return _AttachmentDraftKind.image;
    }
    return _AttachmentDraftKind.file;
  }

  bool _looksLikeImagePath(String value) {
    return value.endsWith('.bmp') ||
        value.endsWith('.gif') ||
        value.endsWith('.jpeg') ||
        value.endsWith('.jpg') ||
        value.endsWith('.png') ||
        value.endsWith('.tif') ||
        value.endsWith('.tiff') ||
        value.endsWith('.webp');
  }

  String _formatDuration() {
    final elapsed = _recordingStopwatch?.elapsed ?? Duration.zero;
    final minutes = elapsed.inMinutes.toString().padLeft(2, '0');
    final seconds = (elapsed.inSeconds % 60).toString().padLeft(2, '0');
    return '$minutes:$seconds';
  }

  void _showVoiceUnavailableMessage() {
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(SnackBar(content: Text(widget.voiceStatusText)));
  }
}

enum _AttachmentDraftKind { image, audio, video, cad, file }

enum _AttachmentSourceAction { image, file }

class _PendingAttachmentDraft {
  const _PendingAttachmentDraft({
    required this.file,
    required this.name,
    required this.kind,
    this.sizeBytes,
    this.previewBytes,
    this.projectAssetRole,
  });

  final XFile file;
  final String name;
  final _AttachmentDraftKind kind;
  final int? sizeBytes;
  final Uint8List? previewBytes;
  final ProjectAssetRole? projectAssetRole;

  bool get isImage => kind == _AttachmentDraftKind.image;

  bool get isAudio => kind == _AttachmentDraftKind.audio;

  bool get isVideo => kind == _AttachmentDraftKind.video;

  bool get isCad => kind == _AttachmentDraftKind.cad;

  String get badgeLabel {
    if (isImage) {
      return 'Image';
    }
    if (isAudio) {
      return 'Audio';
    }
    if (isVideo) {
      return 'Video';
    }
    if (isCad) {
      return 'CAD';
    }
    return 'File';
  }

  String get identityKey => '${kind.name}:$name:${sizeBytes ?? 0}';

  _PendingAttachmentDraft copyWith({ProjectAssetRole? projectAssetRole}) {
    return _PendingAttachmentDraft(
      file: file,
      name: name,
      kind: kind,
      sizeBytes: sizeBytes,
      previewBytes: previewBytes,
      projectAssetRole: projectAssetRole,
    );
  }
}

enum _RenameChatDraftKind { manual, generatedText, generatedAudio }

class _RenameChatDraft {
  const _RenameChatDraft._({
    required this.kind,
    this.title,
    this.instructions,
    this.audioFile,
  });

  factory _RenameChatDraft.manual(String title) {
    return _RenameChatDraft._(kind: _RenameChatDraftKind.manual, title: title);
  }

  factory _RenameChatDraft.generatedText(String? instructions) {
    return _RenameChatDraft._(
      kind: _RenameChatDraftKind.generatedText,
      instructions: instructions,
    );
  }

  factory _RenameChatDraft.generatedAudio({
    required XFile audioFile,
    String? instructions,
  }) {
    return _RenameChatDraft._(
      kind: _RenameChatDraftKind.generatedAudio,
      instructions: instructions,
      audioFile: audioFile,
    );
  }

  final _RenameChatDraftKind kind;
  final String? title;
  final String? instructions;
  final XFile? audioFile;
}

class _RenameChatSheet extends StatefulWidget {
  const _RenameChatSheet({
    required this.initialTitle,
    required this.voiceEnabled,
    required this.voiceStatusText,
    required this.audioRecorderFactory,
    required this.onBeginRecording,
  });

  final String initialTitle;
  final bool voiceEnabled;
  final String voiceStatusText;
  final AudioNoteRecorder Function() audioRecorderFactory;
  final Future<void> Function() onBeginRecording;

  @override
  State<_RenameChatSheet> createState() => _RenameChatSheetState();
}

class _RenameChatSheetState extends State<_RenameChatSheet> {
  late final TextEditingController _manualTitleController;
  late final TextEditingController _instructionsController;
  late AudioNoteRecorder _audioRecorder;
  _RenameChatMode _mode = _RenameChatMode.manual;
  XFile? _recordedAudio;
  Stopwatch? _recordingStopwatch;
  Timer? _recordingTicker;
  bool _isRecording = false;
  bool _isSubmitting = false;
  bool _audioReturnedToCaller = false;

  @override
  void initState() {
    super.initState();
    _manualTitleController = TextEditingController(text: widget.initialTitle);
    _instructionsController = TextEditingController();
    _audioRecorder = widget.audioRecorderFactory();
  }

  @override
  void dispose() {
    _recordingTicker?.cancel();
    _manualTitleController.dispose();
    _instructionsController.dispose();
    if (_isRecording) {
      unawaited(_audioRecorder.cancel());
    }
    final recordedAudio = _recordedAudio;
    if (recordedAudio != null && !_audioReturnedToCaller) {
      unawaited(_audioRecorder.cleanup(recordedAudio));
    }
    unawaited(_audioRecorder.dispose());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final bottomInset = MediaQuery.viewInsetsOf(context).bottom;
    return SafeArea(
      top: false,
      child: SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(20, 8, 20, 20 + bottomInset),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Row(
              children: <Widget>[
                const Expanded(
                  child: Text(
                    'Renombrar chat',
                    style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
                  ),
                ),
                IconButton(
                  onPressed:
                      _isSubmitting ? null : () => Navigator.of(context).pop(),
                  icon: const Icon(Icons.close_rounded),
                  tooltip: 'Close',
                ),
              ],
            ),
            const SizedBox(height: 14),
            SegmentedButton<_RenameChatMode>(
              segments: const <ButtonSegment<_RenameChatMode>>[
                ButtonSegment<_RenameChatMode>(
                  value: _RenameChatMode.manual,
                  icon: Icon(Icons.edit_outlined),
                  label: Text('Manual'),
                ),
                ButtonSegment<_RenameChatMode>(
                  value: _RenameChatMode.generated,
                  icon: Icon(Icons.auto_awesome_outlined),
                  label: Text('Suggest'),
                ),
              ],
              selected: <_RenameChatMode>{_mode},
              onSelectionChanged: _isSubmitting
                  ? null
                  : (selection) {
                      setState(() {
                        _mode = selection.first;
                      });
                    },
            ),
            const SizedBox(height: 18),
            if (_mode == _RenameChatMode.manual)
              TextField(
                controller: _manualTitleController,
                autofocus: true,
                maxLength: 120,
                minLines: 1,
                maxLines: 2,
                textInputAction: TextInputAction.done,
                onSubmitted: (_) => _submit(),
                decoration: const InputDecoration(
                  labelText: 'Chat name',
                  border: OutlineInputBorder(),
                ),
              )
            else
              Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  TextField(
                    controller: _instructionsController,
                    maxLength: 2000,
                    minLines: 3,
                    maxLines: 6,
                    decoration: const InputDecoration(
                      labelText: 'Title instructions',
                      hintText: 'Make it about the release plan',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  const SizedBox(height: 10),
                  _buildVoiceTitleControls(),
                ],
              ),
            const SizedBox(height: 18),
            FilledButton.icon(
              onPressed: _isSubmitting ? null : _submit,
              icon: Icon(
                _mode == _RenameChatMode.manual
                    ? Icons.check_rounded
                    : Icons.auto_awesome_rounded,
              ),
              label: Text(
                _mode == _RenameChatMode.manual ? 'Save name' : 'Generate name',
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildVoiceTitleControls() {
    final recordedAudio = _recordedAudio;
    if (_isRecording) {
      return Row(
        children: <Widget>[
          Expanded(
            child: _VoiceStatusCard(
              icon: Icons.mic_rounded,
              title: 'Recording',
              subtitle: 'Speak the title direction',
              color: AppPalette.accent,
              trailing: _StatusPill(
                label: _formatRenameRecordingDuration(),
                backgroundColor: const Color(0xFF0B3D25),
                foregroundColor: const Color(0xFFB7F5CF),
              ),
              titleMaxLines: 1,
              subtitleMaxLines: 1,
            ),
          ),
          const SizedBox(width: 10),
          FilledButton(
            onPressed: _stopRecording,
            style: FilledButton.styleFrom(
              minimumSize: const Size(52, 52),
              padding: EdgeInsets.zero,
            ),
            child: const Icon(Icons.stop_rounded),
          ),
        ],
      );
    }

    if (recordedAudio != null) {
      return Row(
        children: <Widget>[
          const Expanded(
            child: _VoiceStatusCard(
              icon: Icons.graphic_eq_rounded,
              title: 'Voice instruction ready',
              subtitle: 'It will be transcribed before naming',
              color: Color(0xFF55D6BE),
              titleMaxLines: 1,
              subtitleMaxLines: 1,
            ),
          ),
          const SizedBox(width: 10),
          IconButton.filledTonal(
            onPressed: _discardRecordedAudio,
            icon: const Icon(Icons.delete_outline_rounded),
            tooltip: 'Discard voice instruction',
          ),
        ],
      );
    }

    return OutlinedButton.icon(
      onPressed: _isSubmitting ? null : _startRecording,
      icon: Icon(
        widget.voiceEnabled ? Icons.mic_rounded : Icons.mic_off_rounded,
      ),
      label: Text(
        widget.voiceEnabled
            ? 'Record title instruction'
            : widget.voiceStatusText,
        overflow: TextOverflow.ellipsis,
      ),
    );
  }

  Future<void> _startRecording() async {
    if (!widget.voiceEnabled) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(widget.voiceStatusText)));
      return;
    }
    if (_isRecording || _isSubmitting) {
      return;
    }

    try {
      await _discardRecordedAudio();
      await widget.onBeginRecording();
      await _audioRecorder.start();
      _recordingStopwatch = Stopwatch()..start();
      _recordingTicker?.cancel();
      _recordingTicker = Timer.periodic(const Duration(seconds: 1), (_) {
        if (mounted) {
          setState(() {});
        }
      });
      setState(() {
        _isRecording = true;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$error')));
    }
  }

  Future<void> _stopRecording() async {
    if (!_isRecording) {
      return;
    }

    final audioFile = await _audioRecorder.stop();
    _recordingTicker?.cancel();
    _recordingStopwatch?.stop();
    _recordingStopwatch = null;
    if (!mounted) {
      return;
    }
    setState(() {
      _isRecording = false;
      _recordedAudio = audioFile;
    });
  }

  Future<void> _discardRecordedAudio() async {
    final audioFile = _recordedAudio;
    if (audioFile == null) {
      return;
    }
    _recordedAudio = null;
    await _audioRecorder.cleanup(audioFile);
    if (mounted) {
      setState(() {});
    }
  }

  void _submit() {
    if (_isRecording) {
      return;
    }

    setState(() {
      _isSubmitting = true;
    });

    if (_mode == _RenameChatMode.manual) {
      final title = _manualTitleController.text.trim();
      if (title.isEmpty) {
        setState(() {
          _isSubmitting = false;
        });
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('Enter a chat name.')));
        return;
      }
      Navigator.of(context).pop(_RenameChatDraft.manual(title));
      return;
    }

    final instructions = _instructionsController.text.trim();
    final audioFile = _recordedAudio;
    if (audioFile != null) {
      _audioReturnedToCaller = true;
      Navigator.of(context).pop(
        _RenameChatDraft.generatedAudio(
          audioFile: audioFile,
          instructions: instructions.isEmpty ? null : instructions,
        ),
      );
      return;
    }

    Navigator.of(context).pop(
      _RenameChatDraft.generatedText(
        instructions.isEmpty ? null : instructions,
      ),
    );
  }

  String _formatRenameRecordingDuration() {
    final elapsed = _recordingStopwatch?.elapsed ?? Duration.zero;
    final minutes = elapsed.inMinutes.remainder(60).toString().padLeft(2, '0');
    final seconds = elapsed.inSeconds.remainder(60).toString().padLeft(2, '0');
    return '$minutes:$seconds';
  }
}

Color _colorFromHex(String value) {
  final normalized = value.trim().replaceFirst('#', '');
  if (normalized.length != 6) {
    return const Color(0xFF55D6BE);
  }
  final parsed = int.tryParse(normalized, radix: 16);
  if (parsed == null) {
    return const Color(0xFF55D6BE);
  }
  return Color(0xFF000000 | parsed);
}

Color _environmentBadgeColor(BridgeEnvironmentIdentity identity) {
  return switch (identity.environment.toLowerCase()) {
    'dev' => const Color(0xFF38BDF8),
    'prod' => const Color(0xFF55D6BE),
    _ => _colorFromHex(identity.color),
  };
}

String _presetLabel(AgentPreset preset) {
  return switch (preset) {
    AgentPreset.solo => 'Solo',
    AgentPreset.review => 'Review',
    AgentPreset.triad => 'Triad',
    AgentPreset.supervisor => 'Supervisor',
  };
}

class _AgentProfilePill extends StatelessWidget {
  const _AgentProfilePill({required this.label, required this.color});

  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(6),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Container(
            width: 6,
            height: 6,
            decoration: BoxDecoration(color: color, shape: BoxShape.circle),
          ),
          const SizedBox(width: 6),
          Flexible(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              softWrap: false,
              style: TextStyle(
                fontSize: 11.5,
                fontWeight: FontWeight.w600,
                color: color,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _EnvironmentIdentityBadge extends StatelessWidget {
  const _EnvironmentIdentityBadge({required this.identity});

  final BridgeEnvironmentIdentity identity;

  @override
  Widget build(BuildContext context) {
    final color = _environmentBadgeColor(identity);
    final foreground =
        ThemeData.estimateBrightnessForColor(color) == Brightness.dark
            ? Colors.white
            : const Color(0xFF0E0F11);
    final environment = identity.environment.toLowerCase();
    final label = identity.environment.toUpperCase();
    final details = <String>[
      if (environment == 'dev' && identity.stageId != null) identity.stageId!,
      if (environment == 'dev' && identity.branch != null) identity.branch!,
      if (environment == 'dev' && identity.backendUrl.isNotEmpty)
        identity.backendUrl,
    ];
    final runtime = identity.stageRuntime;
    final runtimeParts = <String>[
      if (runtime?.health != null) 'health ${runtime!.health}',
      if (runtime?.port != null) 'port ${runtime!.port}',
      if (runtime?.lastRestartAt != null) 'restart ${runtime!.lastRestartAt}',
      if (runtime?.lastHealthcheckAt != null)
        'checked ${runtime!.lastHealthcheckAt}',
      if (runtime?.url != null) 'source ${runtime!.url}',
    ];
    return Semantics(
      label:
          'Environment $label ${details.join(' ')} ${runtimeParts.join(' ')}',
      child: Container(
        key: const ValueKey<String>('environment-identity-badge'),
        padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
        decoration: BoxDecoration(
          color: color,
          borderRadius: BorderRadius.circular(6),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Container(
              width: 7,
              height: 7,
              decoration: BoxDecoration(
                color: foreground.withValues(alpha: 0.85),
                shape: BoxShape.circle,
              ),
            ),
            const SizedBox(width: 7),
            Text(
              label,
              style: TextStyle(
                color: foreground,
                fontSize: 12,
                fontWeight: FontWeight.w900,
                letterSpacing: 0,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ProdUpdateStatusBanner extends StatelessWidget {
  const _ProdUpdateStatusBanner({
    required this.status,
    required this.onAcknowledge,
    required this.onForce,
  });

  final ProdUpdateStatus status;
  final VoidCallback onAcknowledge;
  final VoidCallback onForce;

  @override
  Widget build(BuildContext context) {
    final color = switch (status.state) {
      'failed' => const Color(0xFFFF6B6B),
      'updated_pending_ack' => const Color(0xFF55D6BE),
      'auto_update_eligible' => const Color(0xFFFFC857),
      'updating' => const Color(0xFF8FEAFF),
      _ => const Color(0xFFF59E0B),
    };
    return Container(
      key: const ValueKey<String>('prod-update-status-banner'),
      width: double.infinity,
      margin: const EdgeInsets.fromLTRB(12, 8, 12, 0),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: Color.alphaBlend(
          color.withValues(alpha: 0.18),
          const Color(0xFF191B1F),
        ),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: color.withValues(alpha: 0.55)),
      ),
      child: Wrap(
        spacing: 10,
        runSpacing: 8,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: <Widget>[
          Icon(Icons.system_update_alt, color: color, size: 18),
          Text(
            _prodUpdateStatusLabel(status),
            style: const TextStyle(
              color: Colors.white,
              fontWeight: FontWeight.w800,
            ),
          ),
          if (status.blockers.isNotEmpty)
            Text(
              status.blockers.join(', '),
              style: const TextStyle(color: Color(0xFFDCE5FF), fontSize: 12),
            ),
          if (status.state == 'updated_pending_ack')
            TextButton.icon(
              onPressed: onAcknowledge,
              icon: const Icon(Icons.check_circle_outline),
              label: const Text('Acknowledge'),
            ),
          if (status.state == 'waiting_for_idle' || status.state == 'failed')
            TextButton.icon(
              onPressed: onForce,
              icon: const Icon(Icons.warning_amber_outlined),
              label: const Text('Force'),
            ),
        ],
      ),
    );
  }
}

String _prodUpdateStatusLabel(ProdUpdateStatus status) {
  final version = status.updateVersion ?? status.preparedUpdateId ?? 'update';
  return switch (status.state) {
    'waiting_for_idle' => 'PROD update waiting for idle: $version',
    'auto_update_eligible' => 'PROD update ready: $version',
    'updating' => 'PROD update running: $version',
    'updated_pending_ack' => 'PROD update applied: $version',
    'failed' => 'PROD update failed: $version',
    _ => 'PROD update ${status.state}: $version',
  };
}

class _ProdUpdateForceDialog extends StatefulWidget {
  const _ProdUpdateForceDialog({required this.updateId});

  final String updateId;

  @override
  State<_ProdUpdateForceDialog> createState() => _ProdUpdateForceDialogState();
}

class _ProdUpdateForceDialogState extends State<_ProdUpdateForceDialog> {
  late final TextEditingController _controller = TextEditingController();

  String get _expected => 'FORCE PROD UPDATE ${widget.updateId}';

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Force PROD Update'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(_expected),
          const SizedBox(height: 12),
          TextField(
            controller: _controller,
            decoration: const InputDecoration(labelText: 'Confirmation'),
            onChanged: (_) => setState(() {}),
          ),
        ],
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancelar'),
        ),
        FilledButton(
          onPressed: _controller.text == _expected
              ? () => Navigator.of(context).pop(_controller.text)
              : null,
          child: const Text('Force'),
        ),
      ],
    );
  }
}

class NewProjectFactoryDraft {
  const NewProjectFactoryDraft({
    required this.name,
    required this.businessType,
    required this.primaryGoal,
    required this.platforms,
    required this.backend,
    required this.frontendStrategy,
    required this.logoMode,
    required this.visualReferencePaths,
    required this.referenceImages,
  });

  final String name;
  final String businessType;
  final String primaryGoal;
  final List<String> platforms;
  final String backend;
  final String frontendStrategy;
  final String logoMode;
  final List<String> visualReferencePaths;
  final List<XFile> referenceImages;
}

class _NewProjectBasics {
  const _NewProjectBasics({
    required this.title,
    required this.adminEmails,
  });

  final String title;
  final List<String> adminEmails;
}

class _ProjectCreationModeDialog extends StatelessWidget {
  const _ProjectCreationModeDialog({required this.defaultMode});

  final String defaultMode;

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Create a project'),
      content: const Text(
        'Choose a technical scaffold or continue with the existing product intake.',
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancelar'),
        ),
        OutlinedButton.icon(
          key: const Key('new-project-scaffold-mode'),
          onPressed: () => Navigator.of(context).pop('scaffold'),
          icon: const Icon(Icons.account_tree_outlined),
          label: const Text('Scaffold'),
        ),
        FilledButton.icon(
          autofocus: defaultMode == 'product',
          onPressed: () => Navigator.of(context).pop('product'),
          icon: const Icon(Icons.rocket_launch_outlined),
          label: const Text('Build product'),
        ),
      ],
    );
  }
}

class ProjectScaffoldDialog extends StatefulWidget {
  const ProjectScaffoldDialog({super.key, required this.options});

  final ProjectFactoryOptions options;

  @override
  State<ProjectScaffoldDialog> createState() => _ProjectScaffoldDialogState();
}

class _ProjectScaffoldDialogState extends State<ProjectScaffoldDialog> {
  final TextEditingController _nameController = TextEditingController();
  final TextEditingController _githubOwnerController = TextEditingController();
  final TextEditingController _adminEmailController = TextEditingController();
  String? _preset = 'expo-sveltekit-fastapi';
  String _mobile = 'react_native_expo';
  String _web = 'sveltekit';
  String _api = 'fastapi';
  String _cloudflare = 'provision_scaffold';
  String _aws = 'none';
  bool _previewProtected = false;
  String? _errorText;

  @override
  void initState() {
    super.initState();
    final presets = widget.options.stackPresets;
    if (presets.isNotEmpty) {
      final recommended = presets.firstWhere(
        (item) => item['recommended'] == true,
        orElse: () => presets.first,
      );
      _applyPreset(recommended);
    }
    if (widget.options.cloudflareModes.isNotEmpty) {
      _cloudflare = widget.options.cloudflareModes.contains(_cloudflare)
          ? _cloudflare
          : widget.options.cloudflareModes.first;
    }
    if (widget.options.awsReadinessModes.isNotEmpty) {
      _aws = widget.options.awsReadinessModes.first;
    }
  }

  @override
  void dispose() {
    _nameController.dispose();
    _githubOwnerController.dispose();
    _adminEmailController.dispose();
    super.dispose();
  }

  List<String> _providerIds(String kind) {
    final values =
        widget.options.targetProviders[kind] ?? const <Map<String, dynamic>>[];
    return values
        .map((item) => item['id']?.toString() ?? '')
        .where((item) => item.isNotEmpty)
        .toList(growable: false);
  }

  void _applyPreset(Map<String, dynamic> preset) {
    _preset = preset['id']?.toString();
    _mobile = preset['mobile']?.toString() ?? _mobile;
    _web = preset['web']?.toString() ?? _web;
    _api = preset['api']?.toString() ?? _api;
  }

  void _submit() {
    final name = _nameController.text.trim();
    final email = _adminEmailController.text.trim().toLowerCase();
    if (name.isEmpty) {
      setState(() => _errorText = 'Project name is required.');
      return;
    }
    if (_previewProtected &&
        !RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(email)) {
      setState(() => _errorText = 'A valid admin email is required.');
      return;
    }
    Navigator.of(context).pop(
      ProjectScaffoldDraftRequest(
        name: name,
        stackPreset: _preset,
        mobileProvider: _mobile,
        webProvider: _web,
        apiProvider: _api,
        cloudflareMode: _cloudflare,
        awsReadinessMode: _aws,
        githubOwner: _githubOwnerController.text.trim(),
        previewProtected: _previewProtected,
        initialAdminEmail: _previewProtected ? email : null,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final presets = widget.options.stackPresets;
    final githubOwnerRequired =
        widget.options.scaffold['github_owner_required'] == true;
    return AlertDialog(
      title: const Text('Technical scaffold'),
      content: SizedBox(
        width: 520,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              const Text(
                'Creates a neutral, buildable foundation. Product domain, UX, auth, roles, navigation and data are intentionally left pending.',
              ),
              const SizedBox(height: 16),
              TextField(
                key: const Key('scaffold-name'),
                controller: _nameController,
                autofocus: true,
                decoration: InputDecoration(
                  labelText: 'Project name',
                  errorText:
                      _errorText?.contains('name') == true ? _errorText : null,
                ),
              ),
              if (presets.isNotEmpty)
                DropdownButtonFormField<String>(
                  key: const Key('scaffold-preset'),
                  initialValue: _preset,
                  decoration: const InputDecoration(labelText: 'Stack preset'),
                  items: presets
                      .map(
                        (item) => DropdownMenuItem<String>(
                          value: item['id']?.toString(),
                          child: Text(item['id']?.toString() ?? ''),
                        ),
                      )
                      .toList(),
                  onChanged: (value) {
                    final selected = presets.firstWhere(
                      (item) => item['id'] == value,
                      orElse: () => const <String, dynamic>{},
                    );
                    setState(() => _applyPreset(selected));
                  },
                ),
              _providerDropdown('Mobile', 'mobile', _mobile,
                  (value) => setState(() => _mobile = value)),
              _providerDropdown(
                  'Web', 'web', _web, (value) => setState(() => _web = value)),
              _providerDropdown(
                  'API', 'api', _api, (value) => setState(() => _api = value)),
              _stringDropdown(
                'Cloudflare',
                widget.options.cloudflareModes,
                _cloudflare,
                (value) => setState(() => _cloudflare = value),
              ),
              _stringDropdown(
                'AWS readiness',
                widget.options.awsReadinessModes,
                _aws,
                (value) => setState(() => _aws = value),
              ),
              if (githubOwnerRequired)
                TextField(
                  key: const Key('scaffold-github-owner'),
                  controller: _githubOwnerController,
                  decoration: const InputDecoration(
                    labelText: 'GitHub owner',
                  ),
                ),
              if (_cloudflare == 'provision_scaffold')
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Protect preview'),
                  subtitle: const Text('Requires one initial admin email.'),
                  value: _previewProtected,
                  onChanged: (value) =>
                      setState(() => _previewProtected = value),
                ),
              if (_previewProtected)
                TextField(
                  key: const Key('scaffold-admin-email'),
                  controller: _adminEmailController,
                  keyboardType: TextInputType.emailAddress,
                  decoration: InputDecoration(
                    labelText: 'Initial admin email',
                    errorText: _errorText?.contains('email') == true
                        ? _errorText
                        : null,
                  ),
                ),
            ],
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancelar'),
        ),
        FilledButton(
          key: const Key('scaffold-review'),
          onPressed: _submit,
          child: const Text('Review scaffold'),
        ),
      ],
    );
  }

  Widget _providerDropdown(
    String label,
    String kind,
    String value,
    ValueChanged<String> onChanged,
  ) {
    return _stringDropdown(label, _providerIds(kind), value, onChanged);
  }

  Widget _stringDropdown(
    String label,
    List<String> values,
    String value,
    ValueChanged<String> onChanged,
  ) {
    if (values.isEmpty) {
      return const SizedBox.shrink();
    }
    final selected = values.contains(value) ? value : values.first;
    return DropdownButtonFormField<String>(
      initialValue: selected,
      decoration: InputDecoration(labelText: label),
      items: values
          .map((item) => DropdownMenuItem(value: item, child: Text(item)))
          .toList(),
      onChanged: (next) {
        if (next != null) {
          setState(() => _preset = null);
          onChanged(next);
        }
      },
    );
  }
}

class ProjectScaffoldConfirmationDialog extends StatelessWidget {
  const ProjectScaffoldConfirmationDialog({super.key, required this.draft});

  final ProjectScaffoldDraft draft;

  @override
  Widget build(BuildContext context) {
    final targets = draft.manifest['targets'] as Map<String, dynamic>? ??
        const <String, dynamic>{};
    final remoteEffects =
        draft.contractPreview['remoteEffects'] as List<dynamic>? ??
            const <dynamic>[];
    final skippedProductWork =
        draft.contractPreview['skippedProductWork'] as List<dynamic>? ??
            const <dynamic>[];
    return AlertDialog(
      title: const Text('Confirm technical scaffold'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text('Mobile: ${_providerName(targets['mobile'])}'),
            Text('Web: ${_providerName(targets['web'])}'),
            Text('API: ${_providerName(targets['api'])}'),
            const SizedBox(height: 12),
            const Text('Authorized remote effects:'),
            if (remoteEffects.isEmpty)
              const Text('None')
            else
              ...remoteEffects.map(
                (effect) => Text(
                  '- ${effect is Map<String, dynamic> ? effect['provider'] : effect}',
                ),
              ),
            const SizedBox(height: 12),
            const Text('Product work intentionally skipped:'),
            ...skippedProductWork.map((item) => Text('- $item')),
            const SizedBox(height: 12),
            const Text(
              'This run will not infer product requirements, start Domain Factory or UX, create D1, apply Terraform, publish an APK, or register an installable app.',
            ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(false),
          child: const Text('Back'),
        ),
        FilledButton(
          key: const Key('scaffold-confirm'),
          onPressed: draft.readyForConfirmation
              ? () => Navigator.of(context).pop(true)
              : null,
          child: const Text('Create scaffold'),
        ),
      ],
    );
  }

  String _providerName(Object? target) {
    return target is Map<String, dynamic>
        ? target['provider']?.toString() ?? 'none'
        : 'none';
  }
}

class ProjectScaffoldResultDialog extends StatelessWidget {
  const ProjectScaffoldResultDialog({
    super.key,
    required this.job,
    this.onRetry,
    this.onStartProduct,
  });

  final ProjectScaffoldJob job;
  final Future<void> Function()? onRetry;
  final Future<void> Function()? onStartProduct;

  @override
  Widget build(BuildContext context) {
    final ready = job.status == 'scaffold_ready';
    final result = job.result ?? const <String, dynamic>{};
    final apiDeployment = result['apiDeployment'] is Map<String, dynamic>
        ? result['apiDeployment'] as Map<String, dynamic>
        : const <String, dynamic>{};
    final awsReadiness = result['awsReadiness'] is Map<String, dynamic>
        ? result['awsReadiness'] as Map<String, dynamic>
        : const <String, dynamic>{};
    return AlertDialog(
      title: Text(ready ? 'Scaffold ready' : 'Scaffold needs attention'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            const Text('Creation mode: Scaffold'),
            SelectableText(job.workspacePath),
            if (apiDeployment.isNotEmpty)
              Text(
                'API deployment: ${apiDeployment['status'] ?? 'not requested'}',
              ),
            if (awsReadiness.isNotEmpty)
              Text(
                'AWS readiness: ${awsReadiness['mode'] ?? 'none'} (Terraform apply disabled)',
              ),
            if (job.resources.isNotEmpty) ...<Widget>[
              const Divider(),
              const Text('Resources and links'),
              ...job.resources.map(_resourceTile),
            ],
            const SizedBox(height: 12),
            ...job.phases.map(
              (phase) => ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: Icon(
                  phase.status == 'completed'
                      ? Icons.check_circle_outline
                      : phase.status == 'blocked'
                          ? Icons.error_outline
                          : Icons.hourglass_empty,
                ),
                title: Text(phase.name.replaceAll('_', ' ')),
                subtitle: phase.message.isEmpty ? null : Text(phase.message),
              ),
            ),
            if (job.blockers.isNotEmpty) ...<Widget>[
              const Divider(),
              ...job.blockers.map(
                (item) => Text(
                  '${item['message'] ?? item['code']}\n${item['nextAction'] ?? ''}',
                ),
              ),
            ],
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Close'),
        ),
        if (onRetry != null)
          OutlinedButton(onPressed: onRetry, child: const Text('Reintentar')),
        if (onStartProduct != null)
          FilledButton(
            key: const Key('scaffold-start-product'),
            onPressed: onStartProduct,
            child: const Text('Start Product'),
          ),
      ],
    );
  }

  Widget _resourceTile(Map<String, dynamic> resource) {
    final label = resource['kind']?.toString() ?? 'resource';
    final value = resource['url']?.toString() ??
        resource['workspacePath']?.toString() ??
        resource['id']?.toString() ??
        '';
    final uri = Uri.tryParse(value);
    final launchable = uri != null &&
        (uri.scheme == 'https' ||
            uri.scheme == 'http' ||
            uri.scheme == 'codex');
    return ListTile(
      dense: true,
      contentPadding: EdgeInsets.zero,
      title: Text(label.replaceAll('_', ' ')),
      subtitle: value.isEmpty ? null : SelectableText(value),
      trailing: launchable
          ? IconButton(
              tooltip: 'Open link',
              icon: const Icon(Icons.open_in_new),
              onPressed: () => launchUrl(
                uri,
                mode: LaunchMode.externalApplication,
              ),
            )
          : null,
    );
  }
}

class ProjectScaffoldProgressDialog extends StatefulWidget {
  const ProjectScaffoldProgressDialog({
    super.key,
    required this.initialJob,
    required this.pollJob,
    this.pollInterval = const Duration(seconds: 1),
  });

  final ProjectScaffoldJob initialJob;
  final Future<ProjectScaffoldJob> Function(String jobId) pollJob;
  final Duration pollInterval;

  @override
  State<ProjectScaffoldProgressDialog> createState() =>
      _ProjectScaffoldProgressDialogState();
}

class _ProjectScaffoldProgressDialogState
    extends State<ProjectScaffoldProgressDialog> {
  late ProjectScaffoldJob _job;
  Timer? _timer;
  String? _error;
  bool _polling = false;

  @override
  void initState() {
    super.initState();
    _job = widget.initialJob;
    _schedule();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  void _schedule() {
    if (_job.isTerminal) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) Navigator.of(context).pop(_job);
      });
      return;
    }
    _timer = Timer(widget.pollInterval, _poll);
  }

  Future<void> _poll() async {
    if (_polling || !mounted) return;
    _polling = true;
    try {
      final next = await widget.pollJob(_job.scaffoldJobId);
      if (!mounted) return;
      setState(() {
        _job = next;
        _error = null;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() => _error = 'Could not refresh scaffold status. $error');
    } finally {
      _polling = false;
      if (mounted) _schedule();
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Creating technical scaffold'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          const LinearProgressIndicator(),
          const SizedBox(height: 16),
          Text(_job.currentPhase.replaceAll('_', ' ')),
          if (_error != null) ...<Widget>[
            const SizedBox(height: 8),
            Text(_error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
        ],
      ),
    );
  }
}

class _NewProjectBasicsDialog extends StatefulWidget {
  const _NewProjectBasicsDialog();

  @override
  State<_NewProjectBasicsDialog> createState() =>
      _NewProjectBasicsDialogState();
}

class _NewProjectBasicsDialogState extends State<_NewProjectBasicsDialog> {
  final TextEditingController _titleController = TextEditingController();
  final TextEditingController _emailController = TextEditingController();
  final List<String> _adminEmails = <String>[];
  String? _errorText;

  @override
  void dispose() {
    _titleController.dispose();
    _emailController.dispose();
    super.dispose();
  }

  String _normalizedEmail(String value) => value.trim().toLowerCase();

  bool get _canSubmit =>
      _titleController.text.trim().isNotEmpty && _adminEmails.isNotEmpty;

  bool _looksLikeEmail(String value) {
    return RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(value);
  }

  void _addEmail() {
    final email = _normalizedEmail(_emailController.text);
    if (!_looksLikeEmail(email)) {
      setState(() {
        _errorText = 'Enter a valid admin email.';
      });
      return;
    }
    if (_adminEmails.contains(email)) {
      _emailController.clear();
      setState(() {
        _errorText = null;
      });
      return;
    }
    setState(() {
      _adminEmails.add(email);
      _emailController.clear();
      _errorText = null;
    });
  }

  void _submit() {
    final pendingEmail = _emailController.text.trim();
    if (pendingEmail.isNotEmpty) {
      _addEmail();
      if (_emailController.text.trim().isNotEmpty) {
        return;
      }
    }
    final title = _titleController.text.trim();
    if (title.isEmpty) {
      setState(() {
        _errorText = 'Project title is required.';
      });
      return;
    }
    if (_adminEmails.isEmpty) {
      setState(() {
        _errorText = 'Add at least one admin email.';
      });
      return;
    }
    Navigator.of(context).pop(
      _NewProjectBasics(
        title: title,
        adminEmails: List<String>.unmodifiable(_adminEmails),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('New project'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            TextField(
              controller: _titleController,
              autofocus: true,
              maxLength: 80,
              textInputAction: TextInputAction.next,
              onChanged: (_) {
                setState(() {
                  if (_errorText != null && _errorText!.contains('title')) {
                    _errorText = null;
                  }
                });
              },
              decoration: InputDecoration(
                labelText: 'Project title',
                errorText: _errorText != null && _errorText!.contains('title')
                    ? _errorText
                    : null,
              ),
            ),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Expanded(
                  child: TextField(
                    controller: _emailController,
                    keyboardType: TextInputType.emailAddress,
                    textInputAction: TextInputAction.done,
                    decoration: InputDecoration(
                      labelText: 'Admin email',
                      errorText:
                          _errorText != null && !_errorText!.contains('title')
                              ? _errorText
                              : null,
                    ),
                    onSubmitted: (_) => _addEmail(),
                  ),
                ),
                const SizedBox(width: 8),
                IconButton(
                  onPressed: _addEmail,
                  icon: const Icon(Icons.add),
                  tooltip: 'Add admin email',
                ),
              ],
            ),
            if (_adminEmails.isNotEmpty) ...<Widget>[
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: _adminEmails.map((email) {
                  return InputChip(
                    label: Text(email),
                    onDeleted: () {
                      setState(() {
                        _adminEmails.remove(email);
                      });
                    },
                  );
                }).toList(),
              ),
            ],
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancelar'),
        ),
        FilledButton(
          onPressed: _canSubmit ? _submit : null,
          child: const Text('Start'),
        ),
      ],
    );
  }
}

class ProjectFactoryGuidedIntakeCard extends StatefulWidget {
  const ProjectFactoryGuidedIntakeCard({
    super.key,
    required this.intake,
    required this.onAnswer,
    required this.onPreview,
    this.onConfirm,
  });

  final ProjectFactoryGuidedIntake intake;
  final Future<void> Function(String questionId, Object? value) onAnswer;
  final Future<void> Function() onPreview;
  final Future<void> Function()? onConfirm;

  @override
  State<ProjectFactoryGuidedIntakeCard> createState() =>
      _ProjectFactoryGuidedIntakeCardState();
}

class _ProjectFactoryGuidedIntakeCardState
    extends State<ProjectFactoryGuidedIntakeCard> {
  final Map<String, TextEditingController> _controllers =
      <String, TextEditingController>{};

  @override
  void dispose() {
    for (final controller in _controllers.values) {
      controller.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Row(
              children: <Widget>[
                const Icon(Icons.route_outlined),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'Guided intake',
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                _StatusPill(
                  label: widget.intake.status.replaceAll('_', ' '),
                  backgroundColor: widget.intake.isBlocked
                      ? const Color(0xFF3A2714)
                      : const Color(0xFF143A32),
                  foregroundColor: widget.intake.isBlocked
                      ? const Color(0xFFFFD9A3)
                      : const Color(0xFF8FF5DE),
                ),
              ],
            ),
            if (widget.intake.missingFields.isNotEmpty) ...<Widget>[
              const SizedBox(height: 10),
              ...widget.intake.missingFields.map(
                (field) => Text(
                  field['message']?.toString() ?? field['field'].toString(),
                  style: const TextStyle(color: Color(0xFFFFD27D)),
                ),
              ),
            ],
            const SizedBox(height: 12),
            ...widget.intake.questions.map(_buildQuestion),
            if (widget.intake.contractPreview != null) ...<Widget>[
              const SizedBox(height: 12),
              _buildPreview(widget.intake.contractPreview!),
            ],
            if (widget.intake.blockers.isNotEmpty) ...<Widget>[
              const SizedBox(height: 12),
              Text('Blockers', style: theme.textTheme.titleSmall),
              const SizedBox(height: 6),
              ...widget.intake.blockers.map(
                (blocker) => Text(
                  '${blocker['scope']}: ${blocker['message']}',
                  style: TextStyle(
                    color: blocker['external'] == true
                        ? const Color(0xFFFFD27D)
                        : theme.colorScheme.error,
                  ),
                ),
              ),
            ],
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: <Widget>[
                OutlinedButton.icon(
                  onPressed: widget.onPreview,
                  icon: const Icon(Icons.fact_check_outlined),
                  label: const Text('Preview contract'),
                ),
                if (widget.onConfirm != null)
                  FilledButton.icon(
                    onPressed: widget.onConfirm,
                    icon: const Icon(Icons.check_circle_outline),
                    label: const Text('Confirm build'),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildQuestion(Map<String, dynamic> question) {
    final id = question['id']?.toString() ?? '';
    final options = _projectFactoryMapList(question['options']);
    final controller =
        _controllers.putIfAbsent(id, () => TextEditingController());
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Text(
            question['title']?.toString() ?? id,
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 4),
          Text(question['prompt']?.toString() ?? ''),
          if (options.isNotEmpty) ...<Widget>[
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: options.map((option) {
                return ActionChip(
                  label: Text(
                    option['recommended'] == true
                        ? '${option['label']} (recommended)'
                        : option['label']?.toString() ?? '',
                  ),
                  onPressed: () => widget.onAnswer(id, option['value']),
                );
              }).toList(),
            ),
          ],
          const SizedBox(height: 8),
          TextField(
            controller: controller,
            decoration: const InputDecoration(
              labelText: 'Answer',
              prefixIcon: Icon(Icons.edit_outlined),
            ),
            onSubmitted: (value) => widget.onAnswer(id, value),
          ),
          Align(
            alignment: Alignment.centerRight,
            child: TextButton(
              onPressed: () => widget.onAnswer(id, controller.text),
              child: const Text('Save answer'),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildPreview(Map<String, dynamic> preview) {
    final decisions = _projectFactoryMap(preview['decisions']);
    final defaults = _projectFactoryMap(preview['defaults']);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: const Color(0xFF191B1F),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: const Color(0xFF2F323A)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            const Text(
              'Contract preview',
              style: TextStyle(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            Text('Name: ${decisions['name'] ?? ''}'),
            Text(
                'Platforms: ${(decisions['platforms'] as List?)?.join(', ') ?? ''}'),
            Text('Preview: ${defaults['previewUrl'] ?? ''}'),
          ],
        ),
      ),
    );
  }
}

class NewProjectFactoryDialog extends StatefulWidget {
  const NewProjectFactoryDialog({
    super.key,
    required this.options,
    this.onOpenHistory,
  });

  final ProjectFactoryOptions options;
  final Future<void> Function()? onOpenHistory;

  @override
  State<NewProjectFactoryDialog> createState() =>
      NewProjectFactoryDialogState();
}

class NewProjectFactoryDialogState extends State<NewProjectFactoryDialog> {
  final TextEditingController _nameController = TextEditingController();
  final TextEditingController _goalController = TextEditingController();
  final TextEditingController _visualReferencesController =
      TextEditingController();
  final List<XFile> _referenceImages = <XFile>[];
  late String _businessType;
  late String _backend;
  late String _frontendStrategy;
  late String _logoMode;
  late Set<String> _platforms;

  @override
  void initState() {
    super.initState();
    _businessType = widget.options.businessTypes.isNotEmpty
        ? widget.options.businessTypes.first
        : 'other';
    _backend = widget.options.defaultBackend;
    _frontendStrategy = widget.options.defaultFrontendStrategy;
    _logoMode = widget.options.logoModes.isNotEmpty
        ? widget.options.logoModes.first
        : 'generate';
    _platforms = widget.options.defaultPlatforms.toSet();
  }

  @override
  void dispose() {
    _nameController.dispose();
    _goalController.dispose();
    _visualReferencesController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final businessTypes = widget.options.businessTypes.isNotEmpty
        ? widget.options.businessTypes
        : <String>['other'];
    final backends = widget.options.backends.isNotEmpty
        ? widget.options.backends
        : <String>['fastapi'];
    final logoModes = widget.options.logoModes.isNotEmpty
        ? widget.options.logoModes
        : <String>['generate'];
    final platforms = widget.options.platforms.isNotEmpty
        ? widget.options.platforms
        : <String>['ios', 'android', 'web'];
    final frontendStrategies = widget.options.frontendStrategies.isNotEmpty
        ? widget.options.frontendStrategies
        : const <Map<String, dynamic>>[
            <String, dynamic>{
              'id': 'flutter',
              'display_name': 'Flutter',
              'project_kind': 'mobile_web',
            },
            <String, dynamic>{
              'id': 'svelte',
              'display_name': 'Svelte',
              'project_kind': 'web',
            },
          ];
    final strategyIds = frontendStrategies
        .map((strategy) => strategy['id'] as String? ?? '')
        .where((id) => id.isNotEmpty)
        .toList(growable: false);
    if (!strategyIds.contains(_frontendStrategy) && strategyIds.isNotEmpty) {
      _frontendStrategy = strategyIds.first;
    }
    final strategyBlocker = _frontendStrategy == 'svelte' &&
        (_platforms.contains('android') || _platforms.contains('ios'));
    return Padding(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Row(
            children: <Widget>[
              const Icon(Icons.create_new_folder_outlined),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  'New project',
                  style: theme.textTheme.titleLarge?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              if (widget.onOpenHistory != null)
                IconButton(
                  onPressed: widget.onOpenHistory,
                  icon: const Icon(Icons.history),
                  tooltip: 'Project history',
                ),
              IconButton(
                onPressed: () => Navigator.of(context).pop(),
                icon: const Icon(Icons.close),
                tooltip: 'Close',
              ),
            ],
          ),
          const SizedBox(height: 16),
          Expanded(
            child: SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  TextField(
                    controller: _nameController,
                    textInputAction: TextInputAction.next,
                    decoration: const InputDecoration(
                      labelText: 'Project name',
                      prefixIcon: Icon(Icons.drive_file_rename_outline),
                    ),
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: _businessType,
                    decoration: const InputDecoration(
                      labelText: 'Business type',
                      prefixIcon: Icon(Icons.business_center_outlined),
                    ),
                    items: businessTypes
                        .map(
                          (type) => DropdownMenuItem<String>(
                            value: type,
                            child: Text(type),
                          ),
                        )
                        .toList(),
                    onChanged: (value) {
                      if (value == null) {
                        return;
                      }
                      setState(() => _businessType = value);
                    },
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: _goalController,
                    maxLines: 3,
                    decoration: const InputDecoration(
                      labelText: 'Primary goal',
                      prefixIcon: Icon(Icons.flag_outlined),
                    ),
                  ),
                  const SizedBox(height: 16),
                  DropdownButtonFormField<String>(
                    initialValue: _frontendStrategy,
                    decoration: const InputDecoration(
                      labelText: 'Frontend',
                      prefixIcon: Icon(Icons.dashboard_customize_outlined),
                    ),
                    items: frontendStrategies
                        .map(
                          (strategy) => DropdownMenuItem<String>(
                            value: strategy['id'] as String? ?? 'flutter',
                            child: Text(
                              strategy['display_name'] as String? ??
                                  strategy['id'] as String? ??
                                  'flutter',
                            ),
                          ),
                        )
                        .toList(),
                    onChanged: (value) {
                      if (value == null) {
                        return;
                      }
                      setState(() => _frontendStrategy = value);
                    },
                  ),
                  if (strategyBlocker) ...<Widget>[
                    const SizedBox(height: 8),
                    Text(
                      'Svelte is web-only for now. Remove Android/iOS or choose Flutter for APK and installable preview.',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.error,
                      ),
                    ),
                  ],
                  const SizedBox(height: 16),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: platforms.map((platform) {
                      return FilterChip(
                        label: Text(platform),
                        selected: _platforms.contains(platform),
                        onSelected: (selected) {
                          setState(() {
                            if (selected) {
                              _platforms.add(platform);
                            } else if (_platforms.length > 1) {
                              _platforms.remove(platform);
                            }
                          });
                        },
                      );
                    }).toList(),
                  ),
                  const SizedBox(height: 16),
                  DropdownButtonFormField<String>(
                    initialValue: _backend,
                    decoration: const InputDecoration(
                      labelText: 'Backend',
                      prefixIcon: Icon(Icons.dns_outlined),
                    ),
                    items: backends
                        .map(
                          (backend) => DropdownMenuItem<String>(
                            value: backend,
                            child: Text(backend),
                          ),
                        )
                        .toList(),
                    onChanged: (value) {
                      if (value == null) {
                        return;
                      }
                      setState(() => _backend = value);
                    },
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: _logoMode,
                    decoration: const InputDecoration(
                      labelText: 'Logo',
                      prefixIcon: Icon(Icons.imagesearch_roller_outlined),
                    ),
                    items: logoModes
                        .map(
                          (mode) => DropdownMenuItem<String>(
                            value: mode,
                            child: Text(mode),
                          ),
                        )
                        .toList(),
                    onChanged: (value) {
                      if (value == null) {
                        return;
                      }
                      setState(() => _logoMode = value);
                    },
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: _visualReferencesController,
                    maxLines: 2,
                    decoration: const InputDecoration(
                      labelText: 'Visual reference paths',
                      prefixIcon: Icon(Icons.image_outlined),
                    ),
                  ),
                  const SizedBox(height: 12),
                  OutlinedButton.icon(
                    onPressed: _pickReferenceImages,
                    icon: const Icon(Icons.add_photo_alternate_outlined),
                    label: const Text('Attach reference images'),
                  ),
                  if (_referenceImages.isNotEmpty) ...<Widget>[
                    const SizedBox(height: 8),
                    ..._referenceImages.map(
                      (image) => ListTile(
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        leading: const Icon(Icons.image_outlined),
                        title: Text(image.name),
                        trailing: IconButton(
                          onPressed: () {
                            setState(() {
                              _referenceImages.remove(image);
                            });
                          },
                          icon: const Icon(Icons.close),
                          tooltip: 'Remove image',
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),
          FilledButton.icon(
            onPressed: strategyBlocker ? null : _submit,
            icon: const Icon(Icons.play_arrow_rounded),
            label: const Text('Create'),
          ),
        ],
      ),
    );
  }

  Future<void> _pickReferenceImages() async {
    final result = await FilePicker.platform.pickFiles(
      type: FileType.image,
      allowMultiple: true,
      withData: kIsWeb,
    );
    if (result == null || result.files.isEmpty) {
      return;
    }
    final picked = <XFile>[];
    for (final file in result.files) {
      final mimeType = _mimeTypeForReferenceImage(file.name);
      if (file.path != null && file.path!.isNotEmpty) {
        picked.add(XFile(file.path!, name: file.name, mimeType: mimeType));
        continue;
      }
      final bytes = file.bytes;
      if (bytes != null) {
        picked.add(XFile.fromData(bytes, name: file.name, mimeType: mimeType));
      }
    }
    if (picked.isEmpty) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not read selected images.')),
      );
      return;
    }
    setState(() {
      _referenceImages.addAll(picked);
    });
  }

  void _submit() {
    final name = _nameController.text.trim();
    final goal = _goalController.text.trim();
    if (name.isEmpty || goal.isEmpty || _platforms.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Name, goal, and platform are required.')),
      );
      return;
    }
    if (_frontendStrategy == 'svelte' &&
        (_platforms.contains('android') || _platforms.contains('ios'))) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Svelte is web-only for now. Remove Android/iOS or choose Flutter.',
          ),
        ),
      );
      return;
    }
    Navigator.of(context).pop(
      NewProjectFactoryDraft(
        name: name,
        businessType: _businessType,
        primaryGoal: goal,
        platforms: _platforms.toList(growable: false),
        backend: _backend,
        frontendStrategy: _frontendStrategy,
        logoMode: _logoMode,
        visualReferencePaths: _visualReferencesController.text
            .split(',')
            .map((item) => item.trim())
            .where((item) => item.isNotEmpty)
            .toList(growable: false),
        referenceImages: List<XFile>.unmodifiable(_referenceImages),
      ),
    );
  }
}

String? _mimeTypeForReferenceImage(String filename) {
  final suffix = filename.trim().toLowerCase().split('.').last;
  return switch (suffix) {
    'png' => 'image/png',
    'jpg' || 'jpeg' => 'image/jpeg',
    'webp' => 'image/webp',
    _ => null,
  };
}

List<Map<String, dynamic>> _projectFactoryMapList(Object? value) {
  if (value is! List) {
    return const <Map<String, dynamic>>[];
  }
  return value
      .whereType<Map>()
      .map((item) => item.map((key, value) => MapEntry(key.toString(), value)))
      .toList(growable: false);
}

Map<String, dynamic> _projectFactoryMap(Object? value) {
  if (value is Map<String, dynamic>) {
    return value;
  }
  if (value is Map) {
    return value.map((key, item) => MapEntry(key.toString(), item));
  }
  return const <String, dynamic>{};
}

typedef ProjectFactoryJobPoller = Future<ProjectFactoryJob> Function(
    String jobId);
typedef ProjectFactoryJobLister = Future<List<ProjectFactoryJobSummary>>
    Function();
typedef ProjectFactoryProjectPathOpener = Future<void> Function(
    String projectPath);
typedef WebPreviewLister = Future<List<WebPreview>> Function();
typedef WebPreviewInviteLister = Future<List<WebPreviewInvite>> Function(
    String previewId);
typedef WebPreviewInviteCreator = Future<WebPreviewInvite> Function(
  String previewId, {
  int? ttlSeconds,
  bool singleUse,
  String? email,
  String role,
});
typedef WebPreviewInviteMutator = Future<WebPreviewInvite> Function({
  required String previewId,
  required String inviteId,
});
typedef WebPreviewMutator = Future<WebPreview> Function({
  required String previewId,
  int? ttlSeconds,
  String? reason,
});
typedef WebPreviewUrlOpener = Future<void> Function(String url);

class ProjectFactoryHistoryDialog extends StatefulWidget {
  const ProjectFactoryHistoryDialog({
    super.key,
    required this.listJobs,
    required this.getJob,
    required this.onOpenProjectPath,
    this.listWebPreviews,
    this.listWebPreviewInvites,
    this.createWebPreviewInvite,
    this.resendWebPreviewInvite,
    this.expireWebPreviewInvite,
    this.revokeWebPreviewInvite,
    this.syncWebPreviewInvite,
    this.disableWebPreview,
    this.expireWebPreview,
    this.extendWebPreview,
    this.onOpenWebPreviewUrl,
  });

  final ProjectFactoryJobLister listJobs;
  final ProjectFactoryJobPoller getJob;
  final ProjectFactoryProjectPathOpener onOpenProjectPath;
  final WebPreviewLister? listWebPreviews;
  final WebPreviewInviteLister? listWebPreviewInvites;
  final WebPreviewInviteCreator? createWebPreviewInvite;
  final WebPreviewInviteMutator? resendWebPreviewInvite;
  final WebPreviewInviteMutator? expireWebPreviewInvite;
  final WebPreviewInviteMutator? revokeWebPreviewInvite;
  final WebPreviewInviteMutator? syncWebPreviewInvite;
  final WebPreviewMutator? disableWebPreview;
  final WebPreviewMutator? expireWebPreview;
  final WebPreviewMutator? extendWebPreview;
  final WebPreviewUrlOpener? onOpenWebPreviewUrl;

  @override
  State<ProjectFactoryHistoryDialog> createState() =>
      _ProjectFactoryHistoryDialogState();
}

class _ProjectFactoryHistoryDialogState
    extends State<ProjectFactoryHistoryDialog> {
  bool _loading = true;
  String? _error;
  List<ProjectFactoryJobSummary> _jobs = <ProjectFactoryJobSummary>[];

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final jobs = await widget.listJobs();
      if (!mounted) {
        return;
      }
      setState(() {
        _jobs = jobs;
        _loading = false;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _error = error.toString();
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Row(
        children: <Widget>[
          const Icon(Icons.history),
          const SizedBox(width: 12),
          const Expanded(child: Text('Project history')),
          if (widget.listWebPreviews != null)
            IconButton(
              onPressed: _openWebPreviews,
              icon: const Icon(Icons.language),
              tooltip: 'Web previews',
            ),
          IconButton(
            onPressed: _load,
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh',
          ),
        ],
      ),
      content: SizedBox(width: 620, child: _buildContent(context)),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Close'),
        ),
      ],
    );
  }

  Widget _buildContent(BuildContext context) {
    if (_loading) {
      return const SizedBox(
        height: 160,
        child: Center(child: CircularProgressIndicator()),
      );
    }
    if (_error != null) {
      return SizedBox(height: 160, child: Center(child: Text(_error!)));
    }
    if (_jobs.isEmpty) {
      return const SizedBox(
        height: 160,
        child: Center(child: Text('No project factory history')),
      );
    }
    return ConstrainedBox(
      constraints: const BoxConstraints(maxHeight: 520),
      child: ListView.separated(
        shrinkWrap: true,
        itemCount: _jobs.length,
        separatorBuilder: (_, __) => const Divider(height: 1),
        itemBuilder: (context, index) => _ProjectFactoryHistoryTile(
          job: _jobs[index],
          onWatch: () => _watchJob(_jobs[index]),
          onOpen: _jobs[index].isReady && _jobs[index].projectPath != null
              ? () => _openProject(_jobs[index].projectPath!)
              : null,
          onOpenPreview: _jobs[index].initialPreviewRelease.hasPreviewUrl
              ? (url) => _openPreviewUrl(url)
              : null,
        ),
      ),
    );
  }

  Future<void> _watchJob(ProjectFactoryJobSummary summary) async {
    final detail = await widget.getJob(summary.jobId);
    if (!mounted) {
      return;
    }
    final result = await showDialog<ProjectFactoryJob>(
      context: context,
      barrierDismissible: detail.isTerminal,
      builder: (context) => ProjectFactoryProgressDialog(
        initialJob: detail,
        pollJob: widget.getJob,
      ),
    );
    final targetPath = result?.targetPath;
    if (result != null && result.isReady && targetPath != null) {
      await _openProject(targetPath);
    }
    await _load();
  }

  Future<void> _openProject(String projectPath) async {
    await widget.onOpenProjectPath(projectPath);
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(const SnackBar(content: Text('Project workspace opened.')));
  }

  Future<void> _openPreviewUrl(String url) async {
    final callback = widget.onOpenWebPreviewUrl;
    if (callback != null) {
      await callback(url);
      return;
    }
    final uri = Uri.tryParse(url);
    if (uri == null) {
      return;
    }
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  Future<void> _openWebPreviews() async {
    final listWebPreviews = widget.listWebPreviews;
    if (listWebPreviews == null) {
      return;
    }
    await showDialog<void>(
      context: context,
      builder: (context) => WebPreviewPanelDialog(
        listWebPreviews: listWebPreviews,
        listInvites: widget.listWebPreviewInvites,
        createInvite: widget.createWebPreviewInvite,
        resendInvite: widget.resendWebPreviewInvite,
        expireInvite: widget.expireWebPreviewInvite,
        revokeInvite: widget.revokeWebPreviewInvite,
        syncInvite: widget.syncWebPreviewInvite,
        disablePreview: widget.disableWebPreview,
        expirePreview: widget.expireWebPreview,
        extendPreview: widget.extendWebPreview,
        onOpenUrl: widget.onOpenWebPreviewUrl,
      ),
    );
  }
}

class WebPreviewPanelDialog extends StatefulWidget {
  const WebPreviewPanelDialog({
    super.key,
    required this.listWebPreviews,
    this.listInvites,
    this.createInvite,
    this.resendInvite,
    this.expireInvite,
    this.revokeInvite,
    this.syncInvite,
    this.disablePreview,
    this.expirePreview,
    this.extendPreview,
    this.onOpenUrl,
  });

  final WebPreviewLister listWebPreviews;
  final WebPreviewInviteLister? listInvites;
  final WebPreviewInviteCreator? createInvite;
  final WebPreviewInviteMutator? resendInvite;
  final WebPreviewInviteMutator? expireInvite;
  final WebPreviewInviteMutator? revokeInvite;
  final WebPreviewInviteMutator? syncInvite;
  final WebPreviewMutator? disablePreview;
  final WebPreviewMutator? expirePreview;
  final WebPreviewMutator? extendPreview;
  final WebPreviewUrlOpener? onOpenUrl;

  @override
  State<WebPreviewPanelDialog> createState() => _WebPreviewPanelDialogState();
}

class _WebPreviewPanelDialogState extends State<WebPreviewPanelDialog> {
  bool _loading = true;
  String? _error;
  List<WebPreview> _previews = <WebPreview>[];

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final previews = await widget.listWebPreviews();
      if (!mounted) {
        return;
      }
      setState(() {
        _previews = previews;
        _loading = false;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _error = error.toString();
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Row(
        children: <Widget>[
          const Icon(Icons.language),
          const SizedBox(width: 12),
          const Expanded(child: Text('Web previews')),
          IconButton(
            onPressed: _load,
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh previews',
          ),
        ],
      ),
      content: SizedBox(width: 680, child: _buildContent(context)),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Close'),
        ),
      ],
    );
  }

  Widget _buildContent(BuildContext context) {
    if (_loading) {
      return const SizedBox(
        height: 180,
        child: Center(child: CircularProgressIndicator()),
      );
    }
    if (_error != null) {
      return SizedBox(height: 180, child: Center(child: Text(_error!)));
    }
    if (_previews.isEmpty) {
      return const SizedBox(
        height: 180,
        child: Center(child: Text('No web previews')),
      );
    }
    return ConstrainedBox(
      constraints: const BoxConstraints(maxHeight: 560),
      child: ListView.separated(
        shrinkWrap: true,
        itemCount: _previews.length,
        separatorBuilder: (_, __) => const SizedBox(height: 12),
        itemBuilder: (context, index) => _WebPreviewCard(
          preview: _previews[index],
          onOpen: _previews[index].isActive
              ? () => unawaited(_openPreview(_previews[index]))
              : null,
          onCopy: _previews[index].previewUrl.isEmpty
              ? null
              : () => unawaited(_copyPreviewAccessUrl(_previews[index])),
          onInvites: widget.listInvites == null
              ? null
              : () => _openInvites(_previews[index]),
          onExtend: widget.extendPreview == null
              ? null
              : () => _mutatePreview(
                    _previews[index],
                    widget.extendPreview,
                    ttlSeconds: 7 * 24 * 60 * 60,
                    reason: 'extended from mobile workbench',
                  ),
          onExpire: widget.expirePreview == null
              ? null
              : () => _mutatePreview(
                    _previews[index],
                    widget.expirePreview,
                    reason: 'expired from mobile workbench',
                  ),
          onDisable: widget.disablePreview == null
              ? null
              : () => _mutatePreview(
                    _previews[index],
                    widget.disablePreview,
                    reason: 'disabled from mobile workbench',
                  ),
        ),
      ),
    );
  }

  Future<void> _openUrl(String url) async {
    final callback = widget.onOpenUrl;
    if (callback != null) {
      await callback(url);
      return;
    }
    final uri = Uri.tryParse(url);
    if (uri == null) {
      return;
    }
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  Future<void> _openPreview(WebPreview preview) async {
    final url = await _previewAccessUrl(preview);
    await _openUrl(url);
  }

  Future<void> _copyPreviewAccessUrl(WebPreview preview) async {
    final url = await _previewAccessUrl(preview);
    if (!mounted) {
      return;
    }
    await _copyPreviewText(context, url);
  }

  Future<String> _previewAccessUrl(WebPreview preview) async {
    final listInvites = widget.listInvites;
    final createInvite = widget.createInvite;
    final resendInvite = widget.resendInvite;
    if (listInvites == null || (createInvite == null && resendInvite == null)) {
      return preview.previewUrl;
    }
    try {
      final invites = await listInvites(preview.previewId);
      final reusableInvites = invites
          .where((invite) => invite.canRefreshAccessUrl)
          .toList(growable: false);
      for (final invite in reusableInvites) {
        if (invite.hasInviteUrl) {
          return invite.inviteUrl!.trim();
        }
      }
      if (resendInvite != null && reusableInvites.isNotEmpty) {
        final invite = await resendInvite(
          previewId: preview.previewId,
          inviteId: reusableInvites.first.inviteId,
        );
        if (invite.hasInviteUrl) {
          return invite.inviteUrl!.trim();
        }
      }
      if (createInvite != null) {
        final invite = await createInvite(
          preview.previewId,
          ttlSeconds: 7 * 24 * 60 * 60,
          singleUse: false,
          role: 'admin',
        );
        if (invite.hasInviteUrl) {
          return invite.inviteUrl!.trim();
        }
      }
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Preview invite failed: $error')),
        );
      }
    }
    return preview.previewUrl;
  }

  Future<void> _openInvites(WebPreview preview) async {
    final listInvites = widget.listInvites;
    if (listInvites == null) {
      return;
    }
    await showDialog<void>(
      context: context,
      builder: (context) => WebPreviewInvitesDialog(
        preview: preview,
        listInvites: listInvites,
        createInvite: widget.createInvite,
        resendInvite: widget.resendInvite,
        expireInvite: widget.expireInvite,
        revokeInvite: widget.revokeInvite,
        syncInvite: widget.syncInvite,
      ),
    );
    await _load();
  }

  Future<void> _mutatePreview(
    WebPreview preview,
    WebPreviewMutator? mutator, {
    int? ttlSeconds,
    String? reason,
  }) async {
    if (mutator == null) {
      return;
    }
    try {
      await mutator(
        previewId: preview.previewId,
        ttlSeconds: ttlSeconds,
        reason: reason,
      );
      await _load();
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _error = error.toString();
      });
    }
  }
}

class _WebPreviewCard extends StatelessWidget {
  const _WebPreviewCard({
    required this.preview,
    required this.onOpen,
    required this.onCopy,
    required this.onInvites,
    required this.onExtend,
    required this.onExpire,
    required this.onDisable,
  });

  final WebPreview preview;
  final VoidCallback? onOpen;
  final VoidCallback? onCopy;
  final VoidCallback? onInvites;
  final VoidCallback? onExtend;
  final VoidCallback? onExpire;
  final VoidCallback? onDisable;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final resourceSummary = _resourceSummary(preview);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                Icon(_iconForWebPreviewStatus(preview.status)),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    preview.sourceApp.isEmpty
                        ? preview.previewId
                        : preview.sourceApp,
                    style: theme.textTheme.titleMedium,
                  ),
                ),
                Text(preview.status),
              ],
            ),
            const SizedBox(height: 8),
            if (preview.previewUrl.isNotEmpty) Text(preview.previewUrl),
            if (preview.healthUrl != null && preview.healthUrl!.isNotEmpty)
              Text('Health: ${preview.healthUrl}'),
            if (preview.expiresAt != null && preview.expiresAt!.isNotEmpty)
              Text('Expires: ${preview.expiresAt}'),
            if (preview.disabledAt != null && preview.disabledAt!.isNotEmpty)
              Text('Disabled: ${preview.disabledAt}'),
            if (preview.disabledReason != null &&
                preview.disabledReason!.isNotEmpty)
              Text('Reason: ${preview.disabledReason}'),
            if (preview.auditEvents.isNotEmpty)
              Text('Audit events: ${preview.auditEvents.length}'),
            if (resourceSummary.isNotEmpty) Text(resourceSummary),
            if (preview.inviteSyncSummary != null)
              Text(_inviteSyncSummary(preview.inviteSyncSummary!)),
            if (preview.status == 'apply_disabled')
              const Text(
                'Apply is disabled on the backend. Configure and enable web preview apply before publishing.',
              ),
            if (preview.error != null && preview.error!.isNotEmpty)
              Text(
                preview.error!,
                style: TextStyle(color: theme.colorScheme.error),
              ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              children: <Widget>[
                if (onOpen != null)
                  FilledButton.icon(
                    onPressed: onOpen,
                    icon: const Icon(Icons.open_in_browser),
                    label: const Text('Open preview'),
                  ),
                if (onCopy != null)
                  OutlinedButton.icon(
                    onPressed: onCopy,
                    icon: const Icon(Icons.copy),
                    label: const Text('Copy URL'),
                  ),
                if (onInvites != null)
                  OutlinedButton.icon(
                    onPressed: onInvites,
                    icon: const Icon(Icons.mail_outline),
                    label: const Text('Invites'),
                  ),
                if (onExtend != null)
                  OutlinedButton.icon(
                    onPressed: onExtend,
                    icon: const Icon(Icons.update),
                    label: const Text('Extend 7d'),
                  ),
                if (onExpire != null)
                  OutlinedButton.icon(
                    onPressed: onExpire,
                    icon: const Icon(Icons.timer_off_outlined),
                    label: const Text('Expire'),
                  ),
                if (onDisable != null)
                  OutlinedButton.icon(
                    onPressed: onDisable,
                    icon: const Icon(Icons.block),
                    label: const Text('Disable'),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class WebPreviewInvitesDialog extends StatefulWidget {
  const WebPreviewInvitesDialog({
    super.key,
    required this.preview,
    required this.listInvites,
    this.createInvite,
    this.resendInvite,
    this.expireInvite,
    this.revokeInvite,
    this.syncInvite,
  });

  final WebPreview preview;
  final WebPreviewInviteLister listInvites;
  final WebPreviewInviteCreator? createInvite;
  final WebPreviewInviteMutator? resendInvite;
  final WebPreviewInviteMutator? expireInvite;
  final WebPreviewInviteMutator? revokeInvite;
  final WebPreviewInviteMutator? syncInvite;

  @override
  State<WebPreviewInvitesDialog> createState() =>
      _WebPreviewInvitesDialogState();
}

class _WebPreviewInvitesDialogState extends State<WebPreviewInvitesDialog> {
  final TextEditingController _ttlController = TextEditingController(
    text: '604800',
  );
  final TextEditingController _emailController = TextEditingController();
  String _role = 'admin';
  bool _singleUse = true;
  bool _loading = true;
  bool _busy = false;
  String? _error;
  WebPreviewInvite? _createdInvite;
  List<WebPreviewInvite> _invites = <WebPreviewInvite>[];

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  @override
  void dispose() {
    _ttlController.dispose();
    _emailController.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final invites = await widget.listInvites(widget.preview.previewId);
      if (!mounted) {
        return;
      }
      setState(() {
        _invites = invites;
        _loading = false;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _error = error.toString();
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('Invites - ${widget.preview.sourceApp}'),
      content: SizedBox(width: 680, child: _buildContent(context)),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Close'),
        ),
      ],
    );
  }

  Widget _buildContent(BuildContext context) {
    if (_loading) {
      return const SizedBox(
        height: 180,
        child: Center(child: CircularProgressIndicator()),
      );
    }
    if (_error != null) {
      return SizedBox(height: 180, child: Center(child: Text(_error!)));
    }
    return ConstrainedBox(
      constraints: const BoxConstraints(maxHeight: 560),
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            _buildCreateInvite(context),
            if (_createdInvite?.inviteUrl != null) ...<Widget>[
              const SizedBox(height: 12),
              _InviteLinkCard(invite: _createdInvite!),
            ],
            const SizedBox(height: 16),
            if (_invites.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 32),
                child: Center(child: Text('No preview invites')),
              )
            else
              ..._invites.map(_buildInviteTile),
          ],
        ),
      ),
    );
  }

  Widget _buildCreateInvite(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Wrap(
          spacing: 12,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: <Widget>[
            SizedBox(
              width: 220,
              child: TextField(
                controller: _emailController,
                keyboardType: TextInputType.emailAddress,
                decoration: const InputDecoration(labelText: 'Admin email'),
              ),
            ),
            SizedBox(
              width: 130,
              child: TextField(
                controller: _ttlController,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(labelText: 'TTL seconds'),
              ),
            ),
            DropdownButton<String>(
              value: _role,
              items: const <DropdownMenuItem<String>>[
                DropdownMenuItem(value: 'admin', child: Text('admin')),
                DropdownMenuItem(value: 'owner', child: Text('owner')),
                DropdownMenuItem(value: 'manager', child: Text('manager')),
                DropdownMenuItem(value: 'staff', child: Text('staff')),
              ],
              onChanged: _busy
                  ? null
                  : (value) => setState(() {
                        _role = value ?? 'admin';
                      }),
            ),
            SizedBox(
              width: 190,
              child: SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Single use'),
                value: _singleUse,
                onChanged: _busy
                    ? null
                    : (value) => setState(() {
                          _singleUse = value;
                        }),
              ),
            ),
            FilledButton.icon(
              onPressed: _busy || widget.createInvite == null ? null : _create,
              icon: const Icon(Icons.add_link),
              label: const Text('Create invite'),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildInviteTile(WebPreviewInvite invite) {
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: Icon(invite.isRevoked ? Icons.block : Icons.link),
      title: Text(invite.inviteId),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text('Expires: ${invite.expiresAt}'),
          if (invite.email != null && invite.email!.isNotEmpty)
            Text('Email: ${invite.email}'),
          Text('Role: ${invite.role}'),
          Text('Delivery: ${invite.emailDeliveryStatus}'),
          if (invite.manualDeliveryRequired)
            const Text('Manual link delivery required'),
          if (invite.resendCount > 0) Text('Resends: ${invite.resendCount}'),
          Text('Sync: ${invite.syncStatus}'),
          if (invite.syncedAt != null) Text('Synced: ${invite.syncedAt}'),
          if (invite.revokedAt != null) Text('Revoked: ${invite.revokedAt}'),
          if (invite.expiredAt != null) Text('Expired: ${invite.expiredAt}'),
          if (invite.syncError != null && invite.syncError!.isNotEmpty)
            Text(invite.syncError!),
        ],
      ),
      trailing: Wrap(
        spacing: 8,
        children: <Widget>[
          if (invite.canRetrySync && widget.syncInvite != null)
            TextButton(
              onPressed: _busy ? null : () => _sync(invite),
              child: const Text('Retry sync'),
            ),
          if (!invite.isRevoked && widget.resendInvite != null)
            TextButton(
              onPressed: _busy ? null : () => _resend(invite),
              child: const Text('Resend'),
            ),
          if (!invite.isRevoked && widget.expireInvite != null)
            TextButton(
              onPressed: _busy ? null : () => _expire(invite),
              child: const Text('Expire'),
            ),
          if (!invite.isRevoked && widget.revokeInvite != null)
            TextButton(
              onPressed: _busy ? null : () => _revoke(invite),
              child: const Text('Revoke'),
            ),
        ],
      ),
    );
  }

  Future<void> _create() async {
    final createInvite = widget.createInvite;
    if (createInvite == null) {
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final ttl = int.tryParse(_ttlController.text.trim());
      final invite = await createInvite(
        widget.preview.previewId,
        ttlSeconds: ttl,
        singleUse: _singleUse,
        email: _emailController.text.trim(),
        role: _role,
      );
      if (!mounted) {
        return;
      }
      setState(() {
        _createdInvite = invite;
        _busy = false;
      });
      await _load();
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _busy = false;
        _error = error.toString();
      });
    }
  }

  Future<void> _revoke(WebPreviewInvite invite) async {
    await _mutateInvite(invite, widget.revokeInvite);
  }

  Future<void> _sync(WebPreviewInvite invite) async {
    await _mutateInvite(invite, widget.syncInvite);
  }

  Future<void> _resend(WebPreviewInvite invite) async {
    await _mutateInvite(invite, widget.resendInvite);
  }

  Future<void> _expire(WebPreviewInvite invite) async {
    await _mutateInvite(invite, widget.expireInvite);
  }

  Future<void> _mutateInvite(
    WebPreviewInvite invite,
    WebPreviewInviteMutator? mutator,
  ) async {
    if (mutator == null) {
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await mutator(
        previewId: widget.preview.previewId,
        inviteId: invite.inviteId,
      );
      if (!mounted) {
        return;
      }
      setState(() {
        _busy = false;
      });
      await _load();
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _busy = false;
        _error = error.toString();
      });
    }
  }
}

class _InviteLinkCard extends StatelessWidget {
  const _InviteLinkCard({required this.invite});

  final WebPreviewInvite invite;

  @override
  Widget build(BuildContext context) {
    final url = invite.inviteUrl ?? '';
    return Card(
      child: ListTile(
        leading: const Icon(Icons.link),
        title: const Text('Invite link created'),
        subtitle: Text(url),
        trailing: IconButton(
          onPressed: url.isEmpty
              ? null
              : () async {
                  await Clipboard.setData(ClipboardData(text: url));
                  if (context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('Invite link copied.')),
                    );
                  }
                },
          icon: const Icon(Icons.copy),
          tooltip: 'Copy invite link',
        ),
      ),
    );
  }
}

class _ProjectFactoryHistoryTile extends StatelessWidget {
  const _ProjectFactoryHistoryTile({
    required this.job,
    required this.onWatch,
    required this.onOpen,
    required this.onOpenPreview,
  });

  final ProjectFactoryJobSummary job;
  final VoidCallback onWatch;
  final VoidCallback? onOpen;
  final Future<void> Function(String url)? onOpenPreview;

  @override
  Widget build(BuildContext context) {
    final error = job.error;
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: Icon(_iconForProjectFactoryStatus(job.status)),
      title: Text(job.name ?? job.slug ?? job.jobId),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text('${job.status} - ${job.currentPhase} - ${job.progress}%'),
          if (job.completedAt != null) Text('Completed: ${job.completedAt}'),
          if (error != null && error.isNotEmpty)
            Text(
              error,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          if (job.manualNextStep != null && !job.isReady)
            Text(job.manualNextStep!),
          const SizedBox(height: 8),
          _InitialPreviewReleasePanel(
            release: job.initialPreviewRelease,
            compact: true,
            onOpenPreview: onOpenPreview == null
                ? null
                : (url) => unawaited(onOpenPreview!(url)),
          ),
        ],
      ),
      trailing: Wrap(
        spacing: 8,
        children: <Widget>[
          if (!job.isReady)
            TextButton(onPressed: onWatch, child: const Text('Details')),
          if (job.initialPreviewRelease.hasPreviewUrl && onOpenPreview != null)
            OutlinedButton(
              onPressed: () => unawaited(
                onOpenPreview!(job.initialPreviewRelease.previewUrl!),
              ),
              child: const Text('Open preview'),
            ),
          if (job.isReady && onOpen != null)
            FilledButton(onPressed: onOpen, child: const Text('Open')),
        ],
      ),
      onTap: job.isReady && onOpen != null ? onOpen : onWatch,
    );
  }
}

String _initStatusLabel(String status) {
  return switch (status) {
    'ready' => 'Ready',
    'blocked_with_context' => 'Blocked',
    'failed' => 'Failed',
    'cancelled' => 'Cancelled',
    'resumable' => 'Resumable',
    'running' => 'Running',
    _ => 'Queued',
  };
}

Color _initStatusBackground(String status) {
  return switch (status) {
    'ready' => const Color(0xFF0B3D25),
    'blocked_with_context' => const Color(0xFF3A2714),
    'failed' => const Color(0xFF431B27),
    'cancelled' => const Color(0xFF2E3239),
    'resumable' => const Color(0xFF2A2440),
    'running' => const Color(0xFF133954),
    _ => const Color(0xFF2B2E35),
  };
}

Color _initStatusForeground(String status) {
  return switch (status) {
    'ready' => const Color(0xFFB7F5CF),
    'blocked_with_context' => const Color(0xFFFFD9A3),
    'failed' => const Color(0xFFFFC4CB),
    'cancelled' => const Color(0xFFC1C6D1),
    'resumable' => const Color(0xFFD9CCFF),
    'running' => const Color(0xFFBFE8FF),
    _ => const Color(0xFFDCE5FF),
  };
}

String _humanizeInitPhase(String phase) {
  final normalized = phase.replaceAll('_', ' ').trim();
  if (normalized.isEmpty) {
    return 'Init preflight';
  }
  return normalized[0].toUpperCase() + normalized.substring(1);
}

class _InitialPreviewReleasePanel extends StatelessWidget {
  const _InitialPreviewReleasePanel({
    required this.release,
    this.compact = false,
    this.showPhases = false,
    this.onOpenPreview,
  });

  final InitialPreviewRelease release;
  final bool compact;
  final bool showPhases;
  final void Function(String url)? onOpenPreview;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final previewUrl = release.previewUrl?.trim() ?? '';
    final apiUrl = release.apiBaseUrl?.trim() ?? '';
    final blocker = release.blockerText?.trim() ?? '';
    if (previewUrl.isEmpty &&
        release.sourceApp.isEmpty &&
        release.status == 'draft' &&
        blocker.isEmpty) {
      return const SizedBox.shrink();
    }
    final commands = release.manualCommandHints
        .where((command) => command.trim().isNotEmpty)
        .toList(growable: false);
    return DecoratedBox(
      decoration: BoxDecoration(
        color:
            theme.colorScheme.surfaceContainerHighest.withValues(alpha: 0.35),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Padding(
        padding: EdgeInsets.all(compact ? 8 : 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Wrap(
              spacing: 8,
              runSpacing: 6,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: <Widget>[
                const Icon(Icons.rocket_launch_outlined, size: 18),
                Text(
                  'Initial Preview: ${release.status} / ${release.currentPhase}',
                  style: theme.textTheme.labelLarge,
                ),
                _PreviewChip(label: 'profile ${release.runtimeProfile}'),
                _PreviewChip(label: 'channel ${release.releaseChannel}'),
                _PreviewChip(label: release.releaseTagPattern),
              ],
            ),
            const SizedBox(height: 6),
            Text('Preview URL: ${previewUrl.isEmpty ? 'pending' : previewUrl}'),
            if (!compact)
              Text('API URL: ${apiUrl.isEmpty ? 'pending' : apiUrl}'),
            if (!compact) ...<Widget>[
              Text('D1 persistence: Cloudflare preview'),
              Text('Android APK: android-preview-v*'),
              Text('Bridge registration: required'),
              Text('Signing mode: preview release workflow'),
            ],
            Text(release.productionReadinessLabel),
            Text(release.mockDemoLabel),
            const Text('Production release: pending / not requested'),
            if (blocker.isNotEmpty) ...<Widget>[
              const SizedBox(height: 6),
              Text(
                blocker,
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.error,
                ),
              ),
            ],
            if (showPhases && release.phaseStatuses.isNotEmpty) ...<Widget>[
              const SizedBox(height: 8),
              ...release.phaseStatuses.entries.map(
                (entry) => Text('${entry.key}: ${entry.value.status}'),
              ),
            ],
            if (previewUrl.isNotEmpty || commands.isNotEmpty) ...<Widget>[
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: <Widget>[
                  if (previewUrl.isNotEmpty)
                    OutlinedButton.icon(
                      onPressed: () =>
                          unawaited(_copyPreviewText(context, previewUrl)),
                      icon: const Icon(Icons.copy),
                      label: const Text('Copy preview URL'),
                    ),
                  ...commands.take(compact ? 1 : 3).map((command) {
                    return OutlinedButton.icon(
                      onPressed: () =>
                          unawaited(_copyPreviewText(context, command)),
                      icon: const Icon(Icons.copy),
                      label: Text(compact ? 'Copy command' : command),
                    );
                  }),
                ],
              ),
            ],
            if (!compact &&
                previewUrl.isNotEmpty &&
                onOpenPreview != null) ...<Widget>[
              const SizedBox(height: 8),
              FilledButton.icon(
                onPressed: () => onOpenPreview!(previewUrl),
                icon: const Icon(Icons.open_in_browser),
                label: const Text('Open preview'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _PreviewChip extends StatelessWidget {
  const _PreviewChip({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    return Chip(
      label: Text(label),
      visualDensity: VisualDensity.compact,
      materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
    );
  }
}

Future<void> _copyPreviewText(BuildContext context, String value) async {
  await Clipboard.setData(ClipboardData(text: value));
  if (!context.mounted) {
    return;
  }
  ScaffoldMessenger.of(
    context,
  ).showSnackBar(const SnackBar(content: Text('Copied.')));
}

Future<void> _openPreviewUrl(BuildContext context, String url) async {
  final uri = Uri.tryParse(url);
  if (uri == null) {
    return;
  }
  await launchUrl(uri, mode: LaunchMode.externalApplication);
}

IconData _iconForProjectFactoryStatus(String status) {
  return switch (status) {
    'ready' || 'completed' => Icons.check_circle_outline,
    'failed' || 'interrupted' || 'blocked' => Icons.error_outline,
    _ => Icons.pending_actions_outlined,
  };
}

IconData _iconForWebPreviewStatus(String status) {
  return switch (status) {
    'active' => Icons.check_circle_outline,
    'failed' => Icons.error_outline,
    'applying' || 'planned' => Icons.pending_actions_outlined,
    'apply_disabled' => Icons.lock_outline,
    _ => Icons.language,
  };
}

String _resourceSummary(WebPreview preview) {
  final planned = preview.plannedResources.length;
  final applied = preview.appliedResources.length;
  if (planned == 0 && applied == 0) {
    return '';
  }
  return 'Resources: $planned planned, $applied applied';
}

String _inviteSyncSummary(Map<String, dynamic> summary) {
  final synced = summary['synced'] ?? 0;
  final failed = summary['failed'] ?? 0;
  final pending = summary['pending'] ?? 0;
  final notDeployed = summary['not_deployed'] ?? 0;
  return 'Invite sync: $synced synced, $failed failed, $pending pending, $notDeployed not deployed';
}

class ProjectFactoryProgressDialog extends StatefulWidget {
  const ProjectFactoryProgressDialog({
    super.key,
    required this.initialJob,
    required this.pollJob,
    this.pollInterval = const Duration(seconds: 1),
  });

  final ProjectFactoryJob initialJob;
  final ProjectFactoryJobPoller pollJob;
  final Duration pollInterval;

  @override
  State<ProjectFactoryProgressDialog> createState() =>
      ProjectFactoryProgressDialogState();
}

class ProjectFactoryProgressDialogState
    extends State<ProjectFactoryProgressDialog> {
  late ProjectFactoryJob _job;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _job = widget.initialJob;
    if (!_isTerminal(_job)) {
      _timer = Timer.periodic(widget.pollInterval, (_) => _poll());
      unawaited(_poll());
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final failed = _job.status == 'failed' ||
        _job.status == 'blocked' ||
        _job.status == 'interrupted';
    final ready = _job.isReady;
    return AlertDialog(
      title: const Text('New project'),
      content: SizedBox(
        width: 620,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 460),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                LinearProgressIndicator(
                  value: (_job.progress.clamp(0, 100)) / 100,
                ),
                const SizedBox(height: 16),
                Text(_job.currentPhase),
                const SizedBox(height: 8),
                Text(_job.message),
                const SizedBox(height: 12),
                _InitialPreviewReleasePanel(
                  release: _job.initialPreviewRelease,
                  showPhases: true,
                  onOpenPreview: _job.initialPreviewRelease.hasPreviewUrl
                      ? (url) => unawaited(_openPreviewUrl(context, url))
                      : null,
                ),
                if (failed && _job.error != null) ...<Widget>[
                  const SizedBox(height: 8),
                  Text(_job.error!),
                ],
              ],
            ),
          ),
        ),
      ),
      actions: <Widget>[
        if (failed)
          TextButton(
            onPressed: () => Navigator.of(context).pop(_job),
            child: const Text('Close'),
          ),
        if (ready)
          FilledButton(
            onPressed: () => Navigator.of(context).pop(_job),
            child: const Text('Open project'),
          ),
      ],
    );
  }

  Future<void> _poll() async {
    try {
      final next = await widget.pollJob(_job.jobId);
      if (!mounted) {
        return;
      }
      setState(() {
        _job = next;
      });
      if (_isTerminal(next)) {
        _timer?.cancel();
      }
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _job = ProjectFactoryJob(
          jobId: _job.jobId,
          draftId: _job.draftId,
          status: 'failed',
          currentStep: 'polling',
          currentPhase: 'polling',
          progress: _job.progress,
          message: 'Could not refresh project job.',
          manifestPlan: _job.manifestPlan,
          stepLogs: _job.stepLogs,
          initialPreviewRelease: _job.initialPreviewRelease,
          error: error.toString(),
          generationResult: _job.generationResult,
        );
      });
      _timer?.cancel();
    }
  }

  bool _isTerminal(ProjectFactoryJob job) {
    return job.status == 'ready' ||
        job.status == 'failed' ||
        job.status == 'blocked' ||
        job.status == 'interrupted';
  }
}

class _NewChatDraft {
  const _NewChatDraft({
    required this.workspace,
    required this.agentProfile,
    required this.turnSummariesEnabled,
  });

  final Workspace workspace;
  final AgentProfile agentProfile;
  final bool turnSummariesEnabled;
}

class _NewChatSheet extends StatefulWidget {
  const _NewChatSheet({
    required this.workspaces,
    required this.agentProfiles,
    required this.pinnedWorkspacePaths,
  });

  final List<Workspace> workspaces;
  final List<AgentProfile> agentProfiles;
  final Set<String> pinnedWorkspacePaths;

  @override
  State<_NewChatSheet> createState() => _NewChatSheetState();
}

class _NewChatSheetState extends State<_NewChatSheet> {
  late AgentProfile _selectedProfile;
  bool _turnSummariesEnabled = false;

  @override
  void initState() {
    super.initState();
    _selectedProfile = widget.agentProfiles.first;
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: LayoutBuilder(
        builder: (context, constraints) {
          return ConstrainedBox(
            constraints: BoxConstraints(maxHeight: constraints.maxHeight),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                const ListTile(
                  title: Text('Choose Existing Project'),
                  subtitle: Text(
                    'Select a folder already visible under PROJECTS_ROOT to start a new chat.',
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                  child: DropdownButtonFormField<AgentProfile>(
                    initialValue: _selectedProfile,
                    decoration: const InputDecoration(
                      labelText: 'Agent profile',
                    ),
                    items: widget.agentProfiles
                        .map(
                          (profile) => DropdownMenuItem<AgentProfile>(
                            value: profile,
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: <Widget>[
                                Container(
                                  width: 10,
                                  height: 10,
                                  decoration: BoxDecoration(
                                    color: _colorFromHex(profile.colorHex),
                                    shape: BoxShape.circle,
                                  ),
                                ),
                                const SizedBox(width: 10),
                                Flexible(
                                  fit: FlexFit.loose,
                                  child: Text(
                                    '${profile.name} · ${_presetLabel(profile.configuration.preset)}',
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        )
                        .toList(),
                    onChanged: (value) {
                      if (value == null) {
                        return;
                      }
                      setState(() {
                        _selectedProfile = value;
                      });
                    },
                  ),
                ),
                SwitchListTile(
                  value: _turnSummariesEnabled,
                  title: const Text('Enable chat summary'),
                  subtitle: const Text(
                    'Create short background summaries for this chat.',
                  ),
                  onChanged: (value) {
                    setState(() {
                      _turnSummariesEnabled = value;
                    });
                  },
                ),
                Flexible(
                  child: ListView(
                    shrinkWrap: true,
                    children: widget.workspaces.map((workspace) {
                      final isPinned = widget.pinnedWorkspacePaths.contains(
                        workspace.path,
                      );
                      return ListTile(
                        title: Text(workspace.name),
                        subtitle: Text(
                          workspace.path,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        trailing: isPinned
                            ? const Icon(
                                Icons.bookmark_added_rounded,
                                color: Color(0xFF55D6BE),
                              )
                            : null,
                        onTap: () => Navigator.of(context).pop(
                          _NewChatDraft(
                            workspace: workspace,
                            agentProfile: _selectedProfile,
                            turnSummariesEnabled: _turnSummariesEnabled,
                          ),
                        ),
                      );
                    }).toList(),
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}

class _SaveAgentProfileDraft {
  const _SaveAgentProfileDraft({
    required this.name,
    required this.description,
    required this.colorHex,
  });

  final String name;
  final String description;
  final String colorHex;
}

class _SaveAgentProfileSheet extends StatefulWidget {
  const _SaveAgentProfileSheet({
    required this.initialName,
    required this.initialColorHex,
  });

  final String initialName;
  final String initialColorHex;

  @override
  State<_SaveAgentProfileSheet> createState() => _SaveAgentProfileSheetState();
}

class _SaveAgentProfileSheetState extends State<_SaveAgentProfileSheet> {
  late final TextEditingController _nameController;
  late final TextEditingController _descriptionController;
  late final TextEditingController _colorController;

  @override
  void initState() {
    super.initState();
    _nameController = TextEditingController(text: widget.initialName);
    _descriptionController = TextEditingController();
    _colorController = TextEditingController(text: widget.initialColorHex);
  }

  @override
  void dispose() {
    _nameController.dispose();
    _descriptionController.dispose();
    _colorController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(
          left: 16,
          right: 16,
          top: 12,
          bottom: MediaQuery.of(context).viewInsets.bottom + 16,
        ),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              const ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('Save Agent'),
                subtitle: Text(
                  'Save the current generator as a reusable agent for future chats.',
                ),
              ),
              TextField(
                controller: _nameController,
                decoration: const InputDecoration(labelText: 'Name'),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _descriptionController,
                decoration: const InputDecoration(labelText: 'Description'),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _colorController,
                decoration: const InputDecoration(
                  labelText: 'Color',
                  helperText: 'Use a hex color like #F28C28',
                ),
              ),
              const SizedBox(height: 20),
              Row(
                children: <Widget>[
                  TextButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Cancelar'),
                  ),
                  const Spacer(),
                  FilledButton(
                    onPressed: () {
                      Navigator.of(context).pop(
                        _SaveAgentProfileDraft(
                          name: _nameController.text.trim(),
                          description: _descriptionController.text.trim(),
                          colorHex: _colorController.text.trim(),
                        ),
                      );
                    },
                    child: const Text('Save'),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _AgentStudioDraft {
  const _AgentStudioDraft({
    required this.configuration,
    required this.turnSummariesEnabled,
  });

  final AgentConfiguration configuration;
  final bool turnSummariesEnabled;
}

class _AgentStudioSheet extends StatefulWidget {
  const _AgentStudioSheet({required this.session});

  final SessionDetail session;

  @override
  State<_AgentStudioSheet> createState() => _AgentStudioSheetState();
}

class _AgentStudioSheetState extends State<_AgentStudioSheet> {
  late AgentPreset _preset;
  late AgentDisplayMode _displayMode;
  late TurnBudgetMode _turnBudgetMode;
  late SummaryStrategy _summaryStrategy;
  late final Map<AgentId, TextEditingController> _labelControllers;
  late final Map<AgentId, TextEditingController> _modelControllers;
  late final Map<AgentId, TextEditingController> _promptControllers;
  late final Map<AgentId, TextEditingController> _turnsControllers;
  late final TextEditingController _summaryDeterministicController;
  late final TextEditingController _summaryWindowStartController;
  late final TextEditingController _summaryWindowEndController;
  late final Map<AgentId, bool> _enabled;
  late final Map<AgentId, AgentVisibilityMode> _visibility;
  late final Set<AgentId> _supervisorMemberIds;
  late bool _turnSummariesEnabled;

  @override
  void initState() {
    super.initState();
    final configuration = widget.session.agentConfiguration;
    _preset = configuration.preset;
    _displayMode = configuration.displayMode;
    _turnBudgetMode = configuration.turnBudgetMode;
    _summaryStrategy = configuration.summaryStrategy;
    _labelControllers = <AgentId, TextEditingController>{};
    _modelControllers = <AgentId, TextEditingController>{};
    _promptControllers = <AgentId, TextEditingController>{};
    _turnsControllers = <AgentId, TextEditingController>{};
    _summaryDeterministicController = TextEditingController(
      text: configuration.summaryStrategy.deterministicInterval.toString(),
    );
    _summaryWindowStartController = TextEditingController(
      text: configuration.summaryStrategy.supervisorWindowStart.toString(),
    );
    _summaryWindowEndController = TextEditingController(
      text: configuration.summaryStrategy.supervisorWindowEnd.toString(),
    );
    _enabled = <AgentId, bool>{};
    _visibility = <AgentId, AgentVisibilityMode>{};
    _supervisorMemberIds = configuration.supervisorMemberIds.toSet();
    _turnSummariesEnabled = widget.session.turnSummariesEnabled;

    for (final agent in configuration.agents) {
      _labelControllers[agent.agentId] = TextEditingController(
        text: agent.label,
      );
      _modelControllers[agent.agentId] = TextEditingController(
        text: agent.model ?? '',
      );
      _promptControllers[agent.agentId] = TextEditingController(
        text: agent.prompt,
      );
      _turnsControllers[agent.agentId] = TextEditingController(
        text: agent.maxTurns.toString(),
      );
      _enabled[agent.agentId] = agent.enabled;
      _visibility[agent.agentId] = agent.visibility;
    }
  }

  @override
  void dispose() {
    for (final controller in _labelControllers.values) {
      controller.dispose();
    }
    for (final controller in _modelControllers.values) {
      controller.dispose();
    }
    for (final controller in _promptControllers.values) {
      controller.dispose();
    }
    for (final controller in _turnsControllers.values) {
      controller.dispose();
    }
    _summaryDeterministicController.dispose();
    _summaryWindowStartController.dispose();
    _summaryWindowEndController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(
          left: 16,
          right: 16,
          top: 12,
          bottom: MediaQuery.of(context).viewInsets.bottom + 16,
        ),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              const ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('Agents'),
                subtitle: Text(
                  'Configure the preset, the available agents, and how runs are delegated for this chat.',
                ),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: _turnSummariesEnabled,
                title: const Text('Chat summary'),
                subtitle: const Text(
                  'Keep a short background summary for this session.',
                ),
                onChanged: (value) {
                  setState(() {
                    _turnSummariesEnabled = value;
                  });
                },
              ),
              const SizedBox(height: 8),
              DropdownButtonFormField<AgentPreset>(
                initialValue: _preset,
                decoration: const InputDecoration(labelText: 'Preset'),
                items: const <DropdownMenuItem<AgentPreset>>[
                  DropdownMenuItem(
                    value: AgentPreset.solo,
                    child: Text('Solo'),
                  ),
                  DropdownMenuItem(
                    value: AgentPreset.review,
                    child: Text('Generator + Reviewer'),
                  ),
                  DropdownMenuItem(
                    value: AgentPreset.triad,
                    child: Text('Generator + Reviewer + Summary'),
                  ),
                  DropdownMenuItem(
                    value: AgentPreset.supervisor,
                    child: Text('Supervisor + Specialists'),
                  ),
                ],
                onChanged: (value) {
                  if (value == null) {
                    return;
                  }
                  setState(() {
                    _preset = value;
                    _applyPreset(value);
                  });
                },
              ),
              const SizedBox(height: 8),
              DropdownButtonFormField<AgentDisplayMode>(
                initialValue: _displayMode,
                decoration: const InputDecoration(labelText: 'Chat rendering'),
                items: const <DropdownMenuItem<AgentDisplayMode>>[
                  DropdownMenuItem(
                    value: AgentDisplayMode.showAll,
                    child: Text('Show all'),
                  ),
                  DropdownMenuItem(
                    value: AgentDisplayMode.collapseSpecialists,
                    child: Text('Collapse specialists'),
                  ),
                  DropdownMenuItem(
                    value: AgentDisplayMode.summaryOnly,
                    child: Text('Summary only'),
                  ),
                ],
                onChanged: (value) {
                  if (value == null) {
                    return;
                  }
                  setState(() {
                    _displayMode = value;
                  });
                },
              ),
              if (_preset == AgentPreset.supervisor) ...<Widget>[
                const SizedBox(height: 12),
                DropdownButtonFormField<TurnBudgetMode>(
                  initialValue: _turnBudgetMode,
                  decoration: const InputDecoration(
                    labelText: 'Turn budget mode',
                  ),
                  items: const <DropdownMenuItem<TurnBudgetMode>>[
                    DropdownMenuItem(
                      value: TurnBudgetMode.eachAgent,
                      child: Text('Each agent'),
                    ),
                    DropdownMenuItem(
                      value: TurnBudgetMode.supervisorOnly,
                      child: Text('Supervisor only'),
                    ),
                  ],
                  onChanged: (value) {
                    if (value == null) {
                      return;
                    }
                    setState(() {
                      _turnBudgetMode = value;
                    });
                  },
                ),
                const SizedBox(height: 12),
                _buildSupervisorRegistryCard(),
              ],
              const SizedBox(height: 16),
              ...widget.session.agentConfiguration.agents
                  .where((agent) => agent.agentId != AgentId.user)
                  .map((agent) => _buildAgentCard(context, agent.agentId)),
              const SizedBox(height: 20),
              Row(
                children: <Widget>[
                  TextButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Cancelar'),
                  ),
                  const Spacer(),
                  FilledButton(
                    onPressed: () {
                      Navigator.of(context).pop(
                        _AgentStudioDraft(
                          configuration: _buildConfiguration(),
                          turnSummariesEnabled: _turnSummariesEnabled,
                        ),
                      );
                    },
                    child: const Text('Save'),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildAgentCard(BuildContext context, AgentId agentId) {
    final modelText = _modelControllers[agentId]!.text.trim();
    final engine = modelText.startsWith('claude:') || modelText.startsWith('claude-')
        ? 'claude'
        : 'codex';
    final title = switch (agentId) {
      AgentId.generator => 'Generator',
      AgentId.reviewer => 'Reviewer',
      AgentId.summary => 'Summary',
      AgentId.supervisor => 'Supervisor',
      AgentId.qa => 'QA',
      AgentId.ux => 'UX',
      AgentId.seniorEngineer => 'Senior Engineer',
      AgentId.scraper => 'Scraper',
      AgentId.user => 'User',
    };
    final promptHint = switch (agentId) {
      AgentId.generator => 'Primary builder prompt',
      AgentId.reviewer => _defaultAutoReviewerPrompt,
      AgentId.summary =>
        'Summarize generator progress and reviewer feedback for the user.',
      AgentId.supervisor =>
        'Own the plan, decide who acts next, and return strict JSON.',
      AgentId.qa =>
        'Validate correctness, test coverage, regressions, and release risk.',
      AgentId.ux =>
        'Review usability, accessibility, flow, copy, and interaction quality.',
      AgentId.seniorEngineer =>
        'Review architecture, technical strategy, maintainability, and delivery risk.',
      AgentId.scraper =>
        'Inspect websites, choose extraction methods, and report scraping risks.',
      AgentId.user => '',
    };
    final enabledSubtitle = switch (agentId) {
      AgentId.generator => 'The main implementation agent for this chat.',
      AgentId.reviewer =>
        'When enabled, new runs wait for the generator and then hand off to the reviewer.',
      AgentId.summary =>
        'Adds a user-facing summary after the configured number of completed agent turns.',
      AgentId.supervisor =>
        'Owns planning, delegation, and specialist routing for supervisor mode.',
      AgentId.qa =>
        'Reports validation risk, testing gaps, and regressions back to the supervisor.',
      AgentId.ux =>
        'Reports UX, accessibility, and product quality feedback back to the supervisor.',
      AgentId.seniorEngineer =>
        'Reports senior technical guidance and implementation risk back to the supervisor.',
      AgentId.scraper =>
        'Reports extraction strategy, parser robustness, and source constraints back to the supervisor.',
      AgentId.user => '',
    };
    final visibilityHelperText = switch (agentId) {
      AgentId.reviewer =>
        'Collapsed reviewer replies stay out of the main list, but the reviewer status banner still updates.',
      AgentId.qa ||
      AgentId.ux ||
      AgentId.seniorEngineer ||
      AgentId.scraper =>
        'Specialist replies usually stay collapsed so the supervisor can summarize the run.',
      _ => null,
    };
    final usesRegistrySelection = _preset == AgentPreset.supervisor &&
        kSupervisorMemberAgentIds.contains(agentId);
    final showEnabledToggle = _preset != AgentPreset.supervisor
        ? true
        : agentId != AgentId.supervisor && !usesRegistrySelection;
    final canToggle = switch (agentId) {
      AgentId.generator => _preset != AgentPreset.supervisor,
      AgentId.supervisor => false,
      AgentId.summary => true,
      AgentId.qa ||
      AgentId.ux ||
      AgentId.seniorEngineer ||
      AgentId.scraper =>
        false,
      _ => _preset != AgentPreset.supervisor,
    };

    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFF1F2126),
        borderRadius: BorderRadius.circular(18),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          if (showEnabledToggle)
            Material(
              type: MaterialType.transparency,
              child: SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: _enabled[agentId] ?? false,
                title: Text(title),
                subtitle: Text(enabledSubtitle),
                onChanged: !canToggle
                    ? null
                    : (value) {
                        setState(() {
                          _enabled[agentId] = value;
                          if (kSupervisorMemberAgentIds.contains(agentId)) {
                            if (value) {
                              _supervisorMemberIds.add(agentId);
                            } else {
                              _supervisorMemberIds.remove(agentId);
                            }
                          }
                        });
                      },
              ),
            )
          else
            Material(
              type: MaterialType.transparency,
              child: ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(title),
                subtitle: Text(
                  usesRegistrySelection
                      ? '$enabledSubtitle Selection is controlled by the supervisor registry above.'
                      : enabledSubtitle,
                ),
              ),
            ),
          TextField(
            controller: _labelControllers[agentId],
            decoration: const InputDecoration(labelText: 'Label'),
          ),
          const SizedBox(height: 8),
          TextField(
            key: ValueKey<String>('agent-model-${agentIdToJson(agentId)}'),
            controller: _modelControllers[agentId],
            onChanged: (_) => setState(() {}),
            decoration: const InputDecoration(
              labelText: 'Model override',
              helperText:
                  'Codex: empty uses the default. Claude: claude-opus-5-6, claude:sonnet or claude:haiku.',
            ),
          ),
          const SizedBox(height: 8),
          DropdownButtonFormField<String>(
            key: ValueKey<String>('agent-engine-${agentIdToJson(agentId)}-$engine'),
            initialValue: engine,
            decoration: const InputDecoration(
              labelText: 'Engine',
              helperText: 'Switch after the current run finishes. The chat and workspace stay here; recent history is transferred.',
              helperMaxLines: 3,
            ),
            items: const [
              DropdownMenuItem(value: 'codex', child: Text('Codex')),
              DropdownMenuItem(value: 'claude', child: Text('Claude Code')),
            ],
            onChanged: (engine) {
              if (engine == null) return;
              setState(() {
                _modelControllers[agentId]!.text =
                    engine == 'claude' ? 'claude-opus-5-6' : '';
              });
            },
          ),
          const SizedBox(height: 8),
          DropdownButtonFormField<AgentVisibilityMode>(
            initialValue: _visibility[agentId],
            decoration: InputDecoration(
              labelText: 'Visibility',
              helperText: visibilityHelperText,
            ),
            items: const <DropdownMenuItem<AgentVisibilityMode>>[
              DropdownMenuItem(
                value: AgentVisibilityMode.visible,
                child: Text('Visible'),
              ),
              DropdownMenuItem(
                value: AgentVisibilityMode.collapsed,
                child: Text('Collapsed'),
              ),
              DropdownMenuItem(
                value: AgentVisibilityMode.hidden,
                child: Text('Hidden'),
              ),
            ],
            onChanged: (value) {
              if (value == null) {
                return;
              }
              setState(() {
                _visibility[agentId] = value;
              });
            },
          ),
          const SizedBox(height: 8),
          if (!_hideTurnBudgetField(agentId)) ...<Widget>[
            TextField(
              controller: _turnsControllers[agentId],
              keyboardType: TextInputType.number,
              decoration: InputDecoration(
                labelText: 'Turn budget',
                helperText: agentId == AgentId.supervisor
                    ? 'Any integer. Supervisor runs use at least 1.'
                    : agentId == AgentId.summary
                        ? 'Maximum number of summary calls for each run.'
                        : 'Any non-negative integer.',
              ),
            ),
            const SizedBox(height: 8),
          ],
          if (agentId == AgentId.summary) ...<Widget>[
            if (_preset == AgentPreset.supervisor) ...<Widget>[
              TextField(
                controller: _summaryWindowStartController,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(
                  labelText: 'Summary window start',
                  helperText: _summaryWindowHelperText(),
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _summaryWindowEndController,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(
                  labelText: 'Summary window end',
                  helperText: _summaryWindowHelperText(),
                ),
              ),
              const SizedBox(height: 8),
            ] else ...<Widget>[
              TextField(
                controller: _summaryDeterministicController,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(
                  labelText: 'Summary cadence',
                  helperText: _summaryCadenceHelperText(),
                ),
              ),
              const SizedBox(height: 8),
            ],
          ],
          TextField(
            controller: _promptControllers[agentId],
            minLines: 3,
            maxLines: 6,
            decoration: InputDecoration(
              labelText: 'Prompt',
              hintText: promptHint,
              alignLabelWithHint: true,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildSupervisorRegistryCard() {
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFF1F2126),
        borderRadius: BorderRadius.circular(18),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          const Text(
            'Supervisor Registry',
            style: TextStyle(color: Colors.white, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 6),
          const Text(
            'Choose which specialist agents the supervisor can call during the run.',
            style: TextStyle(
              color: Color(0xFFCBCED7),
              fontSize: 12,
              height: 1.3,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            _turnBudgetMode == TurnBudgetMode.supervisorOnly
                ? 'Supervisor only means selected specialists can be called whenever the supervisor chooses within the supervisor turn budget. Specialist turn budgets are preserved and become active again if you switch back to Each agent.'
                : 'Each agent means selected specialists keep their own turn budgets in addition to the supervisor budget.',
            style: const TextStyle(
              color: Color(0xFFCBCED7),
              fontSize: 12,
              height: 1.3,
            ),
          ),
          const SizedBox(height: 12),
          ...kSupervisorMemberAgentIds.map((agentId) {
            final label = switch (agentId) {
              AgentId.qa => 'QA',
              AgentId.ux => 'UX',
              AgentId.seniorEngineer => 'Senior Engineer',
              AgentId.scraper => 'Scraper',
              _ => agentIdToJson(agentId),
            };
            return Material(
              type: MaterialType.transparency,
              child: CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: _supervisorMemberIds.contains(agentId),
                title: Text(label),
                subtitle: Text(switch (agentId) {
                  AgentId.qa =>
                    'Validation, tests, regressions, and release risk.',
                  AgentId.ux =>
                    'Usability, accessibility, flow, and interface quality.',
                  AgentId.seniorEngineer =>
                    'Architecture, implementation strategy, and delivery risk.',
                  AgentId.scraper =>
                    'Web extraction, parsing strategy, and source constraints.',
                  _ => '',
                }),
                onChanged: (value) {
                  setState(() {
                    if (value ?? false) {
                      _supervisorMemberIds.add(agentId);
                      _enabled[agentId] = true;
                    } else {
                      _supervisorMemberIds.remove(agentId);
                      _enabled[agentId] = false;
                    }
                  });
                },
              ),
            );
          }),
        ],
      ),
    );
  }

  void _applyPreset(AgentPreset preset) {
    for (final agentId in kConfigurableAgentIds) {
      _enabled[agentId] = agentEnabledForPreset(agentId, preset);
    }
    _summaryStrategy = _summaryStrategy.copyWith(
      mode: preset == AgentPreset.supervisor
          ? SummaryStrategyMode.supervisorWindow
          : SummaryStrategyMode.deterministic,
    );
    if (preset == AgentPreset.supervisor) {
      _enabled[AgentId.supervisor] = true;
      for (final agentId in kSupervisorMemberAgentIds) {
        _enabled[agentId] = _supervisorMemberIds.contains(agentId);
      }
    }
  }

  AgentConfiguration _buildConfiguration() {
    final previousAgents = widget.session.agentConfiguration.agents;
    final nextAgents = previousAgents.map((agent) {
      final maxTurns = _normalizeAgentTurns(
        _turnsControllers[agent.agentId]?.text ?? agent.maxTurns.toString(),
        fallback: agent.maxTurns,
      );
      final trimmedLabel = _labelControllers[agent.agentId]?.text.trim() ?? '';
      final trimmedModel = _modelControllers[agent.agentId]?.text.trim() ?? '';
      final trimmedPrompt =
          _promptControllers[agent.agentId]?.text.trim() ?? '';
      return agent.copyWith(
        enabled: _enabled[agent.agentId] ?? agent.enabled,
        label: trimmedLabel.isNotEmpty ? trimmedLabel : agent.label,
        model: trimmedModel.isNotEmpty ? trimmedModel : null,
        prompt: trimmedPrompt,
        visibility: _visibility[agent.agentId] ?? agent.visibility,
        maxTurns: maxTurns,
      );
    }).toList(growable: false);
    final summaryStrategy = _preset == AgentPreset.supervisor
        ? _summaryStrategy.copyWith(
            mode: SummaryStrategyMode.supervisorWindow,
            supervisorWindowStart: _normalizeAgentTurns(
              _summaryWindowStartController.text,
              fallback: _summaryStrategy.supervisorWindowStart,
            ),
            supervisorWindowEnd: _normalizeAgentTurns(
              _summaryWindowEndController.text,
              fallback: _summaryStrategy.supervisorWindowEnd,
            ),
          )
        : _summaryStrategy.copyWith(
            mode: SummaryStrategyMode.deterministic,
            deterministicInterval: _normalizeAgentTurns(
              _summaryDeterministicController.text,
              fallback: _summaryStrategy.deterministicInterval,
            ),
          );
    return widget.session.agentConfiguration.copyWith(
      preset: _preset,
      displayMode: _displayMode,
      turnBudgetMode: _turnBudgetMode,
      summaryStrategy: summaryStrategy,
      agents: nextAgents,
      supervisorMemberIds: _supervisorMemberIds.toList(growable: false),
    );
  }

  bool _hideTurnBudgetField(AgentId agentId) {
    if (_preset != AgentPreset.supervisor) {
      return false;
    }
    if (_turnBudgetMode != TurnBudgetMode.supervisorOnly) {
      return false;
    }
    return kSupervisorMemberAgentIds.contains(agentId);
  }

  String _summaryCadenceHelperText() {
    return 'Run the summary after this many completed generator or reviewer turns.';
  }

  String _summaryWindowHelperText() {
    return 'The supervisor can request a summary after completed agent turns inside this window. Default: turns 3 to 6.';
  }
}

int _normalizeAgentTurns(String rawValue, {required int fallback}) {
  final parsed = int.tryParse(rawValue.trim());
  if (parsed == null) {
    return fallback;
  }
  return parsed < 0 ? 0 : parsed;
}

class _ImageEditorResult {
  const _ImageEditorResult({required this.bytes, required this.fileName});

  final Uint8List? bytes;
  final String? fileName;
}

enum _ImageEditorMode { crop, draw }

enum _CropDragTarget { move, topLeft, topRight, bottomLeft, bottomRight }

class _ImageEditorScreen extends StatefulWidget {
  const _ImageEditorScreen({required this.imageBytes, required this.fileName});

  final Uint8List imageBytes;
  final String fileName;

  @override
  State<_ImageEditorScreen> createState() => _ImageEditorScreenState();
}

class _ImageEditorScreenState extends State<_ImageEditorScreen> {
  static const double _minCropSize = 0.08;
  static const List<Color> _palette = <Color>[
    Color(0xFFFF4D4F),
    Color(0xFFFFC857),
    Color(0xFF55D6BE),
    Color(0xFF66A8FF),
    Colors.white,
  ];

  ui.Image? _image;
  Object? _decodeError;
  _ImageEditorMode _mode = _ImageEditorMode.crop;
  Rect _cropRect = const Rect.fromLTWH(0, 0, 1, 1);
  Color _selectedColor = _palette.first;
  final List<_ImageAnnotationStroke> _strokes = <_ImageAnnotationStroke>[];
  _CropDragTarget? _cropDragTarget;
  Offset? _lastCropDragPoint;
  bool _isSaving = false;

  @override
  void initState() {
    super.initState();
    unawaited(_decodeImage());
  }

  Future<void> _decodeImage() async {
    try {
      final codec = await ui.instantiateImageCodec(widget.imageBytes);
      final frame = await codec.getNextFrame();
      if (!mounted) {
        return;
      }
      setState(() {
        _image = frame.image;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _decodeError = error;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final image = _image;
    return Scaffold(
      appBar: AppBar(
        title: Text(
          widget.fileName,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        actions: <Widget>[
          TextButton(
            onPressed: _isSaving
                ? null
                : () => Navigator.of(
                      context,
                    ).pop(
                        const _ImageEditorResult(bytes: null, fileName: null)),
            child: const Text('Original'),
          ),
          TextButton(
            onPressed: _isSaving || image == null ? null : _saveEditedImage,
            child: _isSaving
                ? const SizedBox.square(
                    dimension: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Text('Done'),
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: <Widget>[
            Expanded(child: Center(child: _buildImageStage(image))),
            _buildTools(),
          ],
        ),
      ),
    );
  }

  Widget _buildImageStage(ui.Image? image) {
    if (_decodeError != null) {
      return Padding(
        padding: const EdgeInsets.all(24),
        child: Text('Could not open image: $_decodeError'),
      );
    }
    if (image == null) {
      return const CircularProgressIndicator();
    }

    return LayoutBuilder(
      builder: (context, constraints) {
        final imageAspect = image.width / image.height;
        var stageWidth = constraints.maxWidth;
        var stageHeight = stageWidth / imageAspect;
        if (stageHeight > constraints.maxHeight) {
          stageHeight = constraints.maxHeight;
          stageWidth = stageHeight * imageAspect;
        }
        final stageSize = Size(stageWidth, stageHeight);
        return SizedBox(
          width: stageWidth,
          height: stageHeight,
          child: GestureDetector(
            onPanStart: (details) =>
                _handlePanStart(details.localPosition, stageSize),
            onPanUpdate: (details) => _handlePanUpdate(
              details.localPosition,
              details.delta,
              stageSize,
            ),
            onPanEnd: (_) => _handlePanEnd(),
            child: CustomPaint(
              painter: _ImageEditorPainter(
                image: image,
                cropRect: _cropRect,
                strokes: _strokes,
                mode: _mode,
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildTools() {
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 16),
      decoration: const BoxDecoration(
        color: Color(0xFF141519),
        border: Border(top: BorderSide(color: Color(0xFF27292F))),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: SegmentedButton<_ImageEditorMode>(
                  segments: const <ButtonSegment<_ImageEditorMode>>[
                    ButtonSegment<_ImageEditorMode>(
                      value: _ImageEditorMode.crop,
                      icon: Icon(Icons.crop_rounded),
                      label: Text('Crop'),
                    ),
                    ButtonSegment<_ImageEditorMode>(
                      value: _ImageEditorMode.draw,
                      icon: Icon(Icons.brush_rounded),
                      label: Text('Draw'),
                    ),
                  ],
                  selected: <_ImageEditorMode>{_mode},
                  onSelectionChanged: (selection) {
                    setState(() {
                      _mode = selection.first;
                    });
                  },
                ),
              ),
              const SizedBox(width: 10),
              IconButton.filledTonal(
                onPressed: _resetEdits,
                tooltip: 'Reset edits',
                icon: const Icon(Icons.restart_alt_rounded),
              ),
            ],
          ),
          if (_mode == _ImageEditorMode.draw) ...<Widget>[
            const SizedBox(height: 12),
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: _palette.map((color) {
                final selected = color == _selectedColor;
                return Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 5),
                  child: InkResponse(
                    onTap: () {
                      setState(() {
                        _selectedColor = color;
                      });
                    },
                    radius: 22,
                    child: Container(
                      width: 34,
                      height: 34,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: color,
                        border: Border.all(
                          color: selected
                              ? const Color(0xFF55D6BE)
                              : const Color(0xFF53617F),
                          width: selected ? 3 : 1,
                        ),
                      ),
                    ),
                  ),
                );
              }).toList(growable: false),
            ),
          ],
        ],
      ),
    );
  }

  void _handlePanStart(Offset localPosition, Size stageSize) {
    if (_mode == _ImageEditorMode.draw) {
      setState(() {
        _strokes.add(
          _ImageAnnotationStroke(
            color: _selectedColor,
            strokeWidth: 5,
            points: <Offset>[_normalizePoint(localPosition, stageSize)],
          ),
        );
      });
      return;
    }

    _cropDragTarget = _resolveCropDragTarget(localPosition, stageSize);
    _lastCropDragPoint = localPosition;
  }

  void _handlePanUpdate(Offset localPosition, Offset delta, Size stageSize) {
    if (_mode == _ImageEditorMode.draw) {
      if (_strokes.isEmpty) {
        return;
      }
      setState(() {
        _strokes.last.points.add(_normalizePoint(localPosition, stageSize));
      });
      return;
    }

    final target = _cropDragTarget;
    final previous = _lastCropDragPoint;
    if (target == null || previous == null) {
      return;
    }
    final normalizedDelta = Offset(
      delta.dx / stageSize.width,
      delta.dy / stageSize.height,
    );
    setState(() {
      _cropRect = _updatedCropRect(target, normalizedDelta);
      _lastCropDragPoint = localPosition;
    });
  }

  void _handlePanEnd() {
    _cropDragTarget = null;
    _lastCropDragPoint = null;
  }

  _CropDragTarget _resolveCropDragTarget(Offset point, Size stageSize) {
    final crop = _cropRectForStage(stageSize);
    const handleRadius = 32.0;
    final corners = <_CropDragTarget, Offset>{
      _CropDragTarget.topLeft: crop.topLeft,
      _CropDragTarget.topRight: crop.topRight,
      _CropDragTarget.bottomLeft: crop.bottomLeft,
      _CropDragTarget.bottomRight: crop.bottomRight,
    };
    for (final entry in corners.entries) {
      if ((entry.value - point).distance <= handleRadius) {
        return entry.key;
      }
    }
    return _CropDragTarget.move;
  }

  Rect _updatedCropRect(_CropDragTarget target, Offset delta) {
    var left = _cropRect.left;
    var top = _cropRect.top;
    var right = _cropRect.right;
    var bottom = _cropRect.bottom;

    switch (target) {
      case _CropDragTarget.move:
        final width = _cropRect.width;
        final height = _cropRect.height;
        left = (left + delta.dx).clamp(0.0, 1.0 - width);
        top = (top + delta.dy).clamp(0.0, 1.0 - height);
        right = left + width;
        bottom = top + height;
        break;
      case _CropDragTarget.topLeft:
        left = (left + delta.dx).clamp(0.0, right - _minCropSize);
        top = (top + delta.dy).clamp(0.0, bottom - _minCropSize);
        break;
      case _CropDragTarget.topRight:
        right = (right + delta.dx).clamp(left + _minCropSize, 1.0);
        top = (top + delta.dy).clamp(0.0, bottom - _minCropSize);
        break;
      case _CropDragTarget.bottomLeft:
        left = (left + delta.dx).clamp(0.0, right - _minCropSize);
        bottom = (bottom + delta.dy).clamp(top + _minCropSize, 1.0);
        break;
      case _CropDragTarget.bottomRight:
        right = (right + delta.dx).clamp(left + _minCropSize, 1.0);
        bottom = (bottom + delta.dy).clamp(top + _minCropSize, 1.0);
        break;
    }

    return Rect.fromLTRB(left, top, right, bottom);
  }

  Offset _normalizePoint(Offset point, Size stageSize) {
    return Offset(
      (point.dx / stageSize.width).clamp(0.0, 1.0),
      (point.dy / stageSize.height).clamp(0.0, 1.0),
    );
  }

  Rect _cropRectForStage(Size stageSize) {
    return Rect.fromLTRB(
      _cropRect.left * stageSize.width,
      _cropRect.top * stageSize.height,
      _cropRect.right * stageSize.width,
      _cropRect.bottom * stageSize.height,
    );
  }

  void _resetEdits() {
    setState(() {
      _cropRect = const Rect.fromLTWH(0, 0, 1, 1);
      _strokes.clear();
      _mode = _ImageEditorMode.crop;
    });
  }

  Future<void> _saveEditedImage() async {
    final image = _image;
    if (image == null) {
      return;
    }
    setState(() {
      _isSaving = true;
    });
    try {
      final editedBytes = await _renderEditedImage(
        image: image,
        cropRect: _cropRect,
        strokes: _strokes,
      );
      if (!mounted) {
        return;
      }
      Navigator.of(context).pop(
        _ImageEditorResult(
          bytes: editedBytes,
          fileName: _editedImageFileName(widget.fileName),
        ),
      );
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not save image edit: $error')),
      );
      setState(() {
        _isSaving = false;
      });
    }
  }
}

class _ImageAnnotationStroke {
  _ImageAnnotationStroke({
    required this.color,
    required this.strokeWidth,
    required this.points,
  });

  final Color color;
  final double strokeWidth;
  final List<Offset> points;
}

class _ImageEditorPainter extends CustomPainter {
  const _ImageEditorPainter({
    required this.image,
    required this.cropRect,
    required this.strokes,
    required this.mode,
  });

  final ui.Image image;
  final Rect cropRect;
  final List<_ImageAnnotationStroke> strokes;
  final _ImageEditorMode mode;

  @override
  void paint(Canvas canvas, Size size) {
    final imagePaint = Paint()..filterQuality = FilterQuality.high;
    canvas.drawImageRect(
      image,
      Rect.fromLTWH(0, 0, image.width.toDouble(), image.height.toDouble()),
      Offset.zero & size,
      imagePaint,
    );
    for (final stroke in strokes) {
      _paintStroke(canvas, size, stroke);
    }
    _paintCropOverlay(canvas, size);
  }

  void _paintStroke(Canvas canvas, Size size, _ImageAnnotationStroke stroke) {
    if (stroke.points.isEmpty) {
      return;
    }
    final paint = Paint()
      ..color = stroke.color
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke.strokeWidth;
    final path = Path()
      ..moveTo(
        stroke.points.first.dx * size.width,
        stroke.points.first.dy * size.height,
      );
    for (final point in stroke.points.skip(1)) {
      path.lineTo(point.dx * size.width, point.dy * size.height);
    }
    canvas.drawPath(path, paint);
  }

  void _paintCropOverlay(Canvas canvas, Size size) {
    final crop = Rect.fromLTRB(
      cropRect.left * size.width,
      cropRect.top * size.height,
      cropRect.right * size.width,
      cropRect.bottom * size.height,
    );
    final overlayPath = Path()
      ..addRect(Offset.zero & size)
      ..addRect(crop)
      ..fillType = PathFillType.evenOdd;
    canvas.drawPath(
      overlayPath,
      Paint()..color = Colors.black.withValues(alpha: 0.46),
    );
    final borderPaint = Paint()
      ..color =
          mode == _ImageEditorMode.crop ? const Color(0xFF55D6BE) : Colors.white
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.2;
    canvas.drawRect(crop, borderPaint);
    final handlePaint = Paint()..color = const Color(0xFF55D6BE);
    for (final corner in <Offset>[
      crop.topLeft,
      crop.topRight,
      crop.bottomLeft,
      crop.bottomRight,
    ]) {
      canvas.drawCircle(corner, 6, handlePaint);
    }
  }

  @override
  bool shouldRepaint(covariant _ImageEditorPainter oldDelegate) {
    return true;
  }
}

Future<Uint8List> _renderEditedImage({
  required ui.Image image,
  required Rect cropRect,
  required List<_ImageAnnotationStroke> strokes,
}) async {
  final imageWidth = image.width.toDouble();
  final imageHeight = image.height.toDouble();
  final sourceRect = Rect.fromLTRB(
    (cropRect.left * imageWidth).roundToDouble(),
    (cropRect.top * imageHeight).roundToDouble(),
    (cropRect.right * imageWidth).roundToDouble(),
    (cropRect.bottom * imageHeight).roundToDouble(),
  );
  final outputWidth = math.max(1, sourceRect.width.round());
  final outputHeight = math.max(1, sourceRect.height.round());
  final outputRect = Rect.fromLTWH(
    0,
    0,
    outputWidth.toDouble(),
    outputHeight.toDouble(),
  );
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder);
  canvas.drawImageRect(
    image,
    sourceRect,
    outputRect,
    Paint()..filterQuality = FilterQuality.high,
  );
  canvas.clipRect(outputRect);
  for (final stroke in strokes) {
    _paintEditedStroke(
      canvas: canvas,
      stroke: stroke,
      imageSize: Size(imageWidth, imageHeight),
      sourceRect: sourceRect,
    );
  }
  final picture = recorder.endRecording();
  final outputImage = await picture.toImage(outputWidth, outputHeight);
  final byteData = await outputImage.toByteData(format: ui.ImageByteFormat.png);
  if (byteData == null) {
    throw StateError('PNG encoder returned no bytes.');
  }
  return byteData.buffer.asUint8List();
}

void _paintEditedStroke({
  required Canvas canvas,
  required _ImageAnnotationStroke stroke,
  required Size imageSize,
  required Rect sourceRect,
}) {
  if (stroke.points.isEmpty) {
    return;
  }
  final paint = Paint()
    ..color = stroke.color
    ..strokeCap = StrokeCap.round
    ..strokeJoin = StrokeJoin.round
    ..style = PaintingStyle.stroke
    ..strokeWidth =
        stroke.strokeWidth * (imageSize.shortestSide / 420).clamp(1.0, 5.0);
  final first = _editedStrokePoint(stroke.points.first, imageSize, sourceRect);
  final path = Path()..moveTo(first.dx, first.dy);
  for (final point in stroke.points.skip(1)) {
    final editedPoint = _editedStrokePoint(point, imageSize, sourceRect);
    path.lineTo(editedPoint.dx, editedPoint.dy);
  }
  canvas.drawPath(path, paint);
}

Offset _editedStrokePoint(Offset point, Size imageSize, Rect sourceRect) {
  return Offset(
    point.dx * imageSize.width - sourceRect.left,
    point.dy * imageSize.height - sourceRect.top,
  );
}

String _editedImageFileName(String fileName) {
  final trimmed = fileName.trim();
  if (trimmed.isEmpty) {
    return 'edited-image.png';
  }
  final dotIndex = trimmed.lastIndexOf('.');
  if (dotIndex <= 0) {
    return '$trimmed-edited.png';
  }
  return '${trimmed.substring(0, dotIndex)}-edited.png';
}

@visibleForTesting
bool isAudioAttachmentDraftInput({required String fileName, String? mimeType}) {
  final normalizedMimeType = (mimeType ?? '').trim().toLowerCase();
  if (normalizedMimeType.startsWith('audio/')) {
    return true;
  }
  final normalizedName = fileName.trim().toLowerCase();
  return normalizedName.endsWith('.aac') ||
      normalizedName.endsWith('.aif') ||
      normalizedName.endsWith('.aiff') ||
      normalizedName.endsWith('.amr') ||
      normalizedName.endsWith('.flac') ||
      normalizedName.endsWith('.m4a') ||
      normalizedName.endsWith('.mp3') ||
      normalizedName.endsWith('.oga') ||
      normalizedName.endsWith('.ogg') ||
      normalizedName.endsWith('.opus') ||
      normalizedName.endsWith('.wav') ||
      normalizedName.endsWith('.webm');
}

@visibleForTesting
bool isVideoAttachmentDraftInput({required String fileName, String? mimeType}) {
  final normalizedMimeType = (mimeType ?? '').trim().toLowerCase();
  if (normalizedMimeType.startsWith('video/')) {
    return true;
  }
  final normalizedName = fileName.trim().toLowerCase();
  return normalizedName.endsWith('.avi') ||
      normalizedName.endsWith('.m4v') ||
      normalizedName.endsWith('.mkv') ||
      normalizedName.endsWith('.mov') ||
      normalizedName.endsWith('.mp4') ||
      normalizedName.endsWith('.mpeg') ||
      normalizedName.endsWith('.mpg');
}

@visibleForTesting
bool isCadAttachmentDraftInput({required String fileName, String? mimeType}) {
  return isCadAttachment(fileName: fileName, mimeType: mimeType);
}

@visibleForTesting
Widget buildImageEditorForTest({
  required Uint8List imageBytes,
  required String fileName,
}) {
  return _ImageEditorScreen(imageBytes: imageBytes, fileName: fileName);
}

@visibleForTesting
Widget buildComposerVoiceRecordingHarnessForTest({
  String sessionId = 'test-session',
  required TextEditingController controller,
  required AudioNoteRecorder Function() audioRecorderFactory,
  required Future<bool> Function(XFile audioFile, {String? message})
      onSendAudio,
  required Future<bool> Function(List<XFile> attachments, {String? prompt})
      onSendAttachments,
  Future<bool> Function()? onSend,
  String stagedText = '',
  bool stageAttachment = false,
  bool isProjectFactoryIntake = false,
  SlashCommandContext slashCommandContext = const SlashCommandContext(),
  Future<bool> Function(String commandId, String payload)? onSlashCommand,
}) {
  return _Composer(
    sessionId: sessionId,
    controller: controller,
    draft: _ComposerDraft(
      text: stagedText,
      attachments: stageAttachment
          ? <_PendingAttachmentDraft>[
              _PendingAttachmentDraft(
                file: XFile.fromData(
                  Uint8List.fromList(const <int>[1, 2, 3]),
                  name: 'staged-note.txt',
                  mimeType: 'text/plain',
                  path: 'staged-note.txt',
                ),
                name: 'staged-note.txt',
                kind: _AttachmentDraftKind.file,
                sizeBytes: 3,
              ),
            ]
          : const <_PendingAttachmentDraft>[],
    ),
    onDraftChanged: (_) {},
    onSend: onSend ?? () async => false,
    onSendAudio: onSendAudio,
    onSendAttachments: (attachments, {prompt}) {
      return onSendAttachments(
        attachments.map((attachment) => attachment.file).toList(),
        prompt: prompt,
      );
    },
    onBeginRecording: () async {},
    onSlashCommand: onSlashCommand ?? (_, __) async => false,
    slashCommandContext: slashCommandContext,
    audioRecorderFactory: audioRecorderFactory,
    isBusy: false,
    voiceEnabled: true,
    imageAttachmentsEnabled: true,
    fileAttachmentsEnabled: true,
    voiceStatusText: 'Audio transcription ready.',
    isProjectFactoryIntake: isProjectFactoryIntake,
  );
}

class _ComposerDraft {
  const _ComposerDraft({
    this.text = '',
    this.attachments = const <_PendingAttachmentDraft>[],
    this.codexRunOptions = const CodexRunOptions(),
  });

  final String text;
  final List<_PendingAttachmentDraft> attachments;
  final CodexRunOptions codexRunOptions;

  bool get isEmpty =>
      text.trim().isEmpty && attachments.isEmpty && codexRunOptions.isEmpty;
}

class _VoiceStatusCard extends StatelessWidget {
  const _VoiceStatusCard({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.color,
    this.trailing,
    this.titleMaxLines = 1,
    this.subtitleMaxLines = 2,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final Color color;
  final Widget? trailing;
  final int titleMaxLines;
  final int subtitleMaxLines;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: const Color(0xFF1F2126),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        children: <Widget>[
          Icon(icon, color: color),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Text(
                  title,
                  maxLines: titleMaxLines,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 2),
                Text(
                  subtitle,
                  maxLines: subtitleMaxLines,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: Color(0xFF939BAD)),
                ),
              ],
            ),
          ),
          if (trailing != null) ...<Widget>[
            const SizedBox(width: 12),
            trailing!,
          ],
        ],
      ),
    );
  }
}

class _PendingAttachmentTray extends StatelessWidget {
  const _PendingAttachmentTray({
    required this.attachments,
    required this.busy,
    required this.isProjectFactoryIntake,
    required this.onRemove,
    required this.onRoleChanged,
    required this.onClearAll,
    required this.expanded,
    required this.onToggleExpanded,
  });

  final List<_PendingAttachmentDraft> attachments;
  final bool busy;
  final bool isProjectFactoryIntake;
  final ValueChanged<_PendingAttachmentDraft> onRemove;
  final void Function(
    _PendingAttachmentDraft attachment,
    ProjectAssetRole? role,
  ) onRoleChanged;
  final VoidCallback onClearAll;
  final bool expanded;
  final VoidCallback onToggleExpanded;

  @override
  Widget build(BuildContext context) {
    final imageCount =
        attachments.where((attachment) => attachment.isImage).length;
    final audioCount =
        attachments.where((attachment) => attachment.isAudio).length;
    final videoCount =
        attachments.where((attachment) => attachment.isVideo).length;
    final fileCount = attachments.length - imageCount - audioCount - videoCount;

    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: const Color(0xFF1F2126),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: const Color(0xFF353840)),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          LayoutBuilder(
            builder: (context, constraints) {
              final useStackedHeader = constraints.maxWidth < 320;
              final statusPill = _StatusPill(
                label: '${attachments.length} selected',
                backgroundColor: const Color(0xFF26282E),
                foregroundColor: const Color(0xFFCBCED7),
              );

              if (useStackedHeader) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(
                      children: <Widget>[
                        const Expanded(
                          child: Text(
                            'Attachments ready',
                            style: TextStyle(fontWeight: FontWeight.w700),
                          ),
                        ),
                        const SizedBox(width: 8),
                        statusPill,
                        IconButton(
                          onPressed: onToggleExpanded,
                          tooltip: expanded
                              ? 'Collapse attachments'
                              : 'Expand attachments',
                          icon: Icon(
                            expanded
                                ? Icons.expand_less_rounded
                                : Icons.expand_more_rounded,
                          ),
                        ),
                      ],
                    ),
                    Align(
                      alignment: Alignment.centerRight,
                      child: TextButton(
                        onPressed: busy ? null : onClearAll,
                        child: const Text('Clear all'),
                      ),
                    ),
                  ],
                );
              }

              return Row(
                children: <Widget>[
                  const Expanded(
                    child: Text(
                      'Attachments ready',
                      style: TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  statusPill,
                  const SizedBox(width: 8),
                  IconButton(
                    onPressed: onToggleExpanded,
                    tooltip: expanded
                        ? 'Collapse attachments'
                        : 'Expand attachments',
                    icon: Icon(
                      expanded
                          ? Icons.expand_less_rounded
                          : Icons.expand_more_rounded,
                    ),
                  ),
                  const SizedBox(width: 4),
                  TextButton(
                    onPressed: busy ? null : onClearAll,
                    child: const Text('Clear all'),
                  ),
                ],
              );
            },
          ),
          const SizedBox(height: 4),
          Align(
            alignment: Alignment.centerLeft,
            child: Text(
              _buildAttachmentTraySummary(
                totalCount: attachments.length,
                imageCount: imageCount,
                audioCount: audioCount,
                videoCount: videoCount,
                fileCount: fileCount,
              ),
              style: const TextStyle(color: Color(0xFF939BAD), height: 1.4),
            ),
          ),
          if (expanded) ...<Widget>[
            const SizedBox(height: 10),
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 220),
              child: ListView.separated(
                shrinkWrap: true,
                itemCount: attachments.length,
                separatorBuilder: (context, index) => const SizedBox(height: 8),
                itemBuilder: (context, index) {
                  final attachment = attachments[index];
                  return _PendingAttachmentRow(
                    attachment: attachment,
                    busy: busy,
                    showProjectAssetRole: isProjectFactoryIntake,
                    onRemove: () => onRemove(attachment),
                    onRoleChanged: (role) => onRoleChanged(attachment, role),
                  );
                },
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _PendingAttachmentRow extends StatelessWidget {
  const _PendingAttachmentRow({
    required this.attachment,
    required this.busy,
    required this.showProjectAssetRole,
    required this.onRemove,
    required this.onRoleChanged,
  });

  final _PendingAttachmentDraft attachment;
  final bool busy;
  final bool showProjectAssetRole;
  final VoidCallback onRemove;
  final ValueChanged<ProjectAssetRole?> onRoleChanged;

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        _AttachmentPreview(attachment: attachment),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: <Widget>[
                  _StatusPill(
                    label: attachment.badgeLabel,
                    backgroundColor: attachment.isImage
                        ? const Color(0xFF11352E)
                        : attachment.isAudio
                            ? const Color(0xFF3B1521)
                            : attachment.isVideo
                                ? const Color(0xFF2E245F)
                                : const Color(0xFF26282E),
                    foregroundColor: attachment.isImage
                        ? const Color(0xFF9FF0DC)
                        : attachment.isAudio
                            ? const Color(0xFFFFB3B3)
                            : attachment.isVideo
                                ? const Color(0xFFC9C0FF)
                                : const Color(0xFFCBCED7),
                  ),
                  if (attachment.sizeBytes != null) ...<Widget>[
                    Text(
                      _formatAttachmentSize(attachment.sizeBytes!),
                      style: const TextStyle(
                        color: Color(0xFF939BAD),
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ],
              ),
              const SizedBox(height: 8),
              Text(
                attachment.name,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
              if (showProjectAssetRole) ...<Widget>[
                const SizedBox(height: 8),
                _ProjectAssetRoleSelector(
                  value: attachment.projectAssetRole,
                  enabled: !busy,
                  onChanged: onRoleChanged,
                ),
              ],
            ],
          ),
        ),
        IconButton(
          onPressed: busy ? null : onRemove,
          tooltip: 'Remove attachment',
          icon: const Icon(Icons.close_rounded),
        ),
      ],
    );
  }
}

class _ProjectAssetRoleSelector extends StatelessWidget {
  const _ProjectAssetRoleSelector({
    required this.value,
    required this.enabled,
    required this.onChanged,
  });

  final ProjectAssetRole? value;
  final bool enabled;
  final ValueChanged<ProjectAssetRole?> onChanged;

  @override
  Widget build(BuildContext context) {
    return DropdownButtonFormField<ProjectAssetRole?>(
      initialValue: value,
      isDense: true,
      decoration: const InputDecoration(
        labelText: 'New Project asset',
        contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      ),
      items: <DropdownMenuItem<ProjectAssetRole?>>[
        const DropdownMenuItem<ProjectAssetRole?>(
          value: null,
          child: Text('Chat context only'),
        ),
        for (final role in ProjectAssetRole.values)
          DropdownMenuItem<ProjectAssetRole?>(
            value: role,
            child: Text(role.label),
          ),
      ],
      onChanged: enabled ? onChanged : null,
    );
  }
}

class _AttachmentPreview extends StatelessWidget {
  const _AttachmentPreview({required this.attachment});

  final _PendingAttachmentDraft attachment;

  @override
  Widget build(BuildContext context) {
    final previewBytes = attachment.previewBytes;
    if (attachment.isImage && previewBytes != null) {
      return ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: Image.memory(
          previewBytes,
          width: 60,
          height: 60,
          fit: BoxFit.cover,
          errorBuilder: (context, error, stackTrace) {
            return const _AttachmentFallbackIcon(
              icon: Icons.broken_image_outlined,
            );
          },
        ),
      );
    }

    return _AttachmentFallbackIcon(
      icon: attachment.isAudio
          ? Icons.graphic_eq_rounded
          : attachment.isVideo
              ? Icons.movie_outlined
              : Icons.insert_drive_file_outlined,
    );
  }
}

class _AttachmentFallbackIcon extends StatelessWidget {
  const _AttachmentFallbackIcon({required this.icon});

  final IconData icon;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 60,
      height: 60,
      decoration: BoxDecoration(
        color: const Color(0xFF31405F),
        borderRadius: BorderRadius.circular(12),
      ),
      alignment: Alignment.center,
      child: Icon(icon, color: const Color(0xFFE8ECF8)),
    );
  }
}

String _formatAttachmentSize(int sizeBytes) {
  if (sizeBytes < 1024) {
    return '$sizeBytes B';
  }
  if (sizeBytes < 1024 * 1024) {
    return '${(sizeBytes / 1024).toStringAsFixed(1)} KB';
  }
  return '${(sizeBytes / (1024 * 1024)).toStringAsFixed(1)} MB';
}

String _buildAttachmentTraySummary({
  required int totalCount,
  required int imageCount,
  required int audioCount,
  required int videoCount,
  required int fileCount,
}) {
  if (totalCount == 1 && imageCount == 1) {
    return 'One image is ready. Add optional instructions or send it as-is.';
  }
  if (totalCount == 1 && audioCount == 1) {
    return 'One voice note is ready. Add optional instructions or send it as-is.';
  }
  if (totalCount == 1 && videoCount == 1) {
    return 'One video is ready. Tell Codex what to inspect.';
  }
  if (totalCount == 1 && fileCount == 1) {
    return 'One file is ready. Tell Codex what you want from it.';
  }

  final parts = <String>[];
  if (imageCount > 0) {
    parts.add('$imageCount image${imageCount == 1 ? '' : 's'}');
  }
  if (audioCount > 0) {
    parts.add('$audioCount voice note${audioCount == 1 ? '' : 's'}');
  }
  if (videoCount > 0) {
    parts.add('$videoCount video${videoCount == 1 ? '' : 's'}');
  }
  if (fileCount > 0) {
    parts.add('$fileCount file${fileCount == 1 ? '' : 's'}');
  }
  return '${parts.join(' and ')} queued. They will be sent together in one Codex turn.';
}

class _CodexOptionTray extends StatelessWidget {
  const _CodexOptionTray({required this.options});

  final CodexRunOptions options;

  @override
  Widget build(BuildContext context) {
    final pills = <Widget>[
      if (options.profile?.trim().isNotEmpty ?? false)
        _StatusPill(
          label: 'profile:${options.profile!.trim()}',
          backgroundColor: const Color(0xFF2D3037),
          foregroundColor: const Color(0xFFB7C8F8),
        ),
      if (options.searchEnabled)
        const _StatusPill(
          label: 'search',
          backgroundColor: Color(0xFF1F4D45),
          foregroundColor: Color(0xFFB6F4E4),
        ),
      ...options.skillIds.map(
        (skillId) => _StatusPill(
          label: skillId,
          backgroundColor: const Color(0xFF3A2714),
          foregroundColor: const Color(0xFFFFD9A3),
        ),
      ),
      ...options.mcpServerIds.map(
        (serverId) => _StatusPill(
          label: 'mcp:$serverId',
          backgroundColor: const Color(0xFF2F2146),
          foregroundColor: const Color(0xFFD9C2FF),
        ),
      ),
      if (options.configOverrides.isNotEmpty)
        const _StatusPill(
          label: 'config',
          backgroundColor: Color(0xFF2E3239),
          foregroundColor: Color(0xFFC1C6D1),
        ),
    ];

    return Align(
      alignment: Alignment.centerLeft,
      child: Wrap(spacing: 8, runSpacing: 8, children: pills),
    );
  }
}

List<String> _recommendedCodexSkillIds({
  required String? agentProfileId,
  required String? agentProfileName,
}) {
  final profileSignals = <String>[
    agentProfileId ?? '',
    agentProfileName ?? '',
  ].join(' ').toLowerCase();
  final recommended = <String>[];

  if (profileSignals.contains('agent_creator') ||
      profileSignals.contains('creator')) {
    recommended.add('skill-creator');
  }
  if (profileSignals.contains('android') ||
      profileSignals.contains('release') ||
      profileSignals.contains('deploy')) {
    recommended.add('codex-mobile-android-release');
  }
  return recommended;
}

Set<String> normalizeSelectedCodexMcpServerIds(
  CodexToolingSnapshot? tooling,
  Iterable<String> selectedIds,
) {
  if (tooling == null) {
    return <String>{};
  }
  final selectableIds = {
    for (final server in tooling.mcpServers)
      if (server.selectable) server.serverId,
  };
  return selectedIds.where(selectableIds.contains).toSet();
}

class _McpAppOpenRequest {
  const _McpAppOpenRequest({required this.app, this.focusHint});

  final CodexMcpApp app;
  final String? focusHint;
}

_McpAppOpenRequest? _matchMcpAppOpenCommand(
  String rawMessage,
  CodexToolingSnapshot? tooling,
) {
  final apps = tooling?.mcpApps ?? const <CodexMcpApp>[];
  if (apps.isEmpty) {
    return null;
  }
  final normalized = _normalizeMcpAppLookupToken(rawMessage);
  if (normalized.isEmpty) {
    return null;
  }

  String? target;
  for (final prefix in const <String>['open ', 'launch ', 'show ']) {
    if (normalized.startsWith(prefix)) {
      target = normalized.substring(prefix.length).trim();
      break;
    }
  }
  if (target == null) {
    return null;
  }

  target = target.replaceFirst(RegExp(r'^(the|this|that)\s+'), '');
  target = target.replaceFirst(RegExp(r'^(mcp\s+app|app|mcp)\s+'), '');
  target = target.trim();

  final genericMatch = RegExp(r'^(mcp\s+apps?|apps?)\b').firstMatch(target);
  if (genericMatch != null) {
    final focusHint = target.substring(genericMatch.end).trim();
    if (apps.length == 1) {
      return _McpAppOpenRequest(
        app: apps.single,
        focusHint: _normalizeFocusHint(focusHint),
      );
    }
    return null;
  }

  for (final app in apps) {
    final candidates = <String>{
      _normalizeMcpAppLookupToken(app.appId),
      _normalizeMcpAppLookupToken(app.name),
      _normalizeMcpAppLookupToken(app.recommendedServerId),
    };
    for (final candidate in candidates) {
      if (target == candidate) {
        return _McpAppOpenRequest(app: app);
      }
      if (target.startsWith('$candidate ')) {
        final trailing = target.substring(candidate.length).trim();
        return _McpAppOpenRequest(
          app: app,
          focusHint: _normalizeFocusHint(trailing),
        );
      }
    }
  }
  return null;
}

String? _normalizeFocusHint(String rawValue) {
  var normalized = rawValue.trim();
  if (normalized.isEmpty) {
    return null;
  }
  normalized = normalized.replaceFirst(RegExp(r'^(for|about|on)\s+'), '');
  normalized = normalized.replaceFirst(RegExp(r'^(the|this|that)\s+'), '');
  normalized = normalized.replaceFirst(RegExp(r'^(project|repo)\s+'), '');
  normalized = normalized.trim();
  return normalized.isEmpty ? null : normalized;
}

String _normalizeMcpAppLookupToken(String value) {
  return value.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), ' ').trim();
}

List<Map<String, dynamic>>? _extractMcpPreviewProjects(
  Object? previewResult, {
  int limit = 12,
}) {
  if (previewResult is! Map<String, dynamic>) {
    return null;
  }
  final projects = previewResult['projects'];
  if (projects is! List<dynamic>) {
    return null;
  }
  return projects
      .whereType<Map<String, dynamic>>()
      .take(limit)
      .toList(growable: false);
}

String _prettyMcpPreviewJson(Object? value) {
  if (value == null) {
    return 'No preview result.';
  }
  try {
    return const JsonEncoder.withIndent('  ').convert(value);
  } catch (_) {
    return value.toString();
  }
}

class _CodexToolsSheet extends StatefulWidget {
  const _CodexToolsSheet({
    required this.initialOptions,
    required this.tooling,
    required this.errorText,
    required this.loading,
    required this.onInstallApp,
    required this.onOpenApp,
    this.agentProfileId,
    this.agentProfileName,
  });

  final CodexRunOptions initialOptions;
  final CodexToolingSnapshot? tooling;
  final String? errorText;
  final bool loading;
  final Future<CodexToolingSnapshot?> Function(CodexMcpApp app) onInstallApp;
  final Future<void> Function(CodexMcpApp app) onOpenApp;
  final String? agentProfileId;
  final String? agentProfileName;

  @override
  State<_CodexToolsSheet> createState() => _CodexToolsSheetState();
}

class _CodexToolsSheetState extends State<_CodexToolsSheet> {
  late final TextEditingController _profileController;
  late final TextEditingController _configOverridesController;
  late bool _searchEnabled;
  late Set<String> _selectedSkillIds;
  late Set<String> _selectedMcpServerIds;
  CodexToolingSnapshot? _tooling;
  String? _errorText;
  bool _isInstallingApp = false;
  String? _installingAppId;

  @override
  void initState() {
    super.initState();
    _profileController = TextEditingController(
      text: widget.initialOptions.profile ?? '',
    );
    _configOverridesController = TextEditingController(
      text: widget.initialOptions.configOverrides.join('\n'),
    );
    _searchEnabled = widget.initialOptions.searchEnabled;
    _selectedSkillIds = widget.initialOptions.skillIds.toSet();
    _selectedMcpServerIds = widget.initialOptions.mcpServerIds.toSet();
    _tooling = widget.tooling;
    _selectedMcpServerIds = normalizeSelectedCodexMcpServerIds(
      _tooling,
      _selectedMcpServerIds,
    );
    _errorText = widget.errorText;
  }

  @override
  void dispose() {
    _profileController.dispose();
    _configOverridesController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final tooling = _tooling;
    final status = tooling?.status;
    final insetBottom = MediaQuery.viewInsetsOf(context).bottom;
    final recommendedSkillIds = _recommendedSkillIds();
    final orderedSkills =
        tooling == null ? const <CodexSkill>[] : _orderedSkills(tooling.skills);

    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(bottom: insetBottom),
        child: SingleChildScrollView(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                const ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(Icons.tune_rounded),
                  title: Text('Codex tools'),
                  subtitle: Text(
                    'Use real local Codex skills, MCP apps, profiles, and status.',
                  ),
                ),
                if (widget.loading || _isInstallingApp)
                  const Padding(
                    padding: EdgeInsets.only(bottom: 12),
                    child: LinearProgressIndicator(minHeight: 3),
                  ),
                if (_errorText != null)
                  Container(
                    width: double.infinity,
                    margin: const EdgeInsets.only(bottom: 12),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: const Color(0xFF3B1521),
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: const Color(0xFFFF7A7A)),
                    ),
                    child: Text(
                      _errorText!,
                      style: const TextStyle(color: Color(0xFFFFD7D7)),
                    ),
                  ),
                if (status != null)
                  Container(
                    width: double.infinity,
                    margin: const EdgeInsets.only(bottom: 12),
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: const Color(0xFF1F2126),
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: const Color(0xFF33363E)),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Row(
                          children: <Widget>[
                            Icon(
                              status.loggedIn
                                  ? Icons.verified_user_outlined
                                  : Icons.error_outline_rounded,
                              color: status.loggedIn
                                  ? const Color(0xFF55D6BE)
                                  : const Color(0xFFFF7A7A),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Text(
                                status.statusSummary,
                                style: const TextStyle(
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        Text(
                          'Command: ${status.command}'
                          '${status.version == null ? '' : ' · ${status.version}'}',
                          style: const TextStyle(color: Color(0xFF939BAD)),
                        ),
                        if (status.usageSummary != null) ...<Widget>[
                          const SizedBox(height: 8),
                          Text(
                            status.usageSummary!,
                            style: const TextStyle(color: Color(0xFF939BAD)),
                          ),
                        ],
                      ],
                    ),
                  ),
                TextField(
                  controller: _profileController,
                  decoration: InputDecoration(
                    labelText: 'Codex profile',
                    hintText: 'safe',
                    helperText: tooling == null || tooling.profiles.isEmpty
                        ? 'Optional. Enter a profile name from ~/.codex/config.toml if you use one.'
                        : 'Available profiles: ${tooling.profiles.map((profile) => profile.name).join(', ')}',
                  ),
                ),
                const SizedBox(height: 10),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  value: _searchEnabled,
                  onChanged: (value) {
                    setState(() {
                      _searchEnabled = value;
                    });
                  },
                  title: const Text('Enable web search'),
                  subtitle: const Text(
                    'Adds `--search` to the local Codex run.',
                  ),
                ),
                const SizedBox(height: 12),
                Text(
                  'Installed skills',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                if (recommendedSkillIds.isNotEmpty) ...<Widget>[
                  const SizedBox(height: 4),
                  Text(
                    'Recommended for this agent: ${recommendedSkillIds.join(', ')}',
                    style: const TextStyle(color: Color(0xFF939BAD)),
                  ),
                ],
                const SizedBox(height: 8),
                if (tooling == null || tooling.skills.isEmpty)
                  const Text(
                    'No Codex skills were discovered for this backend user.',
                    style: TextStyle(color: Color(0xFF939BAD)),
                  )
                else
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: orderedSkills.map((skill) {
                      final selected = _selectedSkillIds.contains(
                        skill.skillId,
                      );
                      return FilterChip(
                        selected: selected,
                        label: Text(skill.skillId),
                        tooltip:
                            '${skill.description}\nSource: ${skill.source}',
                        onSelected: (value) {
                          setState(() {
                            if (value) {
                              _selectedSkillIds.add(skill.skillId);
                            } else {
                              _selectedSkillIds.remove(skill.skillId);
                            }
                          });
                        },
                      );
                    }).toList(),
                  ),
                const SizedBox(height: 14),
                Text(
                  'Available MCP apps',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 8),
                if (tooling == null || tooling.mcpApps.isEmpty)
                  const Text(
                    'No repo MCP apps were discovered for this backend.',
                    style: TextStyle(color: Color(0xFF939BAD)),
                  )
                else
                  Column(
                    children: tooling.mcpApps
                        .map((app) => _buildMcpAppCard(context, app))
                        .toList(),
                  ),
                const SizedBox(height: 14),
                Text(
                  'Configured MCP servers',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 8),
                if (tooling != null &&
                    !tooling.mcpServerInventoryComplete) ...<Widget>[
                  Container(
                    width: double.infinity,
                    margin: const EdgeInsets.only(bottom: 10),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: const Color(0xFF3A2714),
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: const Color(0xFF7C5A2A)),
                    ),
                    child: Text(
                      'Codex MCP inventory is incomplete, so direct MCP server selection is temporarily unavailable.\n'
                      '${tooling.mcpError ?? "Retry `codex mcp list` when the CLI is healthy."}',
                      style: const TextStyle(color: Color(0xFFFFD9A3)),
                    ),
                  ),
                ],
                if (tooling == null || tooling.mcpServers.isEmpty)
                  Text(
                    tooling?.mcpRawOutput?.trim().isNotEmpty == true
                        ? tooling!.mcpRawOutput!
                        : 'No MCP servers were reported by `codex mcp list`.',
                    style: const TextStyle(color: Color(0xFF939BAD)),
                  )
                else
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: tooling.mcpServers.map((server) {
                      final selected = _selectedMcpServerIds.contains(
                        server.serverId,
                      );
                      return FilterChip(
                        selected: selected,
                        label: Text(server.serverId),
                        tooltip: server.selectableReason == null
                            ? server.summary
                            : '${server.summary}\n${server.selectableReason}',
                        onSelected: server.selectable
                            ? (value) {
                                setState(() {
                                  if (value) {
                                    _selectedMcpServerIds.add(server.serverId);
                                  } else {
                                    _selectedMcpServerIds.remove(
                                      server.serverId,
                                    );
                                  }
                                });
                              }
                            : null,
                      );
                    }).toList(),
                  ),
                const SizedBox(height: 14),
                TextField(
                  controller: _configOverridesController,
                  minLines: 2,
                  maxLines: 4,
                  decoration: const InputDecoration(
                    labelText: 'Extra Codex config overrides',
                    hintText: 'One `key=value` override per line',
                  ),
                ),
                const SizedBox(height: 16),
                Row(
                  children: <Widget>[
                    TextButton(
                      onPressed: () {
                        Navigator.of(context).pop(const CodexRunOptions());
                      },
                      child: const Text('Clear'),
                    ),
                    const Spacer(),
                    FilledButton(
                      onPressed: () {
                        Navigator.of(context).pop(_buildResult());
                      },
                      child: const Text('Save'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  List<String> _recommendedSkillIds() {
    return _recommendedCodexSkillIds(
      agentProfileId: widget.agentProfileId,
      agentProfileName: widget.agentProfileName,
    );
  }

  List<CodexSkill> _orderedSkills(List<CodexSkill> skills) {
    final recommendedSkillIds = _recommendedSkillIds().toSet();
    final ordered = skills.toList();
    ordered.sort((left, right) {
      final leftRank = _skillOrderRank(
        left,
        recommendedSkillIds: recommendedSkillIds,
      );
      final rightRank = _skillOrderRank(
        right,
        recommendedSkillIds: recommendedSkillIds,
      );
      if (leftRank != rightRank) {
        return leftRank.compareTo(rightRank);
      }
      return left.skillId.compareTo(right.skillId);
    });
    return ordered;
  }

  int _skillOrderRank(
    CodexSkill skill, {
    required Set<String> recommendedSkillIds,
  }) {
    if (_selectedSkillIds.contains(skill.skillId)) {
      return 0;
    }
    if (recommendedSkillIds.contains(skill.skillId)) {
      return 1;
    }
    return switch (skill.source) {
      'repo' => 2,
      'system' => 3,
      'user' => 4,
      'plugin' => 5,
      _ => 6,
    };
  }

  Widget _buildMcpAppCard(BuildContext context, CodexMcpApp app) {
    final theme = Theme.of(context);
    final isSelected = _selectedMcpServerIds.contains(app.recommendedServerId);
    final isInstalling = _installingAppId == app.appId;
    final validationError = app.validationError?.trim();
    final lookupError = app.lookupError?.trim();
    final protocolError = app.protocolError?.trim();
    final hasInstallBlockingError = (validationError?.isNotEmpty ?? false) ||
        (lookupError?.isNotEmpty ?? false) ||
        (protocolError?.isNotEmpty ?? false);
    final preview = app.preview;
    final previewResult = preview?.result;
    final launchSummary = app.launchSummary;
    final toolCount = app.tools.length;
    final resourceCount = app.resources.length;
    final promptCount = app.prompts.length;
    final installStateStyle = _mcpAppInstallStateStyle(app);
    final actionLabel = switch (app.installState) {
      'drifted' => 'Reconcile & enable',
      'disabled' when app.configMatches == false => 'Reconcile & enable',
      'disabled' => 'Re-enable & use',
      _ => 'Install & enable',
    };
    final installHelpText = _mcpAppInstallHelpText(
      app,
      hasInstallBlockingError: hasInstallBlockingError,
    );

    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: const Color(0xFF1B1C21),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: installStateStyle.$2),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      app.name,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      app.description,
                      style: const TextStyle(color: Color(0xFFC7CBD5)),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 12),
              _StatusPill(
                label: installStateStyle.$1,
                backgroundColor: installStateStyle.$2,
                foregroundColor: installStateStyle.$3,
              ),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: <Widget>[
              _StatusPill(
                label: 'server:${app.recommendedServerId}',
                backgroundColor: const Color(0xFF33363E),
                foregroundColor: const Color(0xFFDCE5FF),
              ),
              _StatusPill(
                label: '$toolCount tool${toolCount == 1 ? '' : 's'}',
                backgroundColor: const Color(0xFF3A2714),
                foregroundColor: const Color(0xFFFFD9A3),
              ),
              if (resourceCount > 0)
                _StatusPill(
                  label:
                      '$resourceCount resource${resourceCount == 1 ? '' : 's'}',
                  backgroundColor: const Color(0xFF1D3D52),
                  foregroundColor: const Color(0xFFBFE8FF),
                ),
              if (promptCount > 0)
                _StatusPill(
                  label: '$promptCount prompt${promptCount == 1 ? '' : 's'}',
                  backgroundColor: const Color(0xFF2F2146),
                  foregroundColor: const Color(0xFFD9C2FF),
                ),
              if (app.supportsUiExtension)
                const _StatusPill(
                  label: 'ui',
                  backgroundColor: Color(0xFF32481D),
                  foregroundColor: Color(0xFFD5F5B6),
                ),
              ...app.tags.map(
                (tag) => _StatusPill(
                  label: tag,
                  backgroundColor: const Color(0xFF2E3239),
                  foregroundColor: const Color(0xFFC1C6D1),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Text(
            'Launch: $launchSummary',
            style: const TextStyle(color: Color(0xFF939BAD)),
          ),
          if (validationError != null &&
              validationError.isNotEmpty) ...<Widget>[
            const SizedBox(height: 10),
            Text(
              'Spec validation failed: $validationError',
              style: const TextStyle(color: Color(0xFFFFB3B3)),
            ),
          ],
          if (lookupError != null && lookupError.isNotEmpty) ...<Widget>[
            const SizedBox(height: 10),
            Text(
              'Installed server state is unreadable: $lookupError',
              style: const TextStyle(color: Color(0xFFFFD9A3)),
            ),
          ],
          if (protocolError != null && protocolError.isNotEmpty) ...<Widget>[
            const SizedBox(height: 10),
            Text(
              'Protocol check failed: $protocolError',
              style: const TextStyle(color: Color(0xFFFFB3B3)),
            ),
          ],
          if (app.driftSummary != null &&
              app.driftSummary!.trim().isNotEmpty) ...<Widget>[
            const SizedBox(height: 10),
            Text(
              'Stored Codex config drifted: ${app.driftSummary!}',
              style: const TextStyle(color: Color(0xFFFFD9A3)),
            ),
          ],
          if (app.disabledReason != null &&
              app.disabledReason!.trim().isNotEmpty) ...<Widget>[
            const SizedBox(height: 10),
            Text(
              'Stored server is disabled: ${app.disabledReason!}',
              style: const TextStyle(color: Color(0xFFFFD9A3)),
            ),
          ],
          if (preview != null) ...<Widget>[
            const SizedBox(height: 12),
            Text(
              'Preview from `${preview.toolName}`',
              style: theme.textTheme.bodyMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 8),
            _buildMcpPreviewCard(previewResult),
            if (preview.isError && preview.error != null) ...<Widget>[
              const SizedBox(height: 8),
              Text(
                preview.error!,
                style: const TextStyle(color: Color(0xFFFFB3B3)),
              ),
            ],
          ],
          if (toolCount > 0) ...<Widget>[
            const SizedBox(height: 12),
            Text(
              'Tools: ${app.tools.map((tool) => tool.name).join(', ')}',
              style: const TextStyle(color: Color(0xFF939BAD)),
            ),
          ],
          const SizedBox(height: 12),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: <Widget>[
              FilledButton.tonalIcon(
                onPressed: () => widget.onOpenApp(app),
                icon: const Icon(Icons.open_in_full_rounded),
                label: const Text('Open app'),
              ),
              if (app.installed)
                FilledButton.tonalIcon(
                  onPressed: () {
                    setState(() {
                      if (isSelected) {
                        _selectedMcpServerIds.remove(app.recommendedServerId);
                      } else {
                        _selectedMcpServerIds.add(app.recommendedServerId);
                      }
                    });
                  },
                  icon: Icon(
                    isSelected ? Icons.check_circle_outline : Icons.add_link,
                  ),
                  label: Text(
                    isSelected ? 'Enabled for run' : 'Enable for run',
                  ),
                )
              else
                FilledButton.icon(
                  onPressed: isInstalling || hasInstallBlockingError
                      ? null
                      : () => _handleInstallApp(app),
                  icon: isInstalling
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.download_for_offline_outlined),
                  label: Text(actionLabel),
                ),
              SizedBox(
                width: 360,
                child: Text(
                  installHelpText,
                  style: const TextStyle(color: Color(0xFF939BAD)),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  (String, Color, Color) _mcpAppInstallStateStyle(CodexMcpApp app) {
    return switch (app.installState) {
      'matching' => (
          'matching',
          const Color(0xFF1F4D45),
          const Color(0xFFB6F4E4),
        ),
      'drifted' => (
          'drifted',
          const Color(0xFF5A3A16),
          const Color(0xFFFFD9A3),
        ),
      'disabled' when app.configMatches == false => (
          'disabled-drifted',
          const Color(0xFF5A3A16),
          const Color(0xFFFFD9A3),
        ),
      'disabled' => (
          'disabled',
          const Color(0xFF5A3A16),
          const Color(0xFFFFD9A3),
        ),
      'protocol-broken' => (
          'protocol-broken',
          const Color(0xFF5A1F28),
          const Color(0xFFFFC4CB),
        ),
      'unreadable' => (
          'unreadable',
          const Color(0xFF5A3A16),
          const Color(0xFFFFD9A3),
        ),
      'invalid' => (
          'invalid',
          const Color(0xFF5A1F28),
          const Color(0xFFFFC4CB),
        ),
      _ => ('missing', const Color(0xFF2E3239), const Color(0xFFC1C6D1)),
    };
  }

  String _mcpAppInstallHelpText(
    CodexMcpApp app, {
    required bool hasInstallBlockingError,
  }) {
    if (app.installed) {
      return 'Installed into Codex and ready for selection.';
    }
    if (hasInstallBlockingError) {
      return switch (app.installState) {
        'unreadable' =>
          'Codex could not read the existing stored server state safely. Fix that before installing or reconciling this app.',
        _ =>
          'Fix the app spec or server health first. Invalid apps are shown for diagnosis only.',
      };
    }
    return switch (app.installState) {
      'drifted' =>
        'The stored Codex server config no longer matches this repo app. Reconcile it and select it for this run.',
      'disabled' when app.configMatches == false =>
        'The stored Codex server is disabled and no longer matches this repo app. Reconcile it and select it for this run.',
      'disabled' =>
        'The stored Codex server exists but is disabled. Re-enable it and select it for this run.',
      _ =>
        'Registers the repo app with `codex mcp add` and selects it for this run.',
    };
  }

  Widget _buildMcpPreviewCard(Object? previewResult) {
    final projects = _extractMcpPreviewProjects(previewResult, limit: 5);
    if (projects != null && projects.isNotEmpty) {
      return Container(
        width: double.infinity,
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: const Color(0xFF15171A),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: const Color(0xFF2D3037)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: projects.map((project) {
            final name = project['name']?.toString() ?? 'project';
            final languages =
                (project['detected_languages'] as List<dynamic>? ??
                        const <dynamic>[])
                    .map((item) => item.toString())
                    .where((item) => item.isNotEmpty)
                    .join(', ');
            final signatures = (project['signature_files'] as List<dynamic>? ??
                    const <dynamic>[])
                .map((item) => item.toString())
                .where((item) => item.isNotEmpty)
                .join(', ');
            return Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    name,
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                  if (languages.isNotEmpty)
                    Text(
                      languages,
                      style: const TextStyle(color: Color(0xFF939BAD)),
                    ),
                  if (signatures.isNotEmpty)
                    Text(
                      signatures,
                      style: const TextStyle(color: Color(0xFF939BAD)),
                    ),
                ],
              ),
            );
          }).toList(),
        ),
      );
    }

    final pretty = _prettyMcpPreviewJson(previewResult);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFF15171A),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: const Color(0xFF2D3037)),
      ),
      child: SelectableText(
        pretty,
        style: const TextStyle(
          color: Color(0xFFDCE5FF),
          fontFamily: 'monospace',
          fontSize: 12,
        ),
      ),
    );
  }

  Future<void> _handleInstallApp(CodexMcpApp app) async {
    setState(() {
      _isInstallingApp = true;
      _installingAppId = app.appId;
      _errorText = null;
    });

    try {
      final snapshot = await widget.onInstallApp(app);
      if (!mounted) {
        return;
      }
      setState(() {
        _tooling = snapshot ?? _tooling;
        _selectedMcpServerIds = normalizeSelectedCodexMcpServerIds(
          _tooling,
          _selectedMcpServerIds,
        );
        if (_tooling?.mcpServers.any(
              (server) =>
                  server.serverId == app.recommendedServerId &&
                  server.selectable,
            ) ??
            false) {
          _selectedMcpServerIds.add(app.recommendedServerId);
        }
        _isInstallingApp = false;
        _installingAppId = null;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _isInstallingApp = false;
        _installingAppId = null;
        _errorText = 'Failed to install `${app.name}`.\n$error';
      });
    }
  }

  CodexRunOptions _buildResult() {
    final profile = _profileController.text.trim();
    final overrides = _configOverridesController.text
        .split('\n')
        .map((line) => line.trim())
        .where((line) => line.isNotEmpty)
        .toList(growable: false);
    final skillIds = _selectedSkillIds.toList()..sort();
    final normalizedMcpServerIds = normalizeSelectedCodexMcpServerIds(
      _tooling,
      _selectedMcpServerIds,
    );
    final mcpServerIds = normalizedMcpServerIds.toList()..sort();
    return CodexRunOptions(
      profile: profile.isEmpty ? null : profile,
      searchEnabled: _searchEnabled,
      skillIds: skillIds,
      mcpServerIds: mcpServerIds,
      configOverrides: overrides,
    );
  }
}

class _StatusPill extends StatelessWidget {
  const _StatusPill({
    required this.label,
    required this.backgroundColor,
    required this.foregroundColor,
  });

  final String label;
  final Color backgroundColor;
  final Color foregroundColor;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: backgroundColor,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: foregroundColor,
          fontSize: 12,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}

class _McpAppHostScreen extends StatefulWidget {
  const _McpAppHostScreen({
    required this.apps,
    required this.initialAppId,
    this.focusHint,
  });

  final List<CodexMcpApp> apps;
  final String initialAppId;
  final String? focusHint;

  @override
  State<_McpAppHostScreen> createState() => _McpAppHostScreenState();
}

class _McpAppHostScreenState extends State<_McpAppHostScreen> {
  late String _selectedAppId;

  @override
  void initState() {
    super.initState();
    _selectedAppId = widget.initialAppId;
  }

  @override
  Widget build(BuildContext context) {
    final app = widget.apps.firstWhere(
      (candidate) => candidate.appId == _selectedAppId,
      orElse: () => widget.apps.first,
    );
    final theme = Theme.of(context);
    final previewProjects = _extractMcpPreviewProjects(app.preview?.result);
    final preview = app.preview;
    final installState = app.installState;
    final focusProjectName = _resolvedProjectFocusName(
      previewProjects,
      widget.focusHint,
    );

    return Scaffold(
      backgroundColor: const Color(0xFF0F1012),
      appBar: AppBar(
        backgroundColor: const Color(0xFF181A1D),
        foregroundColor: Colors.white,
        title: Text(app.name),
        leading: IconButton(
          tooltip: 'Close app',
          onPressed: () => Navigator.of(context).pop(),
          icon: const Icon(Icons.close_rounded),
        ),
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 20, 20, 28),
          children: <Widget>[
            if (widget.apps.length > 1) ...<Widget>[
              Text(
                'Apps',
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: widget.apps.map((candidate) {
                  final selected = candidate.appId == app.appId;
                  return ChoiceChip(
                    selected: selected,
                    label: Text(candidate.name),
                    onSelected: (_) {
                      setState(() {
                        _selectedAppId = candidate.appId;
                      });
                    },
                  );
                }).toList(),
              ),
              const SizedBox(height: 18),
            ],
            Text(
              app.description,
              style: theme.textTheme.titleMedium?.copyWith(
                color: const Color(0xFFDCE5FF),
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 8),
            const Text(
              'This MCP app is open full-screen. Close it to return to chat.',
              style: TextStyle(color: Color(0xFF939BAD)),
            ),
            const SizedBox(height: 16),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: <Widget>[
                _StatusPill(
                  label: installState,
                  backgroundColor: const Color(0xFF33363E),
                  foregroundColor: const Color(0xFFDCE5FF),
                ),
                _StatusPill(
                  label: 'server:${app.recommendedServerId}',
                  backgroundColor: const Color(0xFF1F4D45),
                  foregroundColor: const Color(0xFFB6F4E4),
                ),
                ...app.tags.map(
                  (tag) => _StatusPill(
                    label: tag,
                    backgroundColor: const Color(0xFF2E3239),
                    foregroundColor: const Color(0xFFC1C6D1),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 18),
            if (focusProjectName != null) ...<Widget>[
              _McpAppNoticeCard(
                tone: _McpAppNoticeTone.info,
                title: 'Focused from your command',
                message:
                    'Showing `${app.name}` with attention on project `$focusProjectName`.',
              ),
              const SizedBox(height: 12),
            ],
            if (app.lookupError?.trim().isNotEmpty ?? false)
              _McpAppNoticeCard(
                tone: _McpAppNoticeTone.warning,
                title: 'Stored server state needs attention',
                message: app.lookupError!.trim(),
              ),
            if (app.protocolError?.trim().isNotEmpty ?? false)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: _McpAppNoticeCard(
                  tone: _McpAppNoticeTone.error,
                  title: 'Protocol inspection failed',
                  message: app.protocolError!.trim(),
                ),
              ),
            if (app.driftSummary?.trim().isNotEmpty ?? false)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: _McpAppNoticeCard(
                  tone: _McpAppNoticeTone.warning,
                  title: 'Stored Codex config drifted',
                  message: app.driftSummary!.trim(),
                ),
              ),
            const SizedBox(height: 18),
            Text(
              preview == null ? 'App payload' : 'Live preview',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 10),
            if (previewProjects != null && previewProjects.isNotEmpty)
              ...previewProjects.map(
                (project) => Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: _McpProjectPreviewCard(
                    project: project,
                    highlighted: _projectMatchesFocus(
                      project,
                      focusProjectName,
                    ),
                  ),
                ),
              )
            else
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: const Color(0xFF15171A),
                  borderRadius: BorderRadius.circular(18),
                  border: Border.all(color: const Color(0xFF2D3037)),
                ),
                child: SelectableText(
                  _prettyMcpPreviewJson(preview?.result),
                  style: const TextStyle(
                    color: Color(0xFFDCE5FF),
                    fontFamily: 'monospace',
                    fontSize: 12,
                  ),
                ),
              ),
            const SizedBox(height: 18),
            Text(
              'Capabilities',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 10),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: const Color(0xFF1B1C21),
                borderRadius: BorderRadius.circular(18),
                border: Border.all(color: const Color(0xFF2D3037)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    'Tools: ${app.tools.isEmpty ? "none" : app.tools.map((tool) => tool.name).join(", ")}',
                    style: const TextStyle(color: Color(0xFFC7CBD5)),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Resources: ${app.resources.isEmpty ? "none" : app.resources.map((resource) => resource.name).join(", ")}',
                    style: const TextStyle(color: Color(0xFFC7CBD5)),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Prompts: ${app.prompts.isEmpty ? "none" : app.prompts.map((prompt) => prompt.name).join(", ")}',
                    style: const TextStyle(color: Color(0xFFC7CBD5)),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

enum _McpAppNoticeTone { info, warning, error }

class _McpAppNoticeCard extends StatelessWidget {
  const _McpAppNoticeCard({
    required this.tone,
    required this.title,
    required this.message,
  });

  final _McpAppNoticeTone tone;
  final String title;
  final String message;

  @override
  Widget build(BuildContext context) {
    final backgroundColor = switch (tone) {
      _McpAppNoticeTone.info => const Color(0xFF1D3D52),
      _McpAppNoticeTone.warning => const Color(0xFF3A2714),
      _McpAppNoticeTone.error => const Color(0xFF431B27),
    };
    final borderColor = switch (tone) {
      _McpAppNoticeTone.info => const Color(0xFF2D6587),
      _McpAppNoticeTone.warning => const Color(0xFF7C5A2A),
      _McpAppNoticeTone.error => const Color(0xFF8B3D4D),
    };
    final foregroundColor = switch (tone) {
      _McpAppNoticeTone.info => const Color(0xFFBFE8FF),
      _McpAppNoticeTone.warning => const Color(0xFFFFD9A3),
      _McpAppNoticeTone.error => const Color(0xFFFFC4CB),
    };

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: backgroundColor,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(
            title,
            style: TextStyle(
              color: foregroundColor,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 6),
          Text(message, style: TextStyle(color: foregroundColor)),
        ],
      ),
    );
  }
}

class _McpProjectPreviewCard extends StatelessWidget {
  const _McpProjectPreviewCard({
    required this.project,
    this.highlighted = false,
  });

  final Map<String, dynamic> project;
  final bool highlighted;

  @override
  Widget build(BuildContext context) {
    final name = project['name']?.toString() ?? 'project';
    final path = project['path']?.toString() ?? '';
    final languages =
        (project['detected_languages'] as List<dynamic>? ?? const <dynamic>[])
            .map((item) => item.toString())
            .where((item) => item.isNotEmpty)
            .join(', ');
    final signatures =
        (project['signature_files'] as List<dynamic>? ?? const <dynamic>[])
            .map((item) => item.toString())
            .where((item) => item.isNotEmpty)
            .join(', ');
    final readme = project['readme_excerpt']?.toString().trim();

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF1B1C21),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(
          color:
              highlighted ? const Color(0xFF55D6BE) : const Color(0xFF2D3037),
          width: highlighted ? 2 : 1,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          if (highlighted) ...<Widget>[
            const _StatusPill(
              label: 'focused',
              backgroundColor: Color(0xFF1F4D45),
              foregroundColor: Color(0xFFB6F4E4),
            ),
            const SizedBox(height: 10),
          ],
          Text(
            name,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
          ),
          if (path.isNotEmpty) ...<Widget>[
            const SizedBox(height: 6),
            Text(path, style: const TextStyle(color: Color(0xFF939BAD))),
          ],
          if (languages.isNotEmpty) ...<Widget>[
            const SizedBox(height: 10),
            Text(languages, style: const TextStyle(color: Color(0xFFDCE5FF))),
          ],
          if (signatures.isNotEmpty) ...<Widget>[
            const SizedBox(height: 8),
            Text(signatures, style: const TextStyle(color: Color(0xFF939BAD))),
          ],
          if (readme != null && readme.isNotEmpty) ...<Widget>[
            const SizedBox(height: 12),
            Text(readme, style: const TextStyle(color: Color(0xFFC7CBD5))),
          ],
        ],
      ),
    );
  }
}

String? _resolvedProjectFocusName(
  List<Map<String, dynamic>>? projects,
  String? focusHint,
) {
  final normalizedHint = _normalizeFocusHint(focusHint ?? '');
  if (normalizedHint == null || normalizedHint.isEmpty) {
    return null;
  }
  if (projects == null || projects.isEmpty) {
    return normalizedHint;
  }
  for (final project in projects) {
    final name = project['name']?.toString();
    if (name == null || name.trim().isEmpty) {
      continue;
    }
    if (_normalizeMcpAppLookupToken(name) ==
        _normalizeMcpAppLookupToken(normalizedHint)) {
      return name;
    }
  }
  return normalizedHint;
}

bool _projectMatchesFocus(
  Map<String, dynamic> project,
  String? focusProjectName,
) {
  if (focusProjectName == null || focusProjectName.trim().isEmpty) {
    return false;
  }
  final projectName = project['name']?.toString();
  if (projectName == null || projectName.trim().isEmpty) {
    return false;
  }
  return _normalizeMcpAppLookupToken(projectName) ==
      _normalizeMcpAppLookupToken(focusProjectName);
}

class _ChatTimelineEntry {
  const _ChatTimelineEntry.separator(this.separatorDate) : message = null;

  const _ChatTimelineEntry.message(this.message) : separatorDate = null;

  final DateTime? separatorDate;
  final ChatMessage? message;
}

class _ChatDaySeparator extends StatelessWidget {
  const _ChatDaySeparator({super.key, required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(0, 8, 0, 14),
      child: Center(
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
          decoration: BoxDecoration(
            color: const Color(0xFF202227),
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: const Color(0xFF2C2F36)),
          ),
          child: Text(
            label,
            style: const TextStyle(
              color: Color(0xFFDCE5FF),
              fontSize: 12,
              fontWeight: FontWeight.w600,
            ),
          ),
        ),
      ),
    );
  }
}


/// Draggable border of the persistent sidebar (double click resets it).
class _SidebarResizeHandle extends StatefulWidget {
  const _SidebarResizeHandle({
    required this.active,
    required this.onDragStart,
    required this.onDrag,
    required this.onDragEnd,
    required this.onReset,
  });

  final bool active;
  final VoidCallback onDragStart;

  /// Total horizontal travel since the drag started.
  final ValueChanged<double> onDrag;
  final VoidCallback onDragEnd;
  final VoidCallback onReset;

  @override
  State<_SidebarResizeHandle> createState() => _SidebarResizeHandleState();
}

class _SidebarResizeHandleState extends State<_SidebarResizeHandle> {
  bool _hover = false;
  double _startX = 0;

  @override
  Widget build(BuildContext context) {
    final highlight = _hover || widget.active;
    return Semantics(
      label: 'Cambiar el ancho de la barra lateral',
      child: MouseRegion(
        cursor: SystemMouseCursors.resizeColumn,
        onEnter: (_) => setState(() => _hover = true),
        onExit: (_) => setState(() => _hover = false),
        child: GestureDetector(
          key: const ValueKey('sidebar-resize-handle'),
          behavior: HitTestBehavior.opaque,
          dragStartBehavior: DragStartBehavior.down,
          onHorizontalDragDown: (details) {
            _startX = details.globalPosition.dx;
            widget.onDragStart();
          },
          onHorizontalDragUpdate: (details) =>
              widget.onDrag(details.globalPosition.dx - _startX),
          onHorizontalDragEnd: (_) => widget.onDragEnd(),
          onDoubleTap: widget.onReset,
          child: SizedBox(
            width: 8,
            child: Center(
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 120),
                width: highlight ? 3 : 1,
                color: highlight
                    ? Theme.of(context).colorScheme.primary.withValues(alpha: .7)
                    : AppPalette.border,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
