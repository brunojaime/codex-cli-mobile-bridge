import 'dart:async';
import 'dart:io';

import 'package:codex_mobile_frontend/src/models/pending_permission.dart';
import 'package:codex_mobile_frontend/src/models/run_overview.dart';
import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_adapters.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'voice_mode_controller_test.dart' show FakeBackend, FakeMic, FakeSpeaker;

class _Backend extends FakeBackend {
  PermissionBoard board = const PermissionBoard();
  final List<String> answers = <String>[];
  Completer<void>? holdResults;
  Completer<void>? holdSeen;

  @override
  Future<void> markResultSeen(String resultId) async {
    await holdSeen?.future;
    await super.markResultSeen(resultId);
  }

  @override
  Future<List<VoiceResult>> results() async {
    final now = pendingResults;
    await holdResults?.future;
    return now;
  }

  @override
  Future<PermissionBoard> permissions() async => board;

  @override
  Future<bool> answerPermission(String id, InteractionDecision decision) async {
    answers.add(id);
    return true;
  }
}

const _table = '''Ya están los **verificadores**.

| App | Estado | Aceptaron | Faltan | Enlace |
|---|---|---|---|---|
| Polo Barber | ya estaba | 10 | **2** | [Unirse](https://play.google.com/apps/testing/com.nienfos.polobarber) |
| RD Gestión | publicada | 11 | **1** | [Unirse](https://play.google.com/apps/testing/com.rd) |''';

VoiceResult _result(String id,
        {String content = 'Listo.', String? origin, String role = 'tesorero'}) =>
    VoiceResult(
        id: id,
        kind: 'finished',
        done: true,
        projectName: 'Tema $id',
        roleId: role,
        summary: 'Quedó **listo** $id',
        content: content,
        sessionId: 's-$id',
        originLabel: origin);

PendingPermission _ask(String id) =>
    PendingPermission.fromJson(<String, dynamic>{
      'id': id,
      'project': 'Polo',
      'role': 'ingeniera',
      'description': 'Pide permiso $id',
      'interaction': <String, dynamic>{
        'request_id': 'r$id',
        'kind': 'permission',
        'title': 'Bash',
        'tool_name': 'Bash',
        'input': <String, dynamic>{'command': 'ls'},
      },
    });

const _undoFor = Duration(seconds: 7);
Finder _key(String key) => find.byKey(ValueKey<String>(key));
Finder _cross(String id) => _key('voice-result-close-$id');

VoiceModeController _make(_Backend backend, VoiceClosedStore? store) =>
    VoiceModeController(
        backend: backend,
        microphone: FakeMic(),
        speaker: FakeSpeaker(),
        closedStore: store,
        undoFor: _undoFor);

Future<VoiceModeController> _open(WidgetTester tester, _Backend backend,
    {VoiceClosedStore? store,
    void Function(String, String?)? onLink,
    double textScale = 1}) async {
  tester.view.physicalSize = const Size(390 * 2, 800 * 2);
  tester.view.devicePixelRatio = 2;
  addTearDown(tester.view.reset);
  final controller = _make(backend, store);
  var alive = true;
  addTearDown(() {
    if (alive) controller.dispose();
    alive = false;
  });
  controller.roles = await backend.roles();
  controller.selectedRoleId = 'tesorero';
  await controller.refreshPermissions();
  await controller.refreshResults();
  await tester.pumpWidget(MaterialApp(
    theme: ThemeData.dark(),
    home: Scaffold(
      body: MediaQuery.withClampedTextScaling(
        minScaleFactor: textScale,
        maxScaleFactor: textScale,
        child: PendingResultsSheet(
            controller: controller,
            onLinkTap: onLink == null
                ? null
                : (target, session) async => onLink(target, session)),
      ),
    ),
  ));
  await tester.pump();
  return controller;
}

Future<void> _tapCross(WidgetTester tester, String id) async {
  await tester.tap(_cross(id));
  await tester.pump(const Duration(milliseconds: 350));
}

double _top(WidgetTester tester, Finder f) => tester.getTopLeft(f).dy;

