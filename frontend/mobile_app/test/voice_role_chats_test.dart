// Equipo: cada rol tiene su propia charla. Lo de otro rol no se mezcla, se
// marca en su botón, y al volver a abrir se ve lo último que hablaron.
import 'dart:async';

import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/delegated_notice_preference.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'voice_mode_controller_test.dart' show FakeBackend, FakeMic, FakeSpeaker;

const _team = <VoiceRole>[
  VoiceRole(id: 'encargado', name: 'Encargado', voice: 'v1', colorHex: '#4F8DFD', summary: '', isDefault: true),
  VoiceRole(id: 'tesorero', name: 'Tesorero', voice: 'v2', colorHex: '#2FBF71', summary: ''),
  VoiceRole(id: 'ingeniera', name: 'Ingeniera', voice: 'v3', colorHex: '#B57BFF', summary: ''),
];

/// Answers with the role asked for, or the one [routeTo] infers.
class TeamBackend extends FakeBackend {
  String routeTo = 'encargado';

  /// Named in the message: wins over the role picked.
  String? named;
  int historyCalls = 0;
  Completer<void>? historyGate;

  @override
  Future<List<VoiceRole>> roles() async => _team;

  @override
  Future<Map<String, List<VoiceHistoryItem>>?> history({String? roleId}) async {
    historyCalls++;
    final result = await super.history(roleId: roleId);
    await historyGate?.future;
    return result;
  }

  VoiceTurn _turn(String roleId, String text, {String? replaces}) {
    turns++;
    final id = 'job$turns';
    jobs[id] = const VoiceJobState(status: 'running');
    final role = _team.firstWhere((r) => r.id == roleId);
    return VoiceTurn(
        roleId: role.id, roleName: role.name, roleSource: 'x',
        voice: role.voice, colorHex: role.colorHex,
        transcript: text, message: text, sessionId: 's', jobId: id,
        replacesJobId: replaces);
  }

  @override
  Future<VoiceTurn> sendText(String text,
      {String? roleId, String? output, bool ownChat = false}) async {
    texts.add(text);
    ownChats.add(ownChat);
    sentRoles.add(roleId);
    await gate?.future;
    if (failTurns > 0) {
      failTurns--;
      throw Exception('network down');
    }
    return _turn(named ?? roleId ?? routeTo, text);
  }

  @override
  Future<VoiceTurn> sendTurn(XFile audio,
      {String? roleId,
      String? output,
      String? continues,
      int? voicedMs,
      bool ownChat = false,
      String? clientId}) async {
    sentRoles.add(roleId);
    ownChats.add(ownChat);
    await gate?.future;
    return _turn(named ?? roleId ?? routeTo, 'dicho $turns', replaces: continues);
  }

  @override
  Future<VoiceTurn> openResult(String resultId,
      {String? text, String? via, String? output}) async {
    openedResults.add((resultId, text, via));
    return _turn('ingeniera', text ?? 'Ver resultado');
  }

  void answer(String jobId, String text, {List<String> options = const <String>[]}) =>
      jobs[jobId] = VoiceJobState(
          status: 'completed', spokenText: text, options: options);
}

VoiceModeController _controller(TeamBackend backend,
        {VoiceReadStore? readStore, FakeMic? mic, bool separateChats = true}) =>
    VoiceModeController(
      backend: backend,
      microphone: mic ?? FakeMic(),
      speaker: FakeSpeaker(),
      readStore: readStore,
      separateChats: separateChats,
      vad: const VoiceVadSettings(
        tick: Duration(milliseconds: 10),
        minSpeech: Duration(milliseconds: 30),
        endSilence: Duration(milliseconds: 50),
        idleRestart: Duration(seconds: 30),
        bargeMinSpeech: Duration(milliseconds: 40),
      ),
      pollInterval: const Duration(milliseconds: 10),
      noticeEvery: const Duration(milliseconds: 20),
    );

