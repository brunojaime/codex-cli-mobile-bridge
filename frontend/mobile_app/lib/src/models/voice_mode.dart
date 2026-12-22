import 'package:flutter/painting.dart';

class VoiceRole {
  const VoiceRole({
    required this.id,
    required this.name,
    required this.voice,
    required this.colorHex,
    required this.summary,
    this.sessionId,
    this.isDefault = false,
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
    );
  }

  final String id;
  final String name;
  final String voice;
  final String colorHex;
  final String summary;
  final String? sessionId;
  final bool isDefault;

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

  Color get color => colorFromHex(colorHex);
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
    );
  }

  final String id;

  /// finished | stopped | decision | failed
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
      case 'stopped':
        return 'Se detuvo sin terminar';
      case 'failed':
        return 'Falló';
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
