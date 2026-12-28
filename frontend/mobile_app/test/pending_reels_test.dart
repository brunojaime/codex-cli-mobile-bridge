import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:codex_mobile_frontend/src/models/saved_reel.dart';
import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/bridge_push_client.dart';
import 'package:codex_mobile_frontend/src/services/chat_notification_service.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:codex_mobile_frontend/src/widgets/pending_results_sheet.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'voice_mode_controller_test.dart' show FakeBackend, FakeMic, FakeSpeaker;

class _Backend extends FakeBackend {
  ReelBoard board = const ReelBoard();
  final List<String> asked = <String>[];
  final List<String> retried = <String>[];
  bool fails = false;

  @override
  Future<List<VoiceRole>> roles() async => const <VoiceRole>[
        VoiceRole(id: 'encargado', name: 'Encargado', voice: 'v', colorHex: '#4F8DFD', summary: ''),
        VoiceRole(id: 'ingeniera', name: 'Ingeniera', voice: 'v', colorHex: '#B07CFF', summary: ''),
      ];

  @override
  Future<ReelBoard> reels() async => board;

  @override
  Future<VoiceTurn> openReel(String code, {String? output}) async {
    if (fails) throw Exception('sin red');
    asked.add(code);
    return VoiceTurn(
        roleId: 'ingeniera',
        roleName: 'Ingeniera',
        roleSource: 'result',
        voice: 'v',
        colorHex: '#B07CFF',
        transcript: 'Veamos',
        message: 'Veamos',
        sessionId: 's',
        jobId: 'j-$code');
  }

  @override
  Future<void> retryReel(String code) async {
    if (fails) throw Exception('sin red');
    retried.add(code);
  }
}

class _SlowMic extends FakeMic {
  final Completer<void> opening = Completer<void>();
  final Completer<void> open = Completer<void>();

  @override
  Future<void> start({bool overPlayback = false}) {
    opening.complete();
    return open.future;
  }
}

SavedReel _reel(String code, String author,
        {String state = SavedReel.waiting,
        String note = '',
        String idea = '',
        bool busy = false,
        int hours = 2}) =>
    SavedReel(
        code: code,
        url: 'https://www.instagram.com/reel/$code/',
        author: author,
        since: DateTime.now().subtract(Duration(hours: hours, minutes: 1)),
        state: state,
        note: note,
        idea: idea,
        busy: busy);

Finder _key(String key) => find.byKey(ValueKey<String>(key));

final GlobalKey _shot = GlobalKey();

Future<VoiceModeController> _open(WidgetTester tester, _Backend backend,
    {String role = 'ingeniera', List<String>? links, double textScale = 1}) async {
  tester.view.physicalSize = const Size(390 * 2, 800 * 2);
  tester.view.devicePixelRatio = 2;
  addTearDown(tester.view.reset);
  final controller = VoiceModeController(
      backend: backend, microphone: FakeMic(), speaker: FakeSpeaker());
  addTearDown(controller.dispose);
  controller.roles = await backend.roles();
  controller.selectedRoleId = role;
  await controller.refreshReels();
  await controller.refreshResults();
  await tester.pumpWidget(RepaintBoundary(
    key: _shot,
    child: MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark().copyWith(
          textTheme: ThemeData.dark().textTheme.apply(fontFamily: 'Roboto')),
      home: Scaffold(
        backgroundColor: const Color(0xFF141A2A),
        body: MediaQuery.withClampedTextScaling(
          minScaleFactor: textScale,
          maxScaleFactor: textScale,
          child: PendingResultsSheet(
              controller: controller,
              onLinkTap: (target, _) async => links?.add(target)),
        ),
      ),
    ),
  ));
  await tester.pump();
  return controller;
}

