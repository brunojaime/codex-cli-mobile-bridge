import 'package:flutter/painting.dart';

import 'agent_activity.dart';
import 'chat_message.dart';

class VoiceRole {
  const VoiceRole({
    required this.id,
    required this.name,
    required this.voice,
    required this.colorHex,
    required this.summary,
    this.sessionId,
    this.isDefault = false,
    this.features = const <String>[],
  });

  factory VoiceRole.fromJson(Map<String, dynamic> json) {
    return VoiceRole(
      id: json['id'] as String,
      name: json['name'] as String,
      voice: json['voice'] as String,
      colorHex: json['color_hex'] as String? ?? '#4F8DFD',
      summary: json['summary'] as String? ?? '',
      sessionId: json['session_id'] as String?,
      isDefault: json['default'] as bool? ?? false,
      features: ((json['features'] as List<dynamic>?) ?? const <dynamic>[])
          .map((item) => item.toString())
          .toList(),
    );
  }

  final String id;
  final String name;
  final String voice;
  final String colorHex;
  final String summary;
  final String? sessionId;
  final bool isDefault;

  /// What this Bridge takes in the chats of Equipo («attachments»,
  /// «steering», «rich»); empty on older ones.
  final List<String> features;

  Color get color => colorFromHex(colorHex);
}

class VoiceTurn {
  const VoiceTurn({
    required this.roleId,
    required this.roleName,
    required this.roleSource,
    required this.voice,
    required this.colorHex,
    required this.transcript,
    required this.message,
    required this.sessionId,
    required this.jobId,
    this.replacesJobId,
    this.steered = false,
    this.messageId,
    this.attachments = const <ChatMessageAttachment>[],
  });

  factory VoiceTurn.fromJson(Map<String, dynamic> json) {
    return VoiceTurn(
      roleId: json['role_id'] as String,
      roleName: json['role_name'] as String,
      roleSource: json['role_source'] as String? ?? 'default',
      voice: json['voice'] as String,
      colorHex: json['color_hex'] as String? ?? '#4F8DFD',
      transcript: json['transcript'] as String? ?? '',
      message: json['message'] as String? ?? '',
      sessionId: json['session_id'] as String,
      jobId: json['job_id'] as String,
      replacesJobId: json['replaces_job_id'] as String?,
      steered: json['steered'] as bool? ?? false,
      messageId: json['message_id'] as String?,
      attachments: voiceAttachmentsFrom(json['attachments']),
    );
  }

  final String roleId;
  final String roleName;
  final String roleSource;
  final String voice;
  final String colorHex;
  final String transcript;
  final String message;
  final String sessionId;
  final String jobId;

  /// Continuation: this turn joined the previous one (cut at a pause), whose
  /// reply no longer goes.
  final String? replacesJobId;

  /// It joined the task in progress ([jobId]): that reply answers it too.
  final bool steered;
  final String? messageId;
  final List<ChatMessageAttachment> attachments;

  Color get color => colorFromHex(colorHex);
}

List<ChatMessageAttachment> voiceAttachmentsFrom(Object? raw) => raw is List
    ? raw
        .whereType<Map<String, dynamic>>()
        .map(ChatMessageAttachment.fromJson)
        .toList(growable: false)
    : const <ChatMessageAttachment>[];

/// What the reply bubble of the agents' chat shows besides the text. Null on
/// Bridges that only send the text.
class VoiceBubble {
  const VoiceBubble({
    this.sessionId,
    this.phase,
    this.elapsedSeconds,
    this.reply = '',
    this.activities = const <AgentActivity>[],
    this.version = '',
  });

  /// [known]: the activities already here, when the Bridge says they are the
  /// same ones it would send.
  static VoiceBubble? fromJson(Map<String, dynamic> json,
      {VoiceBubble? known}) {
    final version = json['activities_version'] as String?;
    if (version == null) return null;
    final raw = json['activities'];
    return VoiceBubble(
      sessionId: json['session_id'] as String?,
      phase: json['phase'] as String?,
      elapsedSeconds: json['elapsed_seconds'] as int?,
      reply: json['reply'] as String? ?? '',
      activities: raw == null
          ? known?.activities ?? const <AgentActivity>[]
          : parseAgentActivities(raw),
      version: version,
    );
  }