void main() {
  testWidgets('cruz con la tarjeta cerrada: archiva sin abrirla', (tester) async {
    final semantics = tester.ensureSemantics();
    final backend = _Backend()
      ..pendingResults = <VoiceResult>[_result('a'), _result('b')];
    final controller = await _open(tester, backend);
    expect(tester.getSize(_cross('a')).shortestSide, greaterThanOrEqualTo(48));
    expect(find.byTooltip('Archivar Tema a'), findsOneWidget);
    expect(find.text('Quedó listo a'), findsOneWidget, reason: 'sin asteriscos');
    await _tapCross(tester, 'a');
    expect(_key('voice-result-a'), findsNothing);
    expect(_key('voice-result-text'), findsNothing, reason: 'no abrió ninguna');
    expect(controller.pendingByRole['tesorero'], 1);
    expect(find.text('Cerraste «Tema a»'), findsOneWidget);
    expect(backend.seenResults, isEmpty);
    await tester.pump(_undoFor);
    expect(backend.seenResults, <String>['a']);
    expect(_key('voice-closed-bar'), findsNothing);
    semantics.dispose();
  });

  testWidgets('cruz con la tarjeta abierta; abajo queda sólo «Verlo con»',
      (tester) async {
    final backend = _Backend()..pendingResults = <VoiceResult>[_result('a')];
    await _open(tester, backend);
    await tester.tap(find.text('Tema a'));
    await tester.pump();
    expect(find.text('Archivar'), findsNothing);
    expect(find.text('Verlo con Tesorero'), findsOneWidget);
    await _tapCross(tester, 'a');
    expect(_key('voice-pending-empty'), findsOneWidget);
    await tester.pump(_undoFor);
    expect(backend.seenResults, <String>['a']);
  });

  testWidgets('encabezado fijo al bajar; al cerrar sigue la próxima desde arriba',
      (tester) async {
    final long = List<String>.generate(80, (i) => 'Renglón $i del informe.')
        .join('\n\n');
    final backend = _Backend()
      ..pendingResults = <VoiceResult>[
        _result('x'),
        _result('a', content: long),
        for (var i = 0; i < 9; i++) _result('n$i', content: long),
      ];
    await _open(tester, backend);
    await tester.tap(find.text('Tema a'));
    await tester.pump();
    final list = _key('voice-pending-list');
    final top = _top(tester, list);
    await tester.drag(list, const Offset(0, -1500));
    await tester.pumpAndSettle();
    expect(_top(tester, _key('voice-result-a')), top);
    expect(_cross('a').hitTestable(), findsOneWidget);
    expect(find.text('Tema a').hitTestable(), findsOneWidget);
    await _tapCross(tester, 'a');
    expect(_key('voice-result-a'), findsNothing);
    expect(_top(tester, _key('voice-result-n0')), top,
        reason: 'la siguiente arranca donde estaba la cerrada');

    // Pasar a la siguiente cambia el encabezado que queda arriba.
    await tester.tap(find.text('Tema n0'));
    await tester.pump();
    await tester.drag(list, const Offset(0, -900));
    await tester.pumpAndSettle();
    expect(_top(tester, _key('voice-result-n0')), top);
    // Plegarla desde ahí también vuelve a su comienzo.
    await tester.tap(find.text('Tema n0'));
    await tester.pump();
    expect(_top(tester, _key('voice-result-n0')), top);
    expect(_key('voice-result-text'), findsNothing);
    await tester.pump(_undoFor);
  });

  testWidgets('varias seguidas y «Deshacer» de a una, en su lugar',
      (tester) async {
    final backend = _Backend()
      ..pendingResults = <VoiceResult>[
        for (final id in <String>['a', 'b', 'c', 'd']) _result(id)
      ];
    final controller = await _open(tester, backend);
    await _tapCross(tester, 'b');
    await _tapCross(tester, 'c');
    await _tapCross(tester, 'd');
    expect(find.text('Cerraste «Tema d» y 2 más'), findsOneWidget);
    // La lista del Bridge todavía las trae: no reaparecen.
    await controller.refreshResults();
    expect(controller.results.map((r) => r.id), <String>['a']);
    await tester.tap(_key('voice-closed-undo'));
    await tester.pump();
    expect(controller.results.map((r) => r.id), <String>['a', 'd']);
    expect(find.text('Cerraste «Tema c» y 1 más'), findsOneWidget);
    await tester.tap(_key('voice-closed-undo'));
    await tester.pump();
    expect(controller.results.map((r) => r.id), <String>['a', 'c', 'd']);
    await tester.pump(_undoFor);
    await tester.pump();
    expect(backend.seenResults, <String>['b']);
  });

  testWidgets('un doble toque no cierra también la que sube', (tester) async {
    final backend = _Backend()
      ..pendingResults = <VoiceResult>[_result('a'), _result('b')];
    final controller = await _open(tester, backend);
    final at = tester.getCenter(_cross('a'));
    await tester.tapAt(at);
    await tester.pump(const Duration(milliseconds: 80));
    await tester.tapAt(at);
    await tester.pump(const Duration(milliseconds: 350));
    expect(controller.results.map((r) => r.id), <String>['b']);
    await tester.pump(_undoFor);
  });

  testWidgets('sin red: queda cerrada, lo dice y lo manda al volver',
      (tester) async {
    final store = MemoryVoiceClosedStore();
    final backend = _Backend()
      ..archiveError = const SocketException('sin red')
      ..pendingResults = <VoiceResult>[_result('a'), _result('b')];
    final controller = await _open(tester, backend, store: store);
    await _tapCross(tester, 'a');
    await tester.pump(_undoFor);
    await tester.pump();
    expect(find.text('Todavía no pude archivar 1. Sigo probando.'),
        findsOneWidget);
    await controller.refreshResults();
    expect(controller.results.map((r) => r.id), <String>['b']);
    expect(store.ids[VoiceClosedList.archiving], <String>{'a'});
    backend.archiveError = null;
    await controller.refreshResults();
    await tester.pump();
    expect(backend.seenResults, <String>['a']);
    expect(_key('voice-closed-bar'), findsNothing);
    expect(store.ids[VoiceClosedList.archiving], isEmpty);
  });

  testWidgets('un Bridge colgado no la da por archivada y se reintenta',
      (tester) async {
    final hang = Completer<void>();
    final backend = _Backend()
      ..holdSeen = hang
      ..pendingResults = <VoiceResult>[_result('a')];
    final controller = await _open(tester, backend);
    await _tapCross(tester, 'a');
    await tester.pump(_undoFor);
    await tester.pump(const Duration(seconds: 21));
    expect(controller.unsentArchives, 1);
    backend.holdSeen = null;
    await controller.refreshResults();
    await tester.pump();
    expect(controller.unsentArchives, 0);
    expect(backend.seenResults, <String>['a']);
  });

  testWidgets('si el Bridge no lo acepta, vuelve a la lista y lo dice',
      (tester) async {
    final backend = _Backend()
      ..archiveError = VoiceArchiveRejected()
      ..pendingResults = <VoiceResult>[_result('a')];
    final controller = await _open(tester, backend);
    await _tapCross(tester, 'a');
    await tester.pump(_undoFor);
    await tester.pump();
    expect(controller.results.map((r) => r.id), <String>['a']);
    expect(_key('voice-archive-note'), findsOneWidget);
  });

  test('la app se cierra antes de mandarlo: sale al volver a abrir', () async {
    final store = MemoryVoiceClosedStore();
    // Quedó guardado y nadie llegó a avisarle al Bridge.
    await store.add(VoiceClosedList.archiving, <String>['a']);
    final backend = _Backend()
      ..mode = VoiceNoticeMode.manual
      ..pendingResults = <VoiceResult>[_result('a'), _result('b')];
    final controller = _make(backend, store);
    await controller.start();
    expect(backend.seenResults, <String>['a']);
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(controller.results.map((r) => r.id), <String>['b']);
    controller.dispose();
  });

  test('salir de Equipo lo manda enseguida, y deshecho no se manda', () async {
    final backend = _Backend()
      ..pendingResults = <VoiceResult>[_result('a'), _result('b')];
    final controller = _make(backend, null);
    await controller.refreshResults();
    controller.archiveResult(controller.results.first);
    controller.archiveResult(controller.results.first);
    controller.undoClose();
    controller.dispose();
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(backend.seenResults, <String>['a']);
  });

  test('una lista pedida antes de archivar no la hace reaparecer', () async {
    final backend = _Backend()..pendingResults = <VoiceResult>[_result('a')];
    final controller = VoiceModeController(
        backend: backend,
        microphone: FakeMic(),
        speaker: FakeSpeaker(),
        undoFor: Duration.zero);
    await controller.refreshResults();
    backend.holdResults = Completer<void>();
    final old = controller.refreshResults();
    await Future<void>.delayed(Duration.zero);
    controller.archiveResult(controller.results.single);
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(backend.seenResults, <String>['a']);
    backend.holdResults!.complete();
    await old;
    expect(controller.results, isEmpty);
    controller.dispose();
  });

  testWidgets('lo de otra máquina también se cierra', (tester) async {
    final backend = _Backend()
      ..pendingResults = <VoiceResult>[_result('l', origin: 'Lenovo')];
    await _open(tester, backend);
    expect(find.text('Tema l · Lenovo'), findsOneWidget);
    await _tapCross(tester, 'l');
    await tester.pump(_undoFor);
    expect(backend.seenResults, <String>['l']);
  });

  testWidgets('«Ya te lo conté» no ofrece cruz, y lo cerrado no reaparece ahí',
      (tester) async {
    VoiceResult told(String id, {required bool seen}) =>
        VoiceResult.fromJson(<String, dynamic>{
          'id': id,
          'project_name': 'Tema $id',
          'role_id': 'tesorero',
          if (seen) 'seen_at': 'x',
          'told_at': '2026-12-25T10:00:00+00:00',
        });
    final backend = _Backend()
      ..pendingResults = <VoiceResult>[
        told('a', seen: false),
        told('b', seen: true),
      ];
    final controller = await _open(tester, backend);
    expect(_cross('b'), findsNothing);
    await _tapCross(tester, 'a');
    await tester.pump(_undoFor);
    backend.pendingResults = <VoiceResult>[
      told('a', seen: true),
      told('b', seen: true),
    ];
    await controller.refreshResults();
    await tester.pump();
    expect(controller.toldResults.map((r) => r.id), <String>['b']);
  });

  testWidgets('avisos informados: plegados, se abren, se descartan y no vuelven',
      (tester) async {
    final store = MemoryVoiceClosedStore();
    final backend = _Backend()
      ..board = PermissionBoard(
          waiting: <PendingPermission>[_ask('w')],
          informed: <PendingPermission>[_ask('i1'), _ask('i2')]);
    final controller = await _open(tester, backend, store: store);
    expect(find.text('Siguió sin tu respuesta · 2'), findsOneWidget);
    expect(find.textContaining('Pide permiso i1'), findsNothing);
    await tester.tap(_key('informed-toggle'));
    await tester.pump();
    expect(find.textContaining('Pide permiso i1'), findsOneWidget);
    // El permiso que espera no tiene cruz.
    expect(
        find.descendant(
            of: _key('permission-w'), matching: find.byIcon(Icons.close)),
        findsNothing);
    await tester.tap(_key('informed-close'));
    await tester.pump();
    expect(find.textContaining('Siguió sin tu respuesta ·'), findsNothing);
    expect(_key('permission-w'), findsOneWidget);
    await tester.tap(_key('voice-closed-undo'));
    await tester.pump();
    expect(find.text('Siguió sin tu respuesta · 2'), findsOneWidget);
    await tester.tap(_key('informed-close'));
    await tester.pump(_undoFor);
    await controller.refreshPermissions();
    expect(controller.informed, isEmpty);
    // Abrir la app de nuevo tampoco los trae; uno nuevo sí.
    final again = _make(
        backend
          ..board = PermissionBoard(
              waiting: <PendingPermission>[_ask('w')],
              informed: <PendingPermission>[_ask('i1'), _ask('i2'), _ask('i3')]),
        store);
    await again.refreshPermissions();
    expect(again.informed.map((p) => p.id), <String>['i3']);
    again.dispose();
    expect(controller.permissions.waiting.map((p) => p.id), <String>['w']);
    expect(backend.answers, isEmpty, reason: 'nunca se contesta solo');
    expect(backend.seenResults, isEmpty);
  });

  for (final scale in <double>[1, 2]) {
    testWidgets('tabla con enlaces, sin cortar la pantalla (letra x$scale)',
        (tester) async {
      final opened = <(String, String?)>[];
      final backend = _Backend()
        ..pendingResults = <VoiceResult>[_result('a', content: _table)];
      await _open(tester, backend,
          textScale: scale, onLink: (t, s) => opened.add((t, s)));
      await tester.tap(_key('voice-result-toggle-a'));
      await tester.pumpAndSettle();
      expect(find.textContaining('|---|'), findsNothing);
      expect(find.textContaining('**'), findsNothing);
      expect(find.text('Ver tabla'), findsOneWidget);
      expect(tester.takeException(), isNull);
      TextSpan? link;
      for (final text
          in tester.widgetList<SelectableText>(find.byType(SelectableText))) {
        text.textSpan?.visitChildren((span) {
          if (span is TextSpan && span.recognizer is TapGestureRecognizer) {
            link ??= span;
          }
          return link == null;
        });
      }
      (link!.recognizer! as TapGestureRecognizer).onTap!();
      await tester.pump();
      expect(opened, <(String, String?)>[
        ('https://play.google.com/apps/testing/com.nienfos.polobarber', 's-a')
      ]);
      await tester.ensureVisible(find.text('Ver tabla'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Ver tabla'));
      await tester.pumpAndSettle();
      expect(find.byType(Table), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('lo escrito en una tarjeta no pasa a otra', (tester) async {
    final backend = _Backend()
      ..pendingResults = <VoiceResult>[_result('a'), _result('b')];
    await _open(tester, backend);
    await tester.tap(find.text('Tema a'));
    await tester.pump();
    await tester.enterText(_key('voice-result-text'), 'para la a');
    await tester.tap(find.text('Tema a'));
    await tester.pump();
    await tester.tap(find.text('Tema b'));
    await tester.pump();
    expect(find.text('para la a'), findsNothing);
  });

  test('en el teléfono: se guarda por Bridge y sobrevive al cierre', () async {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    const mac = SharedPrefsVoiceClosedStore('http://mac');
    await Future.wait(<Future<void>>[
      mac.add(VoiceClosedList.archiving, <String>['a']),
      mac.add(VoiceClosedList.archiving, <String>['b']),
      mac.remove(VoiceClosedList.archiving, <String>['a']),
      mac.add(VoiceClosedList.hidden, <String>['h']),
    ]);
    expect(await mac.read(VoiceClosedList.archiving), <String>{'b'});
    expect(await mac.read(VoiceClosedList.hidden), <String>{'h'});
    expect(
        await const SharedPrefsVoiceClosedStore('http://lenovo')
            .read(VoiceClosedList.archiving),
        isEmpty);
  });

  test('un error del Bridge no cuenta como archivado', () async {
    var status = 200;
    final backend = ApiVoiceBackend(ApiClient(
        baseUrl: 'http://mac',
        client: MockClient((_) async => http.Response('{}', status))));
    for (status in <int>[200, 404]) {
      await backend.markResultSeen('a');
    }
    for (status in <int>[500, 503, 429]) {
      await expectLater(
          backend.markResultSeen('a'), throwsA(isA<VoiceTurnException>()));
    }
    status = 403;
    await expectLater(
        backend.markResultSeen('a'), throwsA(isA<VoiceArchiveRejected>()));
  });
}
