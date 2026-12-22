import 'package:flutter/material.dart';

import '../models/chat_message.dart';
import '../models/voice_mode.dart';
import '../services/voice_mode_controller.dart' show VoiceLine;
import 'chat_bubble.dart';

/// A line of the chat with a role, as the message the agents' chat paints.
ChatMessage voiceLineMessage(VoiceLine line) {
  final bubble = line.bubble;
  final activities = bubble?.activities ?? const [];
  final status = switch (line.jobStatus) {
    _ when line.sending => ChatMessageStatus.sending,
    _ when line.fromBruno => ChatMessageStatus.completed,
    'pending' || 'running' => ChatMessageStatus.pending,
    'failed' => ChatMessageStatus.failed,
    'cancelled' => ChatMessageStatus.cancelled,
    _ => ChatMessageStatus.completed,
  };
  final told = status == ChatMessageStatus.failed ||
      status == ChatMessageStatus.cancelled;
  return ChatMessage(
    id: line.key ?? 'equipo-${line.id}',
    // What the role told while it worked is already in the activity.
    text: activities.isEmpty || told ? line.text : bubble!.reply,
    isUser: line.fromBruno,
    authorType: line.fromBruno
        ? ChatMessageAuthorType.human
        : ChatMessageAuthorType.assistant,
    agentLabel: line.fromBruno ? null : line.speaker,
    status: status,
    reasonCode:
        line.steered ? ChatMessageReasonCode.steeredIntoRunningTurn : null,
    createdAt: line.createdAt,
    updatedAt: line.createdAt,
    jobId: line.jobId,
    jobStatus: line.jobStatus,
    jobPhase: bubble?.phase,
    jobLatestActivity: line.working ? line.activity : null,
    activities: activities,
    jobElapsedSeconds: bubble?.elapsedSeconds,
    attachments: line.attachments,
  );
}

/// The chat with a role, newest at the bottom, with the same bubbles as the
/// agents' chat plus the quick answers of Equipo.
class TeamConversation extends StatefulWidget {
  const TeamConversation({
    super.key,
    this.roleName,
    required this.lines,
    required this.roles,
    this.showEmptyHint = false,
    this.onOption,
    this.attachmentBaseUrl,
    this.onLinkTap,
    this.onCancelTask,
  });

  final String? roleName;
  final List<VoiceLine> lines;
  final List<VoiceRole> roles;
  final bool showEmptyHint;

  /// Bruno taps a quick answer under a reply that asks for a decision.
  final void Function(VoiceLine line, String option)? onOption;

  /// Bridge the photos of the chat are loaded from.
  final String? attachmentBaseUrl;
  final Future<void> Function(String target, String? sessionId)? onLinkTap;
  final Future<void> Function(String jobId)? onCancelTask;

  @override
  State<TeamConversation> createState() => _TeamConversationState();
}

class _TeamConversationState extends State<TeamConversation> {
  final Set<int> _collapsed = <int>{};

  /// Painting a long reply with its activity costs: a line that did not
  /// change keeps its widget while another one is being written.
  final Map<int, (Object, Widget)> _built = <int, (Object, Widget)>{};

  final ScrollController _scroll = ScrollController();
  late int? _lastSaid = _newestSaid();

  int? _newestSaid() =>
      widget.lines.reversed.where((l) => l.fromBruno).firstOrNull?.id;