  final String? sessionId;
  final String? phase;
  final int? elapsedSeconds;

  /// Only the answer: what it told while working is in [activities].
  final String reply;
  final List<AgentActivity> activities;
  final String version;
}

Color colorFromHex(String hex) {
  final cleaned = hex.replaceFirst('#', '');
  final value = int.tryParse(cleaned.length == 6 ? 'FF$cleaned' : cleaned, radix: 16);
  return Color(value ?? 0xFF4F8DFD);
}

/// Splits a reply into speakable chunks so playback can start with the first
/// sentence while the next ones are synthesized.
List<String> splitIntoSpeechChunks(String text, {int maxChars = 220}) {
  final normalized = text.replaceAll(RegExp(r'\s+'), ' ').trim();
  if (normalized.isEmpty) {
    return const <String>[];
  }
  final sentences = RegExp(r'[^.!?…]+[.!?…]*')
      .allMatches(normalized)
      .map((match) => match.group(0)!.trim())
      .where((sentence) => sentence.isNotEmpty)
      .toList();
  final chunks = <String>[];
  var current = '';
  for (final sentence in sentences) {
    if (current.isEmpty) {
      current = sentence;
    } else if (current.length + sentence.length + 1 <= maxChars &&
        chunks.isNotEmpty) {
      // The first chunk stays a single sentence so audio starts sooner.
      current = '$current $sentence';
    } else {
      chunks.add(current);
      current = sentence;
    }
  }
  if (current.isNotEmpty) {
    chunks.add(current);
  }
  return chunks;
}

/// How results of executions reach Bruno.
enum VoiceNoticeMode {
  /// The role tells it right away, whatever they were talking about.
  auto,

  /// The role asks «¿Querés que la veamos?»; «no» leaves it pending.
  semi,

  /// Only the pending list on screen.
  manual,
}

VoiceNoticeMode voiceNoticeModeFrom(String? value) {
  switch (value) {
    case 'auto':
      return VoiceNoticeMode.auto;
    case 'manual':
      return VoiceNoticeMode.manual;
    default:
      return VoiceNoticeMode.semi;
  }
}

/// A result about to be announced (one at a time, worded for the mode).
class VoiceNotice {
  const VoiceNotice({
    required this.id,
    required this.speech,
    required this.kind,
    this.projectName,
    this.sessionId,
    this.roleId,
    this.mode,
  });

  factory VoiceNotice.fromJson(Map<String, dynamic> json) {
    return VoiceNotice(
      id: json['id'] as String,
      speech: json['speech'] as String? ?? '',
      kind: json['kind'] as String? ?? 'finished',
      projectName: json['project_name'] as String?,
      sessionId: json['session_id'] as String?,
      roleId: json['role_id'] as String?,
      mode: json['mode'] == null ? null : voiceNoticeModeFrom(json['mode'] as String?),
    );
  }

  final String id;
  final String speech;
  final String kind;
  final String? projectName;
  final String? sessionId;

  /// Role that launched the execution; its voice says the notice.
  final String? roleId;

  /// Null on Bridges before executions (the speech is the whole news).
  final VoiceNoticeMode? mode;
}

/// The outcome of an execution a role launched, pending until it is opened.
class VoiceResult {
  const VoiceResult({
    required this.id,
    required this.kind,
    required this.done,
    required this.projectName,
    required this.roleId,
    this.summary = '',
    this.request = '',
    this.content = '',
    this.sessionId,
    this.createdAt,
    this.seen = false,
    this.originLabel,
    this.title = '',
    this.toldAt,
  });

