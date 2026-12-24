import 'dart:async';
import 'dart:convert';

import 'package:codex_mobile_frontend/src/screens/chat_screen.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/chat_notification_service.dart';
import 'package:codex_mobile_frontend/src/services/message_outbox.dart';
import 'package:codex_mobile_frontend/src/state/chat_controller.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'message_outbox_test.dart' show MemoryStore, QueueApi;

/// A Bridge with two chats; `running` puts an agent at work in chat a.
class _Bridge {
  bool running = false;
  Future<http.Response> Function(http.Request)? onSteer, onMessage;
  final steers = <Map<String, dynamic>>[];

  Map<String, dynamic> _session(String id) => {
        'id': id, 'title': 'Chat $id', 'workspace_path': '/p',
        'workspace_name': 'p', 'created_at': '2026-01-01T12:00:00Z',
        'updated_at': '2026-01-01T12:00:00Z',
        'messages': [
          if (running)
            {
              'id': 'm-$id', 'role': 'assistant', 'author_type': 'assistant',
              'content': '', 'status': 'pending', 'job_id': 'job-1',
              'job_status': 'running', 'created_at': '2026-01-01T12:00:00Z',
              'updated_at': '2026-01-01T12:00:00Z',
            }
        ],
      };

  Future<http.Response> answer(http.Request request) async {
    final path = request.url.path;
    if (path.endsWith('/steer')) {
      steers.add(jsonDecode(request.body) as Map<String, dynamic>);
      return onSteer!(request);
    }
    if (path == '/message') return onMessage!(request);
    if (path == '/sessions/a' || path == '/sessions/b') {
      return http.Response(jsonEncode(_session(path.split('/').last)), 200);
    }
    if (path == '/response/job-1') {
      return http.Response(
          jsonEncode({'job_id': 'job-1', 'session_id': 'a', 'status': 'running'}),
          200);
    }
    return http.Response('{}', 404);
  }
}

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 10; i++) {
    await tester.runAsync(() => Future<void>.delayed(Duration.zero));
    await tester.pump(const Duration(milliseconds: 20));
  }
}

Future<void> _open(WidgetTester tester, ChatController controller) async {
  SharedPreferences.setMockInitialValues({});
  for (final name in const [
    'com.llfbandit.record/messages',
    'codex_mobile_frontend/audio_focus',
  ]) {
    tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(MethodChannel(name), (_) async => null);
  }
  unawaited(controller.selectSession('a'));
  await _settle(tester);
  await tester.pumpWidget(MaterialApp(
      home: ChatScreen(
          initialApiBaseUrl: 'http://bridge.test',
          notificationService: const NoopChatNotificationService(),
          controllerOverride: controller,
          enableServerBootstrap: false)));
  await _settle(tester);
}

Future<void> _write(WidgetTester tester, String text) async {
  await tester.showKeyboard(find.byType(TextField).last);
  await tester.enterText(find.byType(TextField).last, text);
  await tester.pump();
  await tester.testTextInput.receiveAction(TextInputAction.send);
  await _settle(tester);
}

Future<void> _close(WidgetTester tester, ChatController controller) async {
  await tester.pumpWidget(const SizedBox());
  controller.dispose();
  await tester.pump(const Duration(minutes: 1));
}

void main() {
  testWidgets('la cola manda con el mismo identificador lo que quizás ya recibió el agente',
      (tester) async {
    final bridge = _Bridge()
      ..running = true
      ..onSteer = (_) async => throw http.ClientException('respuesta perdida');
    final queueApi = QueueApi();
    final queue = MessageOutbox(api: queueApi, store: MemoryStore());
    final controller = ChatController(
        apiClient: ApiClient(
            baseUrl: 'http://bridge.test', client: MockClient(bridge.answer)),
        outbox: queue);
    await _open(tester, controller);
    await _write(tester, 'usá SQLite');
    expect(bridge.steers, hasLength(1));
    expect(queueApi.submissions.single['message'], 'usá SQLite');
    expect(bridge.steers.single['client_submission_id'],
        queueApi.submissions.single['id']);
    queue.dispose();
    await _close(tester, controller);
  });

  testWidgets('si el envío falla con otro chat abierto, el texto espera en su chat',
      (tester) async {
    final gate = Completer<http.Response>();
    final bridge = _Bridge()..onMessage = (_) => gate.future;
    final controller = ChatController(
        apiClient: ApiClient(
            baseUrl: 'http://bridge.test', client: MockClient(bridge.answer)));
    await _open(tester, controller);
    await _write(tester, 'un mensaje largo');
    unawaited(controller.selectSession('b'));
    await _settle(tester);
    gate.complete(http.Response('caido', 502));
    await _settle(tester);
    String box() => tester
        .widget<TextField>(find.byType(TextField).last)
        .controller!
        .text;
    expect(box(), isEmpty);
    unawaited(controller.selectSession('a'));
    await _settle(tester);
    expect(box(), 'un mensaje largo');
    await _close(tester, controller);
  });
}