void main() {
  testWidgets('cantidad, autor, cuándo entró y enlace', (tester) async {
    final links = <String>[];
    final backend = _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[
        _reel('A', 'midu.dev'),
        _reel('B', 'castt.ai', state: SavedReel.preparing, hours: 0),
      ]);
    final c = await _open(tester, backend, links: links);
    expect(find.text('Reels sin analizar · 2'), findsOneWidget);
    expect(find.text('@midu.dev'), findsOneWidget);
    expect(find.text('hace 2 h'), findsOneWidget);
    expect(find.text('hace 1 min · Preparándose'), findsOneWidget);
    expect(find.text('Ingeniera 2'), findsOneWidget);
    expect(_key('voice-pending-empty'), findsNothing);
    for (final key in ['reel-A', 'reel-link-A', 'pending-reels-toggle']) {
      expect(tester.getSize(_key(key)).height, greaterThanOrEqualTo(48));
    }
    await tester.tap(_key('reel-link-A'));
    expect(links, <String>['https://www.instagram.com/reel/A/']);
    expect(c.pendingByRole, <String, int>{'encargado': 0, 'ingeniera': 2});
  });

  testWidgets('tocar uno lo analiza en la charla de la Ingeniera', (tester) async {
    final backend = _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[_reel('A', 'midu.dev')]);
    final c = await _open(tester, backend);
    c.muted = true; // Como abre Equipo: sin escuchar.
    await tester.tap(_key('reel-A'));
    await tester.pump();
    expect(backend.asked, <String>['A']);
    expect(c.lines.map((l) => l.text),
        contains('Veamos: el reel de @midu.dev'));
  });

  test('cerrar mientras abre el micrófono no lo deja grabando', () async {
    final mic = _SlowMic();
    final c = VoiceModeController(
        backend: _Backend(), microphone: mic, speaker: FakeSpeaker());
    c.roles = await _Backend().roles();
    c.selectedRoleId = 'ingeniera';
    final opened = c.openReel(_reel('A', 'x'));
    await mic.opening.future;
    c.dispose();
    mic.open.complete();
    await opened;
    expect(mic.cancels, 1);
  });

  testWidgets('el que está mirando no se manda dos veces', (tester) async {
    final backend = _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[_reel('A', 'x', busy: true)]);
    await _open(tester, backend);
    expect(find.text('hace 2 h · Analizándolo'), findsOneWidget);
    await tester.tap(_key('reel-A'), warnIfMissed: false);
    await tester.pump();
    expect(backend.asked, isEmpty);
  });

  testWidgets('si no se pudo dice por qué y se reintenta', (tester) async {
    final backend = _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[
        _reel('A', 'x', state: SavedReel.failed, note: 'Instagram pidió esperar un rato'),
      ]);
    await _open(tester, backend);
    expect(find.textContaining('No se pudo: Instagram pidió esperar'), findsOneWidget);
    await tester.tap(_key('reel-retry-A'));
    await tester.pump();
    expect(backend.retried, <String>['A']);
    backend.fails = true;
    await tester.tap(_key('reel-retry-A'));
    await tester.pump();
    expect(_key('pending-reels-note'), findsOneWidget);
  });

  testWidgets('sólo en la Ingeniera, y nada si no hay', (tester) async {
    final backend = _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[_reel('A', 'x')]);
    await _open(tester, backend, role: 'encargado');
    expect(_key('pending-reels'), findsNothing);
    await tester.tap(_key('voice-pending-role-ingeniera'));
    await tester.pump();
    expect(_key('pending-reels'), findsOneWidget);
  });

  testWidgets('sin reels queda «Sin pendientes»', (tester) async {
    await _open(tester, _Backend());
    expect(_key('pending-reels'), findsNothing);
    expect(_key('voice-pending-empty'), findsOneWidget);
  });

  testWidgets('con resultados arranca plegada', (tester) async {
    final backend = _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[_reel('A', 'x')])
      ..pendingResults = const <VoiceResult>[
        VoiceResult(id: 'r', kind: 'finished', done: true, projectName: 'SDK', roleId: 'ingeniera'),
      ];
    await _open(tester, backend);
    expect(_key('reel-A'), findsNothing);
    expect(_key('voice-result-r'), findsOneWidget);
    expect(find.text('Ingeniera 2'), findsOneWidget);
    await tester.tap(_key('pending-reels-toggle'));
    await tester.pump();
    expect(_key('reel-A'), findsOneWidget);
  });

  testWidgets('letra grande y nombre largo entran', (tester) async {
    final backend = _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[
        _reel('A', 'un.nombre.larguisimo_de_instagram_123', state: SavedReel.failed, note: 'No hubo conexión con Instagram'),
      ]);
    await _open(tester, backend, textScale: 1.6);
    expect(tester.takeException(), isNull);
  });

  test('un Bridge que no los mira no muestra nada; el aviso lleva a su charla', () async {
    final api = ApiClient(
        baseUrl: 'http://x', client: MockClient((_) async => http.Response('', 404)));
    expect((await api.listReels()).isEmpty, isTrue);
    const target = ChatNotificationTarget(
        server: 'http://x', sessionId: 's', jobId: 'j', workspacePath: '/w', teamRole: 'ingeniera');
    expect(ChatNotificationTarget.parse(target.payload)?.teamRole, 'ingeniera');
    expect(carMessageFromEvent(<String, dynamic>{'role_id': 'ingeniera', 'team_role': 'ingeniera'}), isNull);
    final board = ReelBoard.fromJson(jsonDecode(
        '{"sin_analizar":[{"code":"A","autor":"x","url":"u","desde":"2026-12-28T14:00:00+00:00","estado":"no_se_pudo","nota":"n","analizando":false}],"analizados":[]}')
        as Map<String, dynamic>);
    expect(board.waiting.single.note, 'n');
  });

  // Capturas a ancho de celular: CAPTURAS=<carpeta> flutter test …
  final folder = Platform.environment['CAPTURAS'];
  testWidgets('capturas', (tester) async {
    Future<void> font(String family, List<String> files) async {
      final loader = FontLoader(family);
      for (final f in files) {
        loader.addFont(File(f).readAsBytes().then((b) => ByteData.view(b.buffer)));
      }
      await loader.load();
    }

    final fonts = '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts';
    await tester.runAsync(() async {
      await font('Roboto', <String>['$fonts/Roboto-Regular.ttf', '$fonts/Roboto-Medium.ttf', '$fonts/Roboto-Bold.ttf']);
      await font('MaterialIcons', <String>['$fonts/MaterialIcons-Regular.otf']);
    });
    Future<void> take(String name, _Backend backend) async {
      await _open(tester, backend);
      final box = _shot.currentContext!.findRenderObject()! as RenderRepaintBoundary;
      await tester.runAsync(() async {
        final image = await box.toImage(pixelRatio: 2);
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        await File('$folder/$name.png').writeAsBytes(bytes!.buffer.asUint8List());
      });
      await tester.pumpWidget(const SizedBox());
    }

    await take('reels-sin-analizar', _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[
        _reel('A', 'prompteafacil', hours: 9),
        _reel('B', 'oscarboix.ia', hours: 8),
        _reel('C', 'cardinal.io', hours: 5),
        _reel('D', 'piero.ia', hours: 4),
        _reel('E', 'midu.dev'),
        _reel('F', 'capazeroo'),
        _reel('G', 'castt.ai', hours: 0),
      ]));
    await take('reels-estados', _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[
        _reel('A', 'prompteafacil', busy: true),
        _reel('B', 'oscarboix.ia', state: SavedReel.preparing),
        _reel('C', 'cardinal.io', state: SavedReel.failed, note: 'Instagram pidió esperar un rato'),
        _reel('D', 'castt.ai', hours: 0),
      ], told: <SavedReel>[
        _reel('E', 'midu.dev', state: SavedReel.told, idea: 'Pruebas por propiedades en los cálculos de plata'),
      ]));
    await take('reels-con-resultados', _Backend()
      ..board = ReelBoard(waiting: <SavedReel>[_reel('A', 'x'), _reel('B', 'y')])
      ..pendingResults = const <VoiceResult>[
        VoiceResult(id: 'r', kind: 'finished', done: true, projectName: 'Plataforma', title: 'Copias de respaldo', roleId: 'ingeniera', summary: 'Quedaron instaladas en las tres computadoras.'),
      ]);
  }, skip: folder == null);
}
