// Botones de respuesta rápida en Equipo: cuando un rol pide una decisión
// propone opciones; tocar una es como decirla.
import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/delegated_notice_preference.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'voice_mode_controller_test.dart'
    show FakeBackend, FakeMic, FakeSpeaker;

const _ask = '¿Lo mando a ejecutar?';

VoiceModeController _controller(FakeBackend backend) => VoiceModeController(
      backend: backend,
      microphone: FakeMic(),
      speaker: FakeSpeaker(),
      vad: const VoiceVadSettings(
        tick: Duration(milliseconds: 10),
        minSpeech: Duration(milliseconds: 30),
        endSilence: Duration(milliseconds: 50),
        idleRestart: Duration(seconds: 30),
        bargeMinSpeech: Duration(milliseconds: 40),
      ),
      pollInterval: const Duration(milliseconds: 20),
    );

Future<VoiceModeController> _typing(FakeBackend backend) async {
  final controller = _controller(backend);
  await controller.setInputMode(VoiceInputMode.text);
  await controller.setOutputMode(VoiceOutputMode.read);
  await controller.start();
  return controller;
}

Future<void> _settle() => Future<void>.delayed(const Duration(milliseconds: 120));

void main() {
  test('a decision shows the options; tapping one sends it to the role that asked',
      () async {
    final backend = FakeBackend();
    final controller = await _typing(backend);
    await controller.sendText('¿qué hacemos con el favicon?');
    backend.jobs['job1'] = const VoiceJobState(
        status: 'running', spokenText: 'Falta el favicon.');
    await _settle();
    expect(controller.decisionLine, isNull, reason: 'only once it finished');
    backend.jobs['job1'] = const VoiceJobState(
        status: 'completed',
        spokenText: 'Falta el favicon. $_ask',
        options: <String>['Sí, mandalo', 'No']);
    await _settle();
    final line = controller.decisionLine!;
    expect(line.text, 'Falta el favicon. $_ask');
    expect(line.options, <String>['Sí, mandalo', 'No']);

    await controller.chooseOption(line, 'Sí, mandalo');
    expect(backend.texts.last, 'Sí, mandalo');
    expect(backend.sentRoles.last, 'tesorero', reason: 'the role that asked');
    expect(controller.decisionLine, isNull, reason: 'used once, then gone');
    expect(controller.lines.where((l) => l.fromBruno).last.text, 'Sí, mandalo');
    // A second tap on the stale line does nothing.
    final sent = backend.texts.length;
    await controller.chooseOption(line, 'No');
    expect(backend.texts.length, sent);
    controller.dispose();
  });

  test('answering by text instead hides the buttons; plain replies have none',
      () async {
    final backend = FakeBackend();
    final controller = await _typing(backend);
    await controller.sendText('¿lo pasamos a QA?');
    backend.jobs['job1'] = const VoiceJobState(
        status: 'completed',
        spokenText: '¿Lo paso a QA?',
        options: <String>['Dale, pasalo a QA', 'Todavía no']);
    await _settle();
    expect(controller.decisionLine, isNotNull);
    await controller.sendText('esperá, primero contame qué cambió');
    expect(controller.decisionLine, isNull);
    backend.jobs['job2'] = const VoiceJobState(
        status: 'completed', spokenText: 'Cambió el login.');
    await _settle();
    expect(controller.decisionLine, isNull);
    controller.dispose();
  });

  test('if Bruno already said something else, a late question shows no buttons',
      () async {
    final backend = FakeBackend();
    final controller = await _typing(backend);
    await controller.sendText('¿qué camino tomamos?');
    await controller.sendText('mejor contame primero cómo va PATSA');
    backend.jobs['job1'] = const VoiceJobState(
        status: 'completed',
        spokenText: '¿Cuál mando?',
        options: <String>['Mandalo con el corto', 'Mandalo con el largo']);
    await _settle();
    expect(controller.decisionLine, isNull);
    controller.dispose();
  });

  testWidgets('big buttons under the reply; tapping one answers', (tester) async {
    final backend = FakeBackend();
    late VoiceModeController controller;
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        noticePreference: MemoryDelegatedNoticePreference(DelegatedNoticeMode.text),
        inputModeStore: MemoryVoiceInputModeStore(VoiceInputMode.text),
        panelStore: MemoryVoiceControlsPanelStore(),
        bluetoothProbe: () async => false,
        controllerFactory: () => controller = _controller(backend),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.runAsync(() async {
      await controller.sendText('¿qué hacemos?');
      backend.jobs['job1'] = const VoiceJobState(
          status: 'completed',
          spokenText: 'Hay dos caminos. ¿Cuál mando?',
          options: <String>[
            'Mandalo con el camino corto',
            'Mandalo con el camino largo',
            'Todavía no',
          ]);
      await _settle();
    });
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byKey(const ValueKey('voice-quick-answers')), findsOneWidget);
    expect(find.text('Mandalo con el camino corto'), findsOneWidget);
    expect(find.text('Todavía no'), findsOneWidget);
    final size = tester.getSize(find.byKey(const ValueKey('voice-quick-answer-0')));
    expect(size.height, greaterThanOrEqualTo(48));

    await tester.tap(find.byKey(const ValueKey('voice-quick-answer-1')));
    await tester.runAsync(_settle);
    await tester.pump(const Duration(milliseconds: 50));
    expect(backend.texts.last, 'Mandalo con el camino largo');
    expect(find.byKey(const ValueKey('voice-quick-answers')), findsNothing);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  test('«¿Querés que la veamos?» has «Sí, veamos» / «Ahora no»', () async {
    VoiceNotice notice(String id) => VoiceNotice(
        id: id, kind: 'finished', roleId: 'tesorero', mode: VoiceNoticeMode.semi,
        speech: 'Me llegó lo de PATSA. ¿Querés que la veamos?');
    final backend = FakeBackend()
      ..mode = VoiceNoticeMode.semi
      ..pendingResults = <VoiceResult>[
        const VoiceResult(id: 'r1', kind: 'finished', done: true, projectName: 'PATSA', roleId: 'tesorero'),
      ]
      ..notices.add(notice('r1'));
    final controller = VoiceModeController(
      backend: backend,
      microphone: FakeMic(),
      speaker: FakeSpeaker(),
      vad: const VoiceVadSettings(
        tick: Duration(milliseconds: 10),
        minSpeech: Duration(milliseconds: 30),
        endSilence: Duration(milliseconds: 50),
        idleRestart: Duration(seconds: 30),
        bargeMinSpeech: Duration(milliseconds: 40),
      ),
      pollInterval: const Duration(milliseconds: 20),
      noticeEvery: const Duration(milliseconds: 20),
      announceNoticesOnStart: true,
    );
    await controller.setInputMode(VoiceInputMode.text);
    await controller.setOutputMode(VoiceOutputMode.read);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 300));
    final line = controller.decisionLine!;
    expect(line.options, <String>['Sí, veamos', 'Ahora no']);
    await controller.chooseOption(line, 'Sí, veamos');
    expect(backend.openedResults.single, ('r1', null, 'semi'));
    expect(controller.decisionLine, isNull);

    // «Ahora no» on another offer is sent as Bruno's words.
    backend.notices.add(notice('r2'));
    await Future<void>.delayed(const Duration(milliseconds: 300));
    final second = controller.decisionLine!;
    await controller.chooseOption(second, 'Ahora no');
    expect(backend.texts.last, 'Ahora no');
    expect(backend.openedResults.length, 1);
    controller.dispose();
  });
}