Future<VoiceModeController> _open(TeamBackend backend,
    {VoiceReadStore? readStore, bool separateChats = true}) async {
  final c = _controller(backend, readStore: readStore, separateChats: separateChats);
  await c.setInputMode(VoiceInputMode.text);
  await c.setOutputMode(VoiceOutputMode.read);
  await c.start();
  await _settle();
  return c;
}

Future<void> _settle() => Future<void>.delayed(const Duration(milliseconds: 70));

List<String> _texts(VoiceModeController c) =>
    c.lines.map((l) => '${l.fromBruno ? 'Vos' : l.speaker}: ${l.text}').toList();

VoiceHistoryItem _said(String job, String text) =>
    VoiceHistoryItem(fromBruno: true, text: text, jobId: job);
VoiceHistoryItem _reply(String job, String text,
        {String status = 'completed', List<String> options = const <String>[]}) =>
    VoiceHistoryItem(
        fromBruno: false, text: text, jobId: job, status: status, options: options);

void main() {
  test('each role has its own chat; a late reply is marked, never mixed', () async {
    final backend = TeamBackend();
    final c = await _open(backend);
    c.selectRole('ingeniera');
    await c.sendText('¿cómo va el SDK?');
    expect(backend.ownChats.last, isTrue);
    c.selectRole('encargado');
    await c.sendText('¿y PATSA?');
    expect(_texts(c), <String>['Vos: ¿y PATSA?']);

    backend.answer('job1', 'El SDK está listo.');
    await _settle();
    expect(_texts(c), <String>['Vos: ¿y PATSA?']);
    expect(c.hasUnread('ingeniera'), isTrue);
    expect(c.hasUnread('encargado'), isFalse);
    expect(c.pendingByRole['ingeniera'], 0, reason: 'not the pending count');

    backend.answer('job2', 'PATSA anda.');
    await _settle();
    expect(_texts(c), <String>['Vos: ¿y PATSA?', 'Encargado: PATSA anda.']);
    expect(c.hasUnread('encargado'), isFalse, reason: 'it is on screen');

    c.selectRole('ingeniera');
    expect(c.hasUnread('ingeniera'), isFalse);
    expect(_texts(c),
        <String>['Vos: ¿cómo va el SDK?', 'Ingeniera: El SDK está listo.']);
    // Letting go of the role keeps its chat.
    c.selectRole(null);
    expect(c.lines.last.text, 'El SDK está listo.');
    c.dispose();
  });

  test('no role picked: the line goes to the chat of the role the Bridge infers',
      () async {
    final backend = TeamBackend()..routeTo = 'tesorero';
    final c = await _open(backend);
    backend.gate = Completer<void>();
    final sending = c.sendText('¿cuánto nos deben?');
    await _settle();
    expect(c.currentRoleId, 'encargado');
    expect(c.lines.single.text, '¿cuánto nos deben?', reason: 'shown at once');
    backend.gate!.complete();
    await sending;
    expect(c.currentRoleId, 'tesorero');
    expect(_texts(c), <String>['Vos: ¿cuánto nos deben?']);
    c.selectRole('encargado');
    expect(c.lines, isEmpty);
    c.dispose();
  });

  test('naming another role takes the line and the screen to its chat', () async {
    final backend = TeamBackend();
    final c = await _open(backend);
    c.selectRole('ingeniera');
    backend.named = 'tesorero';
    await c.sendText('Tesorero, ¿cuánto nos deben?');
    expect(c.selectedRoleId, 'tesorero');
    expect(c.lines.single.text, 'Tesorero, ¿cuánto nos deben?');
    c.selectRole('ingeniera');
    expect(c.lines, isEmpty);

    // Bruno already moved elsewhere: the screen stays with him.
    backend.gate = Completer<void>();
    final sending = c.sendText('Tesorero, otra cosa');
    c.selectRole('encargado');
    backend.gate!.complete();
    await sending;
    expect(c.selectedRoleId, 'encargado');
    expect(c.lines, isEmpty);
    c.dispose();
  });

  test('by voice: sent to the role on screen when he stopped talking', () async {
    final backend = TeamBackend()..gate = Completer<void>();
    final mic = FakeMic()..levels.addAll(<double>[-10, -10, -10, -10, -10]);
    final c = _controller(backend, mic: mic);
    c.selectedRoleId = 'ingeniera';
    await c.start();
    await Future<void>.delayed(const Duration(milliseconds: 250));
    c.selectRole('encargado');
    backend.gate!.complete();
    await _settle();
    expect(backend.sentRoles, <String?>['ingeniera']);
    expect(backend.ownChats.single, isFalse,
        reason: 'listening he may answer a notice just heard');
    expect(c.lines, isEmpty);
    c.selectRole('ingeniera');
    expect(c.lines.single.fromBruno, isTrue);
    c.dispose();
  });

  test('a notice of another role is marked; its question waits in its chat',
      () async {
    final backend = TeamBackend()..mode = VoiceNoticeMode.semi;
    final c = await _open(backend);
    c.selectRole('encargado');
    backend.notices.add(const VoiceNotice(
        id: 'r1', kind: 'finished', roleId: 'ingeniera', mode: VoiceNoticeMode.semi,
        speech: 'Me llegó lo del Bridge. ¿Querés que la veamos?'));
    await _settle();
    expect(c.lines, isEmpty);
    expect(c.hasUnread('ingeniera'), isTrue);

    // Talking with the Encargado leaves the question open.
    await c.sendText('¿cómo va PATSA?');
    backend.answer('job1', '¿Lo mando?', options: <String>['Sí, mandalo', 'No']);
    await _settle();
    expect(c.decisionLine!.options, <String>['Sí, mandalo', 'No']);
    c.selectRole('ingeniera');
    expect(c.hasUnread('ingeniera'), isFalse);
    final notice = c.decisionLine!;
    expect(notice.options, <String>['Sí, veamos', 'Ahora no']);
    await c.chooseOption(notice, 'Sí, veamos');
    expect(c.lines.last.text, 'Sí, veamos');
    expect(c.decisionLine, isNull);
    c.selectRole('encargado');
    final ask = c.decisionLine!;
    await c.chooseOption(ask, 'Sí, mandalo');
    expect(backend.sentRoles.last, 'encargado');
    expect(c.decisionLine, isNull);
    c.dispose();
  });

  test('opening the screen shows the last of each role, with open buttons',
      () async {
    final backend = TeamBackend()
      ..kept = <String, List<VoiceHistoryItem>>{
        'encargado': <VoiceHistoryItem>[_said('a', 'hola'), _reply('a', 'Hola Bruno.')],
        'ingeniera': <VoiceHistoryItem>[
          _said('b', '¿se puede?'),
          _reply('b', '¿Lo mando?', options: <String>['Sí, mandalo', 'Todavía no']),
        ],
      };
    final c = await _open(backend);
    expect(_texts(c), <String>['Vos: hola', 'Encargado: Hola Bruno.']);
    c.selectRole('ingeniera');
    expect(_texts(c), <String>['Vos: ¿se puede?', 'Ingeniera: ¿Lo mando?']);
    final line = c.decisionLine!;
    await c.chooseOption(line, 'Sí, mandalo');
    expect(backend.sentRoles.last, 'ingeniera');
    // The answer the Bridge lists meanwhile does not bring the buttons back.
    await c.refreshChat();
    expect(c.decisionLine, isNull);
    c.dispose();
  });

  test('what comes live and what the Bridge keeps never repeats', () async {
    final backend = TeamBackend();
    final c = await _open(backend);
    c.selectRole('ingeniera');
    // The Bridge lists the turn before its answer to the phone arrives.
    backend.gate = Completer<void>();
    final sending = c.sendText('¿cómo va?');
    backend.kept = <String, List<VoiceHistoryItem>>{
      'ingeniera': <VoiceHistoryItem>[
        _said('x', 'antes'),
        _reply('x', 'Lo de antes.'),
        _said('job1', '¿cómo va?'),
        _reply('job1', 'Va', status: 'pending'),
      ],
    };
    await c.refreshChat();
    backend.gate!.complete();
    await sending;
    backend.jobs['job1'] =
        const VoiceJobState(status: 'running', spokenText: 'Va bien');
    await _settle();
    const all = <String>[
      'Vos: antes', 'Ingeniera: Lo de antes.', 'Vos: ¿cómo va?',
    ];
    expect(_texts(c), <String>[...all, 'Ingeniera: Va bien']);
    backend.answer('job1', 'Va bien y listo.');
    await _settle();
    backend.kept!['ingeniera']!
      ..removeLast()
      ..add(_reply('job1', 'Va bien y listo.'));
    await c.refreshChat();
    await c.refreshChat('ingeniera');
    expect(_texts(c), <String>[...all, 'Ingeniera: Va bien y listo.']);
    c.dispose();
  });

  test('a message that could not be sent is not left as if it had gone',
      () async {
    final backend = TeamBackend()
      ..kept = <String, List<VoiceHistoryItem>>{
        'encargado': <VoiceHistoryItem>[_said('a', 'uno'), _reply('a', 'Dos.')],
      };
    final c = await _open(backend);
    backend.failTurns = 1;
    expect(await c.sendText('tres'), isFalse, reason: 'back to the composer');
    await c.refreshChat();
    expect(_texts(c), <String>['Vos: uno', 'Encargado: Dos.']);
    expect(c.statusText, contains('No pude mandarlo'));
    c.dispose();
  });

  test('closed while a role was answering: the reply shows up, with its mark',
      () async {
    final store = MemoryVoiceReadStore();
    final backend = TeamBackend()
      ..kept = <String, List<VoiceHistoryItem>>{
        'ingeniera': <VoiceHistoryItem>[_said('a', 'uno'), _reply('a', 'Dos.')],
      };
    final first = await _open(backend, readStore: store);
    expect(first.hasUnread('ingeniera'), isFalse, reason: 'first time: all seen');
    first.dispose();

    backend.kept!['ingeniera']!.addAll(<VoiceHistoryItem>[
      _said('b', 'tres'),
      _reply('b', '', status: 'pending'),
    ]);
    final c = await _open(backend, readStore: store);
    expect(c.hasUnread('ingeniera'), isFalse);
    backend.kept!['ingeniera']!
      ..removeLast()
      ..add(_reply('b', '¿Cuatro?', options: <String>['Sí', 'No']));
    await _settle();
    expect(c.hasUnread('ingeniera'), isTrue);
    expect(c.lines, isEmpty, reason: 'on the Encargado');
    c.selectRole('ingeniera');
    expect(c.lines.last.text, '¿Cuatro?');
    expect(c.decisionLine!.options, <String>['Sí', 'No']);
    final calls = backend.historyCalls;
    await _settle();
    expect(backend.historyCalls - calls, lessThanOrEqualTo(1),
        reason: 'nothing pending: it stops asking');
    c.dispose();

    // Seen now; a newer one while closed is marked when opening again.
    final again = await _open(backend, readStore: store);
    expect(again.hasUnread('ingeniera'), isFalse);
    again.dispose();
    backend.kept!['ingeniera']!
        .addAll(<VoiceHistoryItem>[_said('c', 'cinco'), _reply('c', 'Seis.')]);
    final last = await _open(backend, readStore: store);
    expect(last.hasUnread('ingeniera'), isTrue);
    last.dispose();
  });

  test('the very first reply of a role, arriving after opening, is marked',
      () async {
    final backend = TeamBackend()
      ..kept = <String, List<VoiceHistoryItem>>{
        'ingeniera': <VoiceHistoryItem>[
          _said('a', 'uno'),
          _reply('a', 'Dos a med', status: 'pending'),
        ],
      };
    final c = await _open(backend, readStore: MemoryVoiceReadStore());
    expect(c.hasUnread('ingeniera'), isFalse);
    backend.kept!['ingeniera']!
      ..removeLast()
      ..add(_reply('a', 'Dos a medias no.'));
    await _settle();
    expect(c.hasUnread('ingeniera'), isTrue);
    c.dispose();
  });

  test('older Bridge without history, or it fails: works as before', () async {
    final backend = TeamBackend();
    final c = await _open(backend);
    await c.sendText('hola');
    backend.answer('job1', 'Hola.');
    await _settle();
    expect(_texts(c), <String>['Vos: hola', 'Encargado: Hola.']);
    c.dispose();
  });

  test('80 lines are kept per role', () async {
    final backend = TeamBackend();
    final c = await _open(backend);
    c.selectRole('ingeniera');
    await c.sendText('única');
    c.selectRole('encargado');
    for (var i = 0; i < 85; i++) {
      await c.sendText('m$i');
    }
    expect(c.lines.length, 80);
    expect(c.lines.last.text, 'm84');
    c.selectRole('ingeniera');
    expect(c.lines.single.text, 'única');
    c.dispose();
  });

  test('the car call keeps a single conversation and asks for no history',
      () async {
    final backend = TeamBackend();
    final c = await _open(backend, separateChats: false);
    c.selectRole('ingeniera');
    await c.sendText('uno');
    c.selectRole('encargado');
    await c.sendText('dos');
    expect(_texts(c), <String>['Vos: uno', 'Vos: dos']);
    expect(backend.historyCalls, 0);
    expect(backend.ownChats, <bool>[false, false]);
    expect(c.hasUnread('ingeniera'), isFalse);
    c.dispose();
  });

  testWidgets('screen: mark on the chip, chats apart and opened at the end',
      (tester) async {
    final backend = TeamBackend()
      ..kept = <String, List<VoiceHistoryItem>>{
        for (final role in <String>['encargado', 'ingeniera'])
          role: <VoiceHistoryItem>[
            for (var i = 0; i < 30; i++) ...<VoiceHistoryItem>[
              _said('$role$i', '$role pregunta $i'),
              _reply('$role$i', '$role respuesta $i'),
            ],
          ],
      };
    late VoiceModeController c;
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        noticePreference: MemoryDelegatedNoticePreference(DelegatedNoticeMode.text),
        inputModeStore: MemoryVoiceInputModeStore(VoiceInputMode.text),
        panelStore: MemoryVoiceControlsPanelStore(),
        bluetoothProbe: () async => false,
        controllerFactory: () => c = _controller(backend),
      ),
    ));
    await tester.runAsync(_settle);
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('encargado respuesta 29'), findsOneWidget);
    // Bruno reads something old, then goes to the Ingeniera.
    await tester.drag(find.byKey(const ValueKey('voice-conversation')),
        const Offset(0, 600));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('encargado respuesta 29'), findsNothing);

    await tester.tap(find.byKey(const ValueKey('voice-role-ingeniera')));
    await tester.runAsync(_settle);
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('ingeniera respuesta 29'), findsOneWidget);
    expect(find.textContaining('encargado'), findsNothing);
    expect(
        tester.widget<Text>(find.byKey(const ValueKey('voice-mode-role-name'))).data,
        'Ingeniera');

    // She is asked, he goes back: the end again, and her reply is marked.
    await tester.runAsync(() => c.sendText('¿listo?'));
    await tester.tap(find.byKey(const ValueKey('voice-role-encargado')));
    backend.answer('job1', 'Listo.');
    await tester.runAsync(_settle);
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('encargado respuesta 29'), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-role-new-ingeniera')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-role-count-ingeniera')), findsNothing);
    expect(find.text('Listo.'), findsNothing);

    await tester.tap(find.byKey(const ValueKey('voice-role-ingeniera')));
    await tester.runAsync(_settle);
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byKey(const ValueKey('voice-role-new-ingeniera')), findsNothing);
    expect(find.text('Listo.'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });
}
