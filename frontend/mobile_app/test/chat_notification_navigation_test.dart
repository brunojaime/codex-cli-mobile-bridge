import 'dart:async';
import 'package:codex_mobile_frontend/src/models/chat_message.dart';
import 'package:codex_mobile_frontend/src/models/session_detail.dart';
import 'package:codex_mobile_frontend/src/screens/chat_screen.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/chat_notification_service.dart';
import 'package:codex_mobile_frontend/src/services/delegated_notice_preference.dart';
import 'package:codex_mobile_frontend/src/state/chat_controller.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:codex_mobile_frontend/src/models/server_profile.dart';
import 'package:codex_mobile_frontend/src/services/team_bridges.dart';
import 'package:shared_preferences/shared_preferences.dart';

const target = ChatNotificationTarget(
    server: 'https://bridge.example.com',
    sessionId: 'session-a',
    jobId: 'job-notified',
    workspacePath: '/projects/a',
    messageId: 'notified');
void main() {
  test('payload round trips and id stays stable across replies', () {
    final parsed = ChatNotificationTarget.parse(target.payload)!;
    expect(parsed.server, target.server);
    expect(parsed.messageId, 'notified');
    expect(parsed.notificationId, target.notificationId);
    const next = ChatNotificationTarget(
        server: 'https://bridge.example.com',
        sessionId: 'session-a',
        jobId: 'new-job',
        workspacePath: '/projects/a');
    expect(next.notificationId, target.notificationId);
    expect(ChatNotificationTarget.parse('{"type":"proposal"}'), isNull);
    expect(ChatNotificationTarget.parse('{"type":"chat_completion"}'), isNull);
    expect(ChatNotificationTarget.parse('invalid'), isNull);
  });
  for (final coldStart in [true, false]) {
    testWidgets(
        '${coldStart ? 'cold launch' : 'live tap'} opens the notified reply and clears project notices',
        (tester) async {
      SharedPreferences.setMockInitialValues({});
      final service = _Notifications()..pending = coldStart ? target : null;
      final controller = ChatController(apiClient: _Api());
      await tester.pumpWidget(MaterialApp(
          home: ChatScreen(
              initialApiBaseUrl: target.server,
              notificationService: service,
              controllerOverride: controller,
              enableServerBootstrap: false)));
      await tester.pumpAndSettle();
      if (!coldStart) {
        service.pending = target;
        service.taps.add(target);
        await tester.pumpAndSettle();
      }
      expect(controller.selectedSessionId, 'session-a');
      expect(find.text('Mensaje de la notificación'), findsOneWidget);
      expect(find.text('Respuesta que originó el aviso'), findsOneWidget);
      expect(find.text('Mensaje anterior'), findsNothing);
      expect(service.projectReads, contains('/projects/a'));
      expect(service.visibleSession, 'session-a');
      await tester.tap(find.text('Ver todo el chat'));
      await tester.pumpAndSettle();
      expect(find.text('Mensaje de la notificación'), findsNothing);
      expect(find.text('Mensaje anterior'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      controller.dispose();
      await service.taps.close();
    });
  }
  testWidgets('tocar un aviso con el Panel abierto muestra ese chat', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final service = _Notifications()..pending = target;
    final controller = ChatController(apiClient: _Api());
    await tester.pumpWidget(MaterialApp(
        home: ChatScreen(
            initialApiBaseUrl: target.server,
            notificationService: service,
            controllerOverride: controller,
            enableRunsDashboard: true,
            enableServerBootstrap: false)));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(controller.selectedSessionId, 'session-a');
    expect(find.text('Respuesta que originó el aviso'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 30));
    controller.dispose();
    await service.taps.close();
  });
  testWidgets('«Escuchar» on a delegated notice opens the voice mode', (tester) async {
    SharedPreferences.setMockInitialValues({});
    const delegated = ChatNotificationTarget(
        server: 'https://bridge.example.com',
        sessionId: 'session-a',
        jobId: 'job-notified',
        workspacePath: '/projects/a',
        delegated: true,
        roleId: 'vendedora');
    final service = _DelegatedNotifications();
    final controller = ChatController(apiClient: _Api());
    await tester.pumpWidget(MaterialApp(
        home: ChatScreen(
            initialApiBaseUrl: target.server,
            notificationService: service,
            controllerOverride: controller,
            teamBridgesOverride: TeamBridges(
                servers: () => [
                      ServerProfile(id: 'b', name: 'Bridge', baseUrl: target.server)
                    ],
                client: () =>
                    MockClient((_) async => http.Response('{"home": true}', 200))),
            enableServerBootstrap: false)));
    await tester.pumpAndSettle();
    expect(find.byType(VoiceModeScreen), findsNothing);
    service.pendingVoice = delegated;
    service.voice.add(delegated);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byType(VoiceModeScreen), findsOneWidget);
    // A second tap while it is open does not stack another voice screen.
    service.pendingVoice = delegated;
    service.voice.add(delegated);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byType(VoiceModeScreen, skipOffstage: false), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 100));
    controller.dispose();
    await service.taps.close();
    await service.voice.close();
  });
  testWidgets('any server active, any origin of the notice: Equipo opens at home',
      (tester) async {
    const mac = 'https://mac.example.com', lenovo = 'https://lenovo.example.com';
    const batata = 'https://batata.example.com';
    for (final active in [lenovo, batata, mac]) {
      SharedPreferences.setMockInitialValues({});
      final service = _DelegatedNotifications();
      final controller = ChatController(apiClient: _Api());
      await tester.pumpWidget(MaterialApp(
          home: ChatScreen(
              key: ValueKey(active),
              initialApiBaseUrl: active,
              notificationService: service,
              controllerOverride: controller,
              teamBridgesOverride: TeamBridges(
                  servers: () => const [
                        ServerProfile(id: 'l', name: 'Lenovo', baseUrl: lenovo),
                        ServerProfile(id: 'b', name: 'Batata', baseUrl: batata),
                        ServerProfile(id: 'm', name: 'Local', baseUrl: mac),
                      ],
                  client: () => MockClient((r) async => r.url.origin == mac
                      ? http.Response('{"home": true, "label": "Mac"}', 200)
                      : http.Response('{}', 404))),
              enableServerBootstrap: false)));
      await tester.pumpAndSettle();
      service.pendingVoice = const ChatNotificationTarget(
          server: lenovo,
          sessionId: 'session-a',
          jobId: 'job-notified',
          workspacePath: '/projects/a',
          delegated: true,
          roleId: 'ingeniera');
      service.voice.add(service.pendingVoice!);
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 200));
      }
      final screen = tester.widget<VoiceModeScreen>(find.byType(VoiceModeScreen));
      expect(screen.attachmentBaseUrl, mac, reason: active);
      expect(screen.forceListen, isTrue);
      expect(find.byKey(const ValueKey('team-place')), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(milliseconds: 100));
      controller.dispose();
      await service.taps.close();
      await service.voice.close();
    }
  });
}