  /// What Bruno sends is always in view, also if he was reading further up.
  @override
  void didUpdateWidget(TeamConversation oldWidget) {
    super.didUpdateWidget(oldWidget);
    final said = _newestSaid();
    if (said == _lastSaid) return;
    _lastSaid = said;
    if (said == null) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients || _scroll.offset <= 0) return;
      _scroll.animateTo(0,
          duration: const Duration(milliseconds: 220), curve: Curves.easeOut);
    });
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  void _toggle(VoiceLine line) => setState(() {
        if (!_collapsed.remove(line.id)) _collapsed.add(line.id);
      });

  /// The session whose files a line links to (a notice has none of its own).
  String? _sessionOf(VoiceLine line) =>
      line.sessionId ??
      widget.lines.reversed.map((l) => l.sessionId).nonNulls.firstOrNull ??
      widget.roles.where((r) => r.id == line.roleId).firstOrNull?.sessionId;

  Widget _line(VoiceLine line, double width) {
    final collapsed = _collapsed.contains(line.id);
    final signature = (
      line.text,
      line.sending,
      line.steered,
      line.jobStatus,
      line.activity,
      (line.bubble?.phase, line.bubble?.elapsedSeconds, line.bubble?.reply,
          line.bubble?.version),
      line.createdAt,
      (line.key, line.sessionId, line.attachments, line.options),
      (collapsed, width),
    );
    final known = _built[line.id];
    if (known != null && known.$1 == signature) return known.$2;
    final built = _build(line, width, collapsed);
    _built[line.id] = (signature, built);
    return built;
  }

  Widget _build(VoiceLine line, double width, bool collapsed) {
    final accent = widget.roles
            .where((r) => r.id == line.roleId)
            .firstOrNull
            ?.color ??
        const Color(0xFF4F8DFD);
    final jobId = line.jobId;
    return Align(
      key: ValueKey<int>(line.id),
      alignment: line.fromBruno ? Alignment.centerRight : Alignment.centerLeft,
      child: Column(
        crossAxisAlignment: line.fromBruno
            ? CrossAxisAlignment.end
            : CrossAxisAlignment.start,
        children: <Widget>[
          ChatBubble(
            key: ValueKey<String>('voice-line-${line.id}'),
            message: voiceLineMessage(line),
            generatorColor: accent,
            isCollapsed: collapsed,
            onToggleCollapsed: () => _toggle(line),
            attachmentBaseUrl: widget.attachmentBaseUrl,
            onLinkTap: widget.onLinkTap == null
                ? null
                : (target) => widget.onLinkTap!(target, _sessionOf(line)),
            onCancelJob:
                line.working && jobId != null && widget.onCancelTask != null
                    ? () => widget.onCancelTask!(jobId)
                    : null,
          ),
          if (!line.fromBruno &&
              line.options.isNotEmpty &&
              widget.onOption != null)
            _QuickAnswers(
              options: line.options,
              accent: accent,
              maxWidth: width * 0.94,
              onTap: (option) => widget.onOption!(line, option),
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final lines = widget.lines;
    if (lines.isEmpty) {
      if (!widget.showEmptyHint) return const SizedBox.shrink();
      return Center(
        child: Text(
            'Acá vas a leer la charla con ${widget.roleName ?? 'el equipo'}',
            style: const TextStyle(color: Colors.white38, fontSize: 16)),
      );
    }
    final width = MediaQuery.sizeOf(context).width;
    final ids = <int>{for (final line in lines) line.id};
    _built.removeWhere((id, _) => !ids.contains(id));
    return Scrollbar(
      controller: _scroll,
      child: ListView.builder(
        controller: _scroll,
        key: const ValueKey('voice-conversation'),
        reverse: true,
        padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
        itemCount: lines.length,
        // What Bruno unfolded stays unfolded when new lines arrive.
        findChildIndexCallback: (key) {
          final at = lines.indexWhere((l) => ValueKey<int>(l.id) == key);
          return at < 0 ? null : lines.length - 1 - at;
        },
        itemBuilder: (context, i) => _line(lines[lines.length - 1 - i], width),
      ),
    );
  }
}

/// Big buttons with the answers the role proposed: tapping one is the same
/// as saying it. Bruno can always ignore them and talk or type.
class _QuickAnswers extends StatelessWidget {
  const _QuickAnswers(
      {required this.options,
      required this.accent,
      required this.maxWidth,
      required this.onTap});

  final List<String> options;
  final Color accent;
  final double maxWidth;
  final ValueChanged<String> onTap;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 2, bottom: 6),
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: maxWidth),
        child: Wrap(
          key: const ValueKey('voice-quick-answers'),
          spacing: 8,
          runSpacing: 8,
          children: <Widget>[
            for (var i = 0; i < options.length; i++)
              Semantics(
                button: true,
                label: 'Responder: ${options[i]}',
                excludeSemantics: true,
                child: i == 0
                    ? FilledButton(
                        key: ValueKey('voice-quick-answer-$i'),
                        style: FilledButton.styleFrom(
                          backgroundColor: accent,
                          foregroundColor: Colors.black,
                          minimumSize: const Size(96, 52),
                          padding: const EdgeInsets.symmetric(horizontal: 20),
                          textStyle: const TextStyle(
                              fontSize: 17, fontWeight: FontWeight.w700),
                          shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(14)),
                        ),
                        onPressed: () => onTap(options[i]),
                        child: Text(options[i]),
                      )
                    : OutlinedButton(
                        key: ValueKey('voice-quick-answer-$i'),
                        style: OutlinedButton.styleFrom(
                          foregroundColor: Colors.white,
                          side: BorderSide(
                              color: accent.withValues(alpha: 0.8), width: 1.5),
                          minimumSize: const Size(96, 52),
                          padding: const EdgeInsets.symmetric(horizontal: 20),
                          textStyle: const TextStyle(
                              fontSize: 17, fontWeight: FontWeight.w600),
                          shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(14)),
                        ),
                        onPressed: () => onTap(options[i]),
                        child: Text(options[i]),
                      ),
              ),
          ],
        ),
      ),
    );
  }
}
