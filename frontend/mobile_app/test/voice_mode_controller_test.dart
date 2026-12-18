import 'dart:async';

import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/delegated_notice_preference.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

const _roles = <VoiceRole>[
  VoiceRole(id: 'encargado', name: 'Encargado', voice: 'es-AR-TomasNeural', colorHex: '#4F8DFD', summary: '', isDefault: true),
  VoiceRole(id: 'tesorero', name: 'Tesorero', voice: 'es-UY-MateoNeural', colorHex: '#2FBF71', summary: ''),
];

class FakeBackend implements VoiceBackend {
  final List<String?> sentRoles = <String?>[];
  final List<(String, String)> spoken = <(String, String)>[];
  final Map<String, VoiceJobState> jobs = <String, VoiceJobState>{};
  int turns = 0;

  @override
  Future<List<VoiceRole>> roles() async => _roles;

  @override
  Future<VoiceTurn> sendTurn(XFile audio, {String? roleId}) async {
    sentRoles.add(roleId);
    turns++;
    final id = 'job$turns';
    jobs[id] = const VoiceJobState(status: 'running', activity: 'Revisando Gestión');
    return VoiceTurn(
      roleId: 'tesorero', roleName: 'Tesorero', roleSource: 'named',
      voice: 'es-UY-MateoNeural', colorHex: '#2FBF71',
      transcript: 'Tesorero, cuánto nos deben', message: 'cuánto nos deben',
      sessionId: 's1', jobId: id,
    );
  }

  @override
  Future<VoiceJobState> job(String jobId) async => jobs[jobId]!;

  void Function()? onSpeech;

  @override
  Future<List<int>> speech(String text, {required String voice}) async {
    onSpeech?.call();
    spoken.add((voice, text));
    return <int>[1, 2, 3];
  }

  final List<VoiceNotice> notices = <VoiceNotice>[];
  final List<String> acked = <String>[];

  @override
  Future<VoiceNotice?> nextNotice() async =>
      notices.where((n) => !acked.contains(n.id)).firstOrNull;

  @override
  Future<void> ackNotice(String noticeId) async => acked.add(noticeId);
}

class FakeMic implements VoiceMicrophone {
  final List<double> levels = <double>[];
  int starts = 0;
  int stops = 0;
  int cancels = 0;
  bool granted = true;

  @override
  Future<bool> hasPermission() async => granted;
  final List<bool> overPlayback = <bool>[];
  @override
  Future<void> start({bool overPlayback = false}) async {
    starts++;
    this.overPlayback.add(overPlayback);
  }
  @override
  Future<XFile?> stop() async {
    stops++;
    return XFile('turn.m4a');
  }

  @override
  Future<void> cancel() async => cancels++;
  @override
  Future<double> level() async => levels.isEmpty ? -80 : levels.removeAt(0);
  @override
  Future<void> dispose() async {}
}

class FakeSpeaker implements VoiceSpeaker {
  int plays = 0;
  @override
  Future<void> play(List<int> mp3Bytes) async => plays++;
  @override
  Future<void> stop() async {}
  @override
  Future<void> dispose() async {}
}

/// Plays until stopped (or [finish]ed), like a real reply on the speaker.
class SlowSpeaker implements VoiceSpeaker {
  int plays = 0;
  int stops = 0;
  Completer<void>? _done;
  @override
  Future<void> play(List<int> mp3Bytes) async {
    plays++;
    _done = Completer<void>();
    await _done!.future;
  }

  void finish() => _done?.complete();
  @override
  Future<void> stop() async {
    stops++;
    if (_done != null && !_done!.isCompleted) _done!.complete();
  }

  @override
  Future<void> dispose() async {}
}

VoiceModeController _controller(FakeBackend b, FakeMic m, VoiceSpeaker s,
    {bool bargeIn = false}) {
  return VoiceModeController(
    backend: b,
    microphone: m,
    speaker: s,
    bargeIn: bargeIn,
    vad: const VoiceVadSettings(
      tick: Duration(milliseconds: 10),
      minSpeech: Duration(milliseconds: 30),
      endSilence: Duration(milliseconds: 50),
      idleRestart: Duration(seconds: 30),
      bargeMinSpeech: Duration(milliseconds: 40),
    ),
    pollInterval: const Duration(milliseconds: 20),
    longTaskAfter: const Duration(minutes: 5),
  );
}

