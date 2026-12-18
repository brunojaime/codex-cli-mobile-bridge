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

/// News the Encargado tells when a delegated project chat finishes or asks.
class VoiceNotice {
  const VoiceNotice({
    required this.id,
    required this.speech,
    required this.kind,
    this.projectName,
    this.sessionId,
    this.roleId,
  });

  factory VoiceNotice.fromJson(Map<String, dynamic> json) {
    return VoiceNotice(
      id: json['id'] as String,
      speech: json['speech'] as String? ?? '',
      kind: json['kind'] as String? ?? 'finished',
      projectName: json['project_name'] as String?,
      sessionId: json['session_id'] as String?,
      roleId: json['role_id'] as String?,
    );
  }

  final String id;
  final String speech;
  final String kind;
  final String? projectName;
  final String? sessionId;

  /// Role that owns the delegated job; its voice says the notice.
  final String? roleId;
}