  factory VoiceResult.fromJson(Map<String, dynamic> json) {
    return VoiceResult(
      id: json['id'] as String,
      kind: json['kind'] as String? ?? 'finished',
      done: json['done'] as bool? ?? false,
      projectName: json['project_name'] as String? ?? '',
      roleId: json['role_id'] as String? ?? 'encargado',
      summary: json['summary'] as String? ?? '',
      request: json['request'] as String? ?? '',
      content: json['content'] as String? ?? '',
      sessionId: json['session_id'] as String?,
      createdAt: DateTime.tryParse(json['created_at'] as String? ?? '')?.toLocal(),
      seen: json['seen_at'] != null,
      originLabel: json['origin_label'] as String?,
      title: json['title'] as String? ?? '',
      toldAt: DateTime.tryParse(json['told_at'] as String? ?? '')?.toLocal(),
    );
  }

  final String id;

  /// What it is about, in words (empty on older Bridges).
  final String title;

  /// When the summary of the whole team told it.
  final DateTime? toldAt;

  /// The topic; the folder alone says nothing to Bruno.
  String get heading => title.isEmpty ? projectName : title;

  /// Machine it runs on when it is not the one of Equipo («Lenovo»).
  final String? originLabel;

  /// finished | stopped | decision | failed | question (a role asked it in its
  /// chat on another machine and nobody answered) | novedad (something that
  /// happened outside, told by the Bridge)
  final String kind;

  /// The execution chat flagged the whole job as finished.
  final bool done;
  final String projectName;
  final String roleId;
  final String summary;
  final String request;
  final String content;
  final String? sessionId;
  final DateTime? createdAt;
  final bool seen;

  String get statusLabel {
    switch (kind) {
      case 'decision':
        return 'Pide una decisión';
      case 'question':
        return 'Te preguntó';
      case 'stopped':
        return 'Se detuvo sin terminar';
      case 'failed':
        return 'Falló';
      case 'novedad':
        return 'Novedad';
      default:
        return done ? 'Terminado' : 'Respondió';
    }
  }
}

/// One line of the chat with a role, kept by the Bridge.
class VoiceHistoryItem {
  const VoiceHistoryItem({
    required this.fromBruno,
    required this.text,
    this.status = 'completed',
    this.jobId,
    this.messageId,
    this.noticeId,
    this.options = const <String>[],
    this.at,
    this.sessionId,
    this.steered = false,
    this.attachments = const <ChatMessageAttachment>[],
    this.bubble,
  });

  factory VoiceHistoryItem.fromJson(Map<String, dynamic> json) {
    return VoiceHistoryItem(
      fromBruno: json['from_bruno'] as bool? ?? false,
      text: json['text'] as String? ?? '',
      status: json['status'] as String? ?? 'completed',
      jobId: json['job_id'] as String?,
      messageId: json['message_id'] as String?,
      noticeId: json['notice_id'] as String?,
      options: ((json['options'] as List<dynamic>?) ?? const <dynamic>[])
          .map((item) => item.toString())
          .toList(),
      at: DateTime.tryParse(json['at'] as String? ?? '')?.toLocal(),
      sessionId: json['session_id'] as String?,
      steered: json['steered'] as bool? ?? false,
      attachments: voiceAttachmentsFrom(json['attachments']),
      bubble: VoiceBubble.fromJson(json),
    );
  }

  final bool fromBruno;
  final String text;

  /// completed | pending (the role is still answering) | failed | cancelled
  final String status;
  final String? jobId;
  final String? messageId;

  /// «¿Querés que la veamos?» about this result, still unanswered.
  final String? noticeId;

  /// Quick answers, only on the last line of the chat.
  final List<String> options;

  /// When it was said (null on Bridges that do not tell).
  final DateTime? at;

  /// Chat session it belongs to: its files open from there.
  final String? sessionId;

  /// Bruno said it while the role was working on that task.
  final bool steered;
  final List<ChatMessageAttachment> attachments;
  final VoiceBubble? bubble;

  bool get pending => status == 'pending';

  /// The same line whether it came live or from the Bridge.
  String? get key => jobId != null
      ? voiceTurnKey(jobId!, fromBruno: fromBruno)
      : noticeId != null
          ? voiceNoticeKey(noticeId!)
          : messageId == null
              ? null
              : 'm:$messageId';
}

String voiceTurnKey(String jobId, {required bool fromBruno}) =>
    '${fromBruno ? 'b' : 'r'}:$jobId';
String voiceNoticeKey(String noticeId) => 'n:$noticeId';
