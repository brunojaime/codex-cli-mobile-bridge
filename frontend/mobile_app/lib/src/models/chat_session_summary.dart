import 'agent_configuration.dart';
import 'conversation_product.dart';
import 'reviewer_lifecycle_state.dart';

class ChatSessionSummary {
  const ChatSessionSummary({
    required this.id,
    required this.title,
    this.archivedAt,
    required this.workspacePath,
    required this.workspaceName,
    this.turnSummariesEnabled = false,
    this.turnSummaryCount = 0,
    this.agentProfileId = 'default',
    this.agentProfileName = 'Generator',
    this.agentProfileColor = '#55D6BE',
    required this.createdAt,
    required this.updatedAt,
    this.agentConfiguration = kDefaultAgentConfiguration,
    this.providerSessionId,
    this.reviewerProviderSessionId,
    this.activeAgentRunId,
    this.activeAgentTurnIndex = 0,
    this.autoModeEnabled = false,
    this.autoMaxTurns = 0,
    this.autoReviewerPrompt,
    this.autoTurnIndex = 0,
    this.reviewerState = ReviewerLifecycleState.off,
    this.conversationProduct,
    this.topicDescription,
    this.lastMessageAt,
    this.lastMessagePreview,
    this.hasPendingMessages = false,
    this.hasFullAgentConfiguration = true,
    this.agentLabels = const {},
    this.isMultiAgent,
    this.originRole,
  });

  final String id;
  final String title;
  final DateTime? archivedAt;
  final String workspacePath;
  final String workspaceName;
  final bool turnSummariesEnabled;
  final int turnSummaryCount;
  final String agentProfileId;
  final String agentProfileName;
  final String agentProfileColor;
  final String? providerSessionId;
  final String? reviewerProviderSessionId;
  final String? activeAgentRunId;
  final int activeAgentTurnIndex;
  final AgentConfiguration agentConfiguration;
  final bool autoModeEnabled;
  final int autoMaxTurns;
  final String? autoReviewerPrompt;
  final int autoTurnIndex;
  final ReviewerLifecycleState reviewerState;
  final ConversationProduct? conversationProduct;
  final String? topicDescription;
  final DateTime createdAt;
  final DateTime updatedAt;
  final DateTime? lastMessageAt;
  final String? lastMessagePreview;
  final bool hasPendingMessages;
  final bool hasFullAgentConfiguration;
  final Map<String, String> agentLabels;
  final bool? isMultiAgent;

  /// Rol que abrió el chat como ejecución («ingeniera»…); null si lo abrió Bruno.
  final String? originRole;
  bool get isArchived => archivedAt != null;
  DateTime get latestActivityAt => lastMessageAt ?? createdAt;

  factory ChatSessionSummary.fromJson(Map<String, dynamic> json) {
    final rawAgentConfiguration = json['agent_configuration'];
    return ChatSessionSummary(
      agentLabels: (json['agent_labels'] as Map<String, dynamic>? ?? const {})
          .map((key, value) => MapEntry(key, value as String)),
      isMultiAgent: json['is_multi_agent'] as bool?,
      originRole: json['origin_role'] as String?,
      id: json['id'] as String,
      title: json['title'] as String,
      archivedAt: json['archived_at'] != null
          ? DateTime.parse(json['archived_at'] as String)
          : null,
      workspacePath: json['workspace_path'] as String,
      workspaceName: json['workspace_name'] as String,
      turnSummariesEnabled: json['turn_summaries_enabled'] as bool? ?? false,
      turnSummaryCount: json['turn_summary_count'] as int? ?? 0,
      agentProfileId: json['agent_profile_id'] as String? ?? 'default',
      agentProfileName: json['agent_profile_name'] as String? ?? 'Generator',
      agentProfileColor: json['agent_profile_color'] as String? ?? '#55D6BE',
      providerSessionId: json['provider_session_id'] as String?,
      reviewerProviderSessionId:
          json['reviewer_provider_session_id'] as String?,
      activeAgentRunId: json['active_agent_run_id'] as String?,
      activeAgentTurnIndex: json['active_agent_turn_index'] as int? ?? 0,
      agentConfiguration: rawAgentConfiguration is Map<String, dynamic>
          ? AgentConfiguration.fromJson(rawAgentConfiguration)
          : kDefaultAgentConfiguration,
      autoModeEnabled: json['auto_mode_enabled'] as bool? ?? false,
      autoMaxTurns: json['auto_max_turns'] as int? ?? 0,
      autoReviewerPrompt: json['auto_reviewer_prompt'] as String?,
      autoTurnIndex: json['auto_turn_index'] as int? ?? 0,
      reviewerState: reviewerLifecycleStateFromJson(
        json['reviewer_state'] as String?,
      ),
      conversationProduct: json['conversation_product'] is Map<String, dynamic>
          ? ConversationProduct.fromJson(
              json['conversation_product'] as Map<String, dynamic>,
            )
          : null,
      topicDescription: json['topic_description'] as String?,
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
      lastMessageAt: json['last_message_at'] != null
          ? DateTime.parse(json['last_message_at'] as String)
          : null,
      lastMessagePreview: json['last_message_preview'] as String?,
      hasPendingMessages: json['has_pending_messages'] as bool? ?? false,
      hasFullAgentConfiguration:
          json['has_full_agent_configuration'] as bool? ?? true,
    );
  }
}