class _DelegatedNotifications extends _Notifications
    implements DelegatedNoticeNavigation {
  final voice = StreamController<ChatNotificationTarget>.broadcast();
  ChatNotificationTarget? pendingVoice;
  @override
  Stream<ChatNotificationTarget> get voiceTaps => voice.stream;
  @override
  ChatNotificationTarget? takePendingVoice() {
    final value = pendingVoice;
    pendingVoice = null;
    return value;
  }

  @override
  final DelegatedNoticePreference noticePreference =
      MemoryDelegatedNoticePreference();
}

class _Notifications
    implements ChatNotificationService, ChatNotificationNavigation {
  final taps = StreamController<ChatNotificationTarget>.broadcast();
  ChatNotificationTarget? pending;
  final projectReads = <String>[];
  String? visibleSession;
  @override
  Stream<ChatNotificationTarget> get chatTaps => taps.stream;
  @override
  ChatNotificationTarget? takePendingChat() {
    final value = pending;
    pending = null;
    return value;
  }

  @override
  Future<void> initialize() async {}
  @override
  Future<void> showChatCompleted(
      ChatCompletedNotification notification) async {}
  @override
  void setVisibleChat(String? server, String? sessionId) {
    visibleSession = sessionId;
  }

  @override
  Future<void> readChat(String server, String sessionId, String workspacePath,
      {bool wholeProject = false}) async {
    if (wholeProject) projectReads.add(workspacePath);
  }
}

class _Api extends ApiClient {
  _Api() : super(baseUrl: target.server);
  @override
  Future<SessionDetail> getSession(String sessionId,
      {String? before, int? limit, bool fullTranscript = false}) async {
    final timestamp = DateTime.utc(2026, 11, 5);
    return SessionDetail(
        id: sessionId,
        title: 'Chat A',
        workspacePath: '/projects/a',
        workspaceName: 'Proyecto A',
        createdAt: timestamp,
        updatedAt: timestamp,
        messages: [
          ChatMessage(
              id: 'previous',
              text: 'Mensaje anterior',
              isUser: true,
              authorType: ChatMessageAuthorType.human,
              status: ChatMessageStatus.completed,
              createdAt: timestamp,
              updatedAt: timestamp),
          ChatMessage(
              id: 'notified',
              text: 'Respuesta que originó el aviso',
              isUser: false,
              authorType: ChatMessageAuthorType.assistant,
              jobId: 'job-notified',
              status: ChatMessageStatus.completed,
              createdAt: timestamp,
              updatedAt: timestamp),
        ]);
  }
}
