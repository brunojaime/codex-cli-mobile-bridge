import 'dart:convert';

import 'chat_notification_service_stub.dart'
    if (dart.library.io) 'chat_notification_service_io.dart' as impl;
import 'delegated_notice_preference.dart';

enum ChatNotificationChannel { generic, generator, reviewer, summary }

abstract class ChatNotificationService {
  const ChatNotificationService();

  Future<void> initialize();

  Future<void> showChatCompleted(ChatCompletedNotification notification);
}

class ChatCompletedNotification {
  const ChatCompletedNotification({
    required this.id,
    required this.title,
    required this.body,
    required this.channel,
    this.summary,
    this.target,
    this.payload,
    this.car,
  });

  final int id;
  final String title;
  final String body;
  final ChatNotificationChannel channel;
  final String? summary;
  final ChatNotificationTarget? target;
  final String? payload;

  /// Set when the notice is a message from a role (execution result or a reply
  /// asked from the car): it is shown as a conversation Android Auto reads.
  final CarMessageInfo? car;
}

class CarMessageInfo {
  const CarMessageInfo({
    required this.roleId,
    required this.roleLabel,
    required this.text,
    this.resultId,
    this.listenRead = false,
  });

  final String roleId;
  final String roleLabel;
  final String text;
  final String? resultId;

  /// Execution results keep the phone's «Escuchar» / «Leer» buttons.
  final bool listenRead;
}

class NoopChatNotificationService implements ChatNotificationService {
  const NoopChatNotificationService();

  @override
  Future<void> initialize() async {}

  @override
  Future<void> showChatCompleted(ChatCompletedNotification notification) async {
    return;
  }
}

ChatNotificationService createChatNotificationService() {
  return impl.createChatNotificationService();
}

/// Optional platform navigation capabilities; test and web services stay simple.
abstract interface class ChatNotificationNavigation {
  Stream<ChatNotificationTarget> get chatTaps;
  ChatNotificationTarget? takePendingChat();
  Future<void> readChat(String server, String sessionId, String workspacePath,
      {bool wholeProject = false});
  void setVisibleChat(String? server, String? sessionId);
}

/// Opens the voice mode for a delegated-work notice («Escuchar»).
abstract interface class DelegatedNoticeNavigation {
  Stream<ChatNotificationTarget> get voiceTaps;
  ChatNotificationTarget? takePendingVoice();
  DelegatedNoticePreference get noticePreference;
}

class ChatNotificationTarget {
  const ChatNotificationTarget(
      {required this.server,
      required this.sessionId,
      required this.jobId,
      required this.workspacePath,
      this.messageId,
      this.delegated = false,
      this.roleId,
      this.permissionId,
      this.teamRole});
  final String server;
  final String sessionId;
  final String jobId;
  final String workspacePath;
  final String? messageId;

  /// A job a voice role delegated: the notice offers «Escuchar» and «Leer».
  final bool delegated;
  final String? roleId;

  /// An agent waits for Bruno: the tap opens that request in Pendientes.
  final String? permissionId;

  /// A role of Equipo wrote on her own: the tap opens her chat there.
  final String? teamRole;
  String get payload => jsonEncode({
        'type': 'chat_completion',
        'server': server,
        'session_id': sessionId,
        'job_id': jobId,
        'workspace_path': workspacePath,
        'message_id': messageId,
        if (delegated) 'delegated': true,
        if (delegated && roleId != null) 'role_id': roleId,
        if (permissionId != null) 'permission_id': permissionId,
        if (teamRole != null) 'team_role': teamRole,
      });
  int get notificationId => stableNotificationId(
      permissionId == null ? '$server:$sessionId' : '$server:p:$permissionId');
  static ChatNotificationTarget? parse(String? payload) {
    try {
      final value = jsonDecode(payload ?? '') as Map<String, dynamic>;
      if (value['type'] != 'chat_completion') return null;
      for (final key in ['server', 'session_id', 'job_id', 'workspace_path']) {
        if (value[key] is! String || (value[key] as String).isEmpty) {
          return null;
        }
      }
      final server = Uri.tryParse(value['server'] as String);
      if (server == null ||
          !['http', 'https'].contains(server.scheme) ||
          server.host.isEmpty) {
        return null;
      }
      return ChatNotificationTarget(
          server: value['server'] as String,
          sessionId: value['session_id'] as String,
          jobId: value['job_id'] as String,
          workspacePath: value['workspace_path'] as String,
          messageId: value['message_id'] as String?,
          delegated: value['delegated'] == true,
          roleId: value['role_id'] is String ? value['role_id'] as String : null,
          permissionId: value['permission_id'] is String
              ? value['permission_id'] as String
              : null,
          teamRole:
              value['team_role'] is String ? value['team_role'] as String : null);
    } catch (_) {
      return null;
    }
  }
}

// Stable across process restarts, unlike String.hashCode's contract.
int stableNotificationId(String value) {
  var id = 5381;
  for (final unit in value.codeUnits) {
    id = ((id * 33) ^ unit) & 0x7fffffff;
  }
  return id;
}

abstract interface class ChatPushNotificationSettings {
  Future<Map<String, dynamic>> pushStatus(String server);
  Future<void> enablePush(String server);
  Future<void> disablePush(String server);
  Future<void> testPush(String server);
}