void main() {
  test('splits replies so the first sentence plays alone', () {
    expect(
      splitIntoSpeechChunks('Listo. Publiqué Peloteo. Falta que lo pruebes.'),
      <String>['Listo.', 'Publiqué Peloteo. Falta que lo pruebes.'],
    );
    expect(splitIntoSpeechChunks('   '), isEmpty);
  });

  test('detects end of speech, sends the turn and speaks the reply with the role voice', () async {
    final backend = FakeBackend();
    final mic = FakeMic()..levels.addAll(<double>[-20, -20, -20, -20, -70, -70, -70, -70, -70, -70, -70]);
    final speaker = FakeSpeaker();
    final controller = _controller(backend, mic, speaker);

    await controller.start();
    expect(controller.phase, VoicePhase.listening);
    expect(controller.activeRole!.id, 'encargado');

    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(backend.turns, 1);
    expect(mic.stops, 1);
    expect(controller.activeRole!.id, 'tesorero');
    expect(controller.lastHeard, 'Tesorero, cuánto nos deben');
    expect(controller.pendingCount, 1);

    backend.jobs['job1'] = const VoiceJobState(
      status: 'completed',
      response: 'Nos deben dos facturas. **A Las Brasas** debe la de noviembre.',
    );
    await Future<void>.delayed(const Duration(milliseconds: 200));
    expect(controller.pendingCount, 0);
    expect(backend.spoken.map((e) => e.$1).toSet(), <String>{'es-UY-MateoNeural'});
    expect(backend.spoken.first.$2, 'Nos deben dos facturas.');
    expect(speaker.plays, 2);
    expect(controller.phase, VoicePhase.listening);
    controller.dispose();
  });

  test('speaks the instant acknowledgement, then agent text as it streams, without repeating', () async {
    final backend = FakeBackend();
    final mic = FakeMic()..levels.addAll(<double>[-20, -20, -20, -20, -70, -70, -70, -70, -70, -70, -70]);
    final speaker = FakeSpeaker();
    final controller = _controller(backend, mic, speaker);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(backend.turns, 1);

    backend.jobs['job1'] = const VoiceJobState(
      status: 'running', quickReady: true, quickReply: 'Dale, me fijo en las deudas.');
    await Future<void>.delayed(const Duration(milliseconds: 150));
    expect(backend.spoken.map((e) => e.$2), contains('Dale, me fijo en las deudas.'));

    backend.jobs['job1'] = const VoiceJobState(
      status: 'running', quickReady: true, quickReply: 'Dale, me fijo en las deudas.',
      commentary: <String>['Encontré dos facturas pendientes.']);
    await Future<void>.delayed(const Duration(milliseconds: 150));
    expect(backend.spoken.last.$2, 'Encontré dos facturas pendientes.');

    backend.jobs['job1'] = const VoiceJobState(
      status: 'completed', quickReady: true, quickReply: 'Dale, me fijo en las deudas.',
      response: 'A Las Brasas debe la de noviembre.',
      commentary: <String>['Encontré dos facturas pendientes.', 'A Las Brasas debe la de noviembre.']);
    await Future<void>.delayed(const Duration(milliseconds: 200));
    final texts = backend.spoken.map((e) => e.$2).toList();
    expect(texts.where((t) => t == 'A Las Brasas debe la de noviembre.').length, 1);
    expect(texts.where((t) => t == 'Dale, me fijo en las deudas.').length, 1);
    expect(controller.pendingCount, 0);
    expect(controller.phase, VoicePhase.listening);
    controller.dispose();
  });

  test('a late acknowledgement is dropped once the answer arrives', () async {
    final backend = FakeBackend();
    final mic = FakeMic()..levels.addAll(<double>[-20, -20, -20, -20, -70, -70, -70, -70, -70, -70, -70]);
    final controller = _controller(backend, mic, FakeSpeaker());
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 250));
    backend.jobs['job1'] = const VoiceJobState(
      status: 'completed', quickReady: true, quickReply: 'Dale, me fijo.',
      response: 'Nadie debe nada.');
    await Future<void>.delayed(const Duration(milliseconds: 200));
    expect(backend.spoken.map((e) => e.$2).toList(), <String>['Nadie debe nada.']);
    controller.dispose();
  });

  test('selected role is sent and mute stops listening', () async {
    final backend = FakeBackend();
    final mic = FakeMic();
    final controller = _controller(backend, mic, FakeSpeaker());
    await controller.start();
    controller.selectRole('tesorero');
    expect(controller.activeRole!.id, 'tesorero');
    await controller.toggleMute();
    expect(controller.phase, VoicePhase.paused);
    expect(mic.cancels, 1);
    await controller.toggleMute();
    expect(controller.phase, VoicePhase.listening);
    controller.dispose();
  });

  test('muting while Bruno is still talking sends what he said', () async {
    final backend = FakeBackend();
    final mic = FakeMic()..levels.addAll(List<double>.filled(40, -20));
    final controller = _controller(backend, mic, FakeSpeaker());
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 120));
    final sentBefore = backend.turns;
    await controller.toggleMute();
    expect(backend.turns, sentBefore + 1);
    expect(mic.cancels, 0);
    expect(controller.phase, VoicePhase.paused);
    expect(controller.pendingCount, 1);
    controller.dispose();
  });

  test('the Encargado tells finished delegated work one notice at a time', () async {
    final backend = FakeBackend()
      ..notices.addAll(const <VoiceNotice>[
        VoiceNotice(id: 'n1', kind: 'finished', speech: 'Terminó lo de PATSA. Quedó el botón nuevo en dev.'),
        VoiceNotice(id: 'n2', kind: 'decision', speech: 'Polo Barber necesita que decidas: ¿lo paso a QA?'),
      ]);
    final controller = VoiceModeController(
      backend: backend,
      microphone: FakeMic(),
      speaker: FakeSpeaker(),
      vad: const VoiceVadSettings(tick: Duration(milliseconds: 10), idleRestart: Duration(seconds: 30)),
      pollInterval: const Duration(milliseconds: 20),
      noticeEvery: const Duration(milliseconds: 60),
    );
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 40));
    expect(backend.spoken.map((e) => e.$1).toSet(), <String>{'es-AR-TomasNeural'});
    expect(backend.spoken.map((e) => e.$2).join(' '), contains('Terminó lo de PATSA.'));
    expect(backend.spoken.map((e) => e.$2).join(' '), isNot(contains('Polo Barber')));
    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(backend.acked, <String>['n1', 'n2']);
    expect(backend.spoken.map((e) => e.$2).join(' '), contains('Polo Barber necesita'));
    controller.dispose();
  });

  test('a notice is said with the voice of the role that owns the job', () async {
    final backend = FakeBackend()
      ..notices.addAll(const <VoiceNotice>[
        VoiceNotice(id: 'n1', kind: 'decision', roleId: 'tesorero', speech: 'PATSA necesita que decidas: ¿emito las facturas?'),
        VoiceNotice(id: 'n2', kind: 'finished', roleId: 'desconocido', speech: 'Terminó lo de Polo.'),
      ]);
    final controller = VoiceModeController(
      backend: backend,
      microphone: FakeMic(),
      speaker: FakeSpeaker(),
      vad: const VoiceVadSettings(tick: Duration(milliseconds: 10), idleRestart: Duration(seconds: 30)),
      pollInterval: const Duration(milliseconds: 20),
      noticeEvery: const Duration(milliseconds: 40),
    );
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 300));
    expect(backend.acked, <String>['n1', 'n2']);
    final byText = {for (final e in backend.spoken) e.$2: e.$1};
    expect(byText.entries.firstWhere((e) => e.key.contains('facturas')).value, 'es-UY-MateoNeural');
    // Unknown role: the Encargado says it.
    expect(byText['Terminó lo de Polo.'], 'es-AR-TomasNeural');
    controller.dispose();
  });

  test('opened from «Escuchar» it speaks the notice before listening', () async {
    final backend = FakeBackend()
      ..notices.add(const VoiceNotice(id: 'n1', kind: 'finished', speech: 'Terminó lo de PATSA.'));
    final mic = FakeMic();
    int? micStartsWhenSpoken;
    final controller = VoiceModeController(
      backend: backend,
      microphone: mic,
      speaker: FakeSpeaker(),
      vad: const VoiceVadSettings(tick: Duration(milliseconds: 10), idleRestart: Duration(seconds: 30)),
      pollInterval: const Duration(seconds: 10), // no polling: only the start check
      noticeEvery: const Duration(seconds: 10),
      announceNoticesOnStart: true,
    );
    backend.onSpeech = () => micStartsWhenSpoken ??= mic.starts;
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 50));
    expect(backend.spoken.map((e) => e.$2), contains('Terminó lo de PATSA.'));
    expect(micStartsWhenSpoken, 0); // spoke before opening the microphone
    expect(backend.acked, <String>['n1']);
    expect(mic.starts, 1); // and then listens
    controller.dispose();
  });

  test('reports missing microphone permission', () async {
    final mic = FakeMic()..granted = false;
    final controller = _controller(FakeBackend(), mic, FakeSpeaker());
    await controller.start();
    expect(controller.phase, VoicePhase.error);
    expect(controller.statusText, contains('micrófono'));
    controller.dispose();
  });

  testWidgets('voice screen shows the role and big controls', (tester) async {
    final backend = FakeBackend();
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        controllerFactory: () => _controller(backend, FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byKey(const ValueKey('voice-mode-role-name')), findsOneWidget);
    expect(find.text('Encargado'), findsWidgets);
    expect(find.byKey(const ValueKey('voice-role-tesorero')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-mode-mute')), findsOneWidget);
    expect(find.text('Te escucho'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('voice-mode-mute')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.textContaining('Micrófono apagado'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  testWidgets('voice screen switch changes how delegated notices open', (tester) async {
    final preference = MemoryDelegatedNoticePreference();
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        noticePreference: preference,
        controllerFactory: () => _controller(FakeBackend(), FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Avisos de trabajos: leerlos en el chat'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('voice-notice-mode-switch')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(preference.mode, DelegatedNoticeMode.voice);
    expect(find.text('Avisos de trabajos: escucharlos'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('voice-notice-mode-switch')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(preference.mode, DelegatedNoticeMode.text);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  test('talking over a reply cuts it and what Bruno says becomes the next turn', () async {
    final backend = FakeBackend()
      ..notices.add(const VoiceNotice(id: 'n1', kind: 'finished',
          speech: 'Terminó lo de PATSA. Quedó el botón nuevo en dev y falta que lo pruebes.'));
    // Leftover echo of the reply (-35 dB) must not cut it; Bruno (-20) does.
    final mic = FakeMic()
      ..levels.addAll(<double>[
        ...List<double>.filled(8, -35),
        ...List<double>.filled(8, -20),
        ...List<double>.filled(10, -70),
      ]);
    final speaker = SlowSpeaker();
    final controller = VoiceModeController(
      backend: backend,
      microphone: mic,
      speaker: speaker,
      bargeIn: true,
      announceNoticesOnStart: true,
      vad: const VoiceVadSettings(
        tick: Duration(milliseconds: 10),
        minSpeech: Duration(milliseconds: 30),
        endSilence: Duration(milliseconds: 50),
        idleRestart: Duration(seconds: 30),
        bargeMinSpeech: Duration(milliseconds: 40),
      ),
      pollInterval: const Duration(milliseconds: 20),
      longTaskAfter: const Duration(minutes: 5),
    );
    unawaited(controller.start());
    await Future<void>.delayed(const Duration(milliseconds: 60));
    expect(controller.phase, VoicePhase.speaking);
    expect(mic.overPlayback, contains(true));
    expect(speaker.stops, 0, reason: 'echo alone does not interrupt');

    await Future<void>.delayed(const Duration(milliseconds: 300));
    expect(speaker.stops, greaterThan(0));
    expect(speaker.plays, 1, reason: 'the rest of the reply is dropped');
    expect(backend.acked, <String>['n1']);
    expect(backend.turns, 1, reason: 'what he said is sent as a new turn');
    expect(mic.cancels, 0, reason: 'his words were kept, not thrown away');
    controller.dispose();
  });

  test('with the microphone off the reply plays to the end', () async {
    final backend = FakeBackend()
      ..notices.add(const VoiceNotice(id: 'n1', kind: 'finished', speech: 'Terminó lo de PATSA.'));
    final mic = FakeMic()..levels.addAll(List<double>.filled(40, -20));
    final speaker = SlowSpeaker();
    final controller = _controller(backend, mic, speaker, bargeIn: true);
    await controller.start();
    await controller.toggleMute();
    final startsBefore = mic.starts;
    await Future<void>.delayed(const Duration(milliseconds: 150));
    expect(controller.phase, VoicePhase.speaking);
    expect(mic.starts, startsBefore);
    speaker.finish();
    await Future<void>.delayed(const Duration(milliseconds: 50));
    expect(speaker.stops, 0);
    expect(backend.turns, 0);
    expect(controller.phase, VoicePhase.paused);
    controller.dispose();
  });
}
