import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:codex_mobile_frontend/src/models/pending_permission.dart';
import 'package:codex_mobile_frontend/src/models/run_overview.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/chat_notification_service.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';

import 'voice_mode_controller_test.dart' show FakeBackend, FakeMic, FakeSpeaker;

class _Backend extends FakeBackend {
  PermissionBoard board = const PermissionBoard();
  final List<(String, String)> answers = <(String, String)>[];
  bool waiting = true;

  @override
  Future<PermissionBoard> permissions() async {
    if (down) throw const SocketException('sin red');
    final answer = board;
    await hold?.future;
    return answer;
  }

  bool down = false;
  Completer<void>? hold;

  @override
  Future<bool> answerPermission(String id, InteractionDecision decision) async {
    answers.add((id, decision.action));
    return waiting;
  }
}

PendingPermission _ask(String id,
        {String? origin, List<String> marks = const <String>[], int seconds = 240}) =>
    PendingPermission.fromJson(<String, dynamic>{
      'id': id,
      'project': 'Polo',
      'role': 'ingeniera',
      'origin_label': origin,
      'description': 'Borrar temporales de la compilación',
      'marks': marks,
      'waiting_seconds': seconds,
      'interaction': <String, dynamic>{
        'request_id': 'r$id',
        'kind': 'permission',
        'title': 'Bash',
        'detail': r'$ D=viejos; rm -f $D/*.tmp',
        'tool_name': 'Bash',
        'input': <String, dynamic>{'command': 'rm', 'description': 'Borrar'},
      },
    });

Future<VoiceModeController> _open(WidgetTester tester, _Backend backend,
    {String? permissionId}) async {
  final controller = VoiceModeController(
      backend: backend, microphone: FakeMic(), speaker: FakeSpeaker());
  addTearDown(controller.dispose);
  await controller.refreshPermissions();
  tester.view.physicalSize = const Size(390 * 2, 800 * 2);
  tester.view.devicePixelRatio = 2;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    theme: ThemeData.dark(),
    debugShowCheckedModeBanner: false,
    home: RepaintBoundary(
      key: const ValueKey('shot'),
      child: Scaffold(
        backgroundColor: const Color(0xFF141A2A),
        body: PendingResultsSheet(
            controller: controller, permissionId: permissionId),
      ),
    ),
  ));
  await tester.pump();
  return controller;
}

void main() {
  testWidgets('se contesta ahí mismo, sin entrar al chat', (tester) async {
    final backend = _Backend()
      ..board = PermissionBoard(
          waiting: <PendingPermission>[
            _ask('a', marks: <String>['borra archivos']),
            _ask('b', origin: 'Lenovo', seconds: 20),
          ],
          informed: <PendingPermission>[_ask('c')]);
    await _open(tester, backend);
    expect(find.text('Necesita permiso'), findsOneWidget);
    expect(find.text('hace 4 min'), findsOneWidget);
    expect(find.text('Polo · Lenovo'), findsOneWidget);
    expect(find.textContaining('borra archivos'), findsOneWidget);
    expect(find.textContaining('rm -f'), findsNothing);
    final shot = Platform.environment['CAPTURA'];
    if (shot != null) {
      await tester.runAsync(() async {
        final image = await tester
            .renderObject<RenderRepaintBoundary>(find.byKey(const ValueKey('shot')))
            .toImage(pixelRatio: 2);
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        File(shot).writeAsBytesSync(bytes!.buffer.asUint8List());
      });
    }
    await tester.tap(find.byKey(const ValueKey('permission-allow-a')));
    await tester.pump();
    await tester.pump();
    expect(backend.answers, <(String, String)>[('a', 'allow')]);
    expect(find.byKey(const ValueKey('permission-a')), findsNothing);
    await tester.tap(find.byKey(const ValueKey('permission-deny-b')));
    await tester.pump();
    await tester.pump();
    expect(backend.answers.last, ('b', 'deny'));
    expect(find.text('Necesita permiso'), findsNothing);
    expect(find.text('Siguió sin tu respuesta · 1'), findsOneWidget);
  });

  testWidgets('«Ver todo» muestra el comando', (tester) async {
    await _open(tester,
        _Backend()..board = PermissionBoard(waiting: <PendingPermission>[_ask('a')]));
    await tester.tap(find.byKey(const ValueKey('permission-whole-a')));
    await tester.pump();
    expect(find.textContaining('rm -f'), findsOneWidget);
  });

  testWidgets('el aviso abre ese pedido entero, o dice que ya se resolvió',
      (tester) async {
    await _open(tester,
        _Backend()..board = PermissionBoard(waiting: <PendingPermission>[_ask('a')]),
        permissionId: 'a');
    expect(find.textContaining('rm -f'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await _open(tester, _Backend(), permissionId: 'a');
    expect(find.text('Ese pedido ya se resolvió.'), findsOneWidget);
  });

  testWidgets('sin conexión no dice que se resolvió, y al volver lo muestra',
      (tester) async {
    final backend = _Backend()
      ..down = true
      ..board = PermissionBoard(waiting: <PendingPermission>[_ask('a')]);
    final controller = await _open(tester, backend, permissionId: 'a');
    expect(find.text('Ese pedido ya se resolvió.'), findsNothing);
    expect(find.textContaining('No pude consultar'), findsOneWidget);
    backend.down = false;
    await controller.refreshPermissions();
    await tester.pump();
    expect(find.textContaining('No pude consultar'), findsNothing);
    expect(find.textContaining('rm -f'), findsOneWidget);
  });

  testWidgets('una consulta anterior al toque no lo hace reaparecer',
      (tester) async {
    final backend = _Backend()
      ..board = PermissionBoard(waiting: <PendingPermission>[_ask('a')]);
    final controller = await _open(tester, backend);
    backend.hold = Completer<void>();
    final old = controller.refreshPermissions();
    await controller.answerPermission(
        _ask('a'), const InteractionDecision.deny());
    backend.hold!.complete();
    await old;
    expect(controller.permissions.waiting, isEmpty);
  });

  testWidgets('si ya se contestó en otro lado, lo dice', (tester) async {
    await _open(
        tester,
        _Backend()
          ..waiting = false
          ..board = PermissionBoard(waiting: <PendingPermission>[_ask('a')]));
    await tester.tap(find.byKey(const ValueKey('permission-allow-a')));
    await tester.pump();
    await tester.pump();
    expect(find.text('Ese pedido ya no esperaba respuesta.'), findsOneWidget);
  });

  test('el aviso lleva el pedido y no tapa el del chat', () {
    const target = ChatNotificationTarget(
        server: 'http://mac:8000',
        sessionId: 's',
        jobId: 'k',
        workspacePath: 'Polo',
        permissionId: 'k');
    final parsed = ChatNotificationTarget.parse(target.payload)!;
    expect(parsed.permissionId, 'k');
    expect(
        parsed.notificationId,
        isNot(const ChatNotificationTarget(
                server: 'http://mac:8000',
                sessionId: 's',
                jobId: 'k',
                workspacePath: 'Polo')
            .notificationId));
  });
}
