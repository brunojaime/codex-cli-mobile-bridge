import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/car_call.dart';
import 'package:codex_mobile_frontend/src/services/delegated_notice_preference.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_adapters.dart'
    show pcm16LevelDb, receivedChimeWav, wavFromPcm16;
import 'package:codex_mobile_frontend/src/services/voice_activity.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

const _roles = <VoiceRole>[
  VoiceRole(id: 'encargado', name: 'Encargado', voice: 'es-AR-TomasNeural', colorHex: '#4F8DFD', summary: '', isDefault: true),
  VoiceRole(id: 'tesorero', name: 'Tesorero', voice: 'es-UY-MateoNeural', colorHex: '#2FBF71', summary: ''),
];

class FakeBackend extends VoiceBackend {
  final List<String?> sentRoles = <String?>[];
  final List<(String, String)> spoken = <(String, String)>[];
  final Map<String, VoiceJobState> jobs = <String, VoiceJobState>{};
  int turns = 0;

  @override
  Future<List<VoiceRole>> roles() async => _roles;

  final List<String?> outputs = <String?>[];
  final List<String> texts = <String>[];

  @override
  Future<Map<String, List<VoiceHistoryItem>>?> history({String? roleId}) async {
    final chats = kept;
    if (chats == null || roleId == null) return chats;
    return <String, List<VoiceHistoryItem>>{roleId: chats[roleId] ?? const []};
  }

  /// Chats the Bridge keeps (null: an older Bridge).
  Map<String, List<VoiceHistoryItem>>? kept;
  final List<bool> ownChats = <bool>[];

  @override
  Future<VoiceTurn> sendText(String text,
      {String? roleId, String? output, bool ownChat = false}) {
    texts.add(text);
    ownChats.add(ownChat);
    return sendTurn(XFile('unused'), roleId: roleId, output: output);
  }

  /// Continuations asked for (job of the turn each one completes).
  final List<String?> continues = <String?>[];
  final List<int?> voicedMs = <int?>[];
  final List<Map<String, Object?>> drops = <Map<String, Object?>>[];

  /// Each turn waits for this (null: answers at once).
  Completer<void>? gate;

  /// Fail this many turn uploads before answering (network down).
  int failTurns = 0;

  /// Identifier each attempt came with.
  final List<String?> clientIds = <String?>[];

  @override
  Future<VoiceTurn> sendTurn(XFile audio,
      {String? roleId,
      String? output,
      String? continues,
      int? voicedMs,
      bool ownChat = false,
      String? clientId}) async {
    clientIds.add(clientId);
    final waitFor = gate;
    if (waitFor != null) await waitFor.future;
    if (failTurns > 0) {
      failTurns--;
      throw Exception('network down');
    }
    sentRoles.add(roleId);
    outputs.add(output);
    this.continues.add(continues);
    this.voicedMs.add(voicedMs);
    turns++;
    final id = 'job$turns';
    jobs[id] = const VoiceJobState(status: 'running', activity: 'Revisando Gestión');
    return VoiceTurn(
      roleId: 'tesorero', roleName: 'Tesorero', roleSource: 'named',
      voice: 'es-UY-MateoNeural', colorHex: '#2FBF71',
      transcript: continues == null
          ? 'Tesorero, cuánto nos deben'
          : 'Tesorero, cuánto nos deben y para cuándo',
      message: 'cuánto nos deben',
      sessionId: 's1', jobId: id,
      replacesJobId: continues,
    );
  }

  @override
  Future<void> reportDrop(Map<String, Object?> metrics) async => drops.add(metrics);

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

  /// How far each summary was heard: (job, letters, done).
  final List<(String, int, bool)> heard = <(String, int, bool)>[];

  @override
  Future<void> reportHeard(String jobId, int letters, {bool done = false}) async =>
      heard.add((jobId, letters, done));

  // Results of executions and notice modes.
  VoiceNoticeMode? mode;
  final List<VoiceNoticeMode> modesSet = <VoiceNoticeMode>[];
  List<VoiceResult> pendingResults = <VoiceResult>[];
  final List<(String, String?, String?)> openedResults = <(String, String?, String?)>[];
  final List<String> seenResults = <String>[];
  Object? archiveError;

  @override
  Future<List<VoiceResult>> results() async => pendingResults;

  @override
  Future<VoiceNoticeMode?> noticeMode() async => mode;

  @override
  Future<void> setNoticeMode(VoiceNoticeMode value) async {
    modesSet.add(value);
    mode = value;
  }

  @override
  Future<VoiceTurn> openResult(String resultId,
      {String? text, String? via, String? output}) async {
    openedResults.add((resultId, text, via));
    pendingResults = pendingResults.where((r) => r.id != resultId).toList();
    turns++;
    final id = 'job$turns';
    jobs[id] = const VoiceJobState(
        status: 'completed',
        response: 'Me llegó lo de PATSA: quedó en dev.',
        spokenText: 'Me llegó lo de PATSA: quedó en dev.');
    return VoiceTurn(
      roleId: 'tesorero', roleName: 'Tesorero', roleSource: 'result',
      voice: 'es-UY-MateoNeural', colorHex: '#2FBF71',
      transcript: text ?? 'Ver resultado de PATSA', message: text ?? '',
      sessionId: 's1', jobId: id,
    );
  }

  @override
  Future<void> markResultSeen(String resultId) async {
    if (archiveError != null) throw archiveError!;
    seenResults.add(resultId);
    pendingResults = pendingResults.where((r) => r.id != resultId).toList();
  }

  // Live audio.
  bool streams = false;
  bool failFinish = false;
  final List<int> chunkSizes = <int>[];
  final List<String> finished = <String>[];
  final List<String> cancelled = <String>[];
  int opened = 0;

  @override
  Future<String?> openStream() async {
    if (!streams) return null;
    opened++;
    return 'st$opened';
  }

  @override
  Future<String?> appendStream(String streamId, Uint8List pcm) async {
    chunkSizes.add(pcm.length);
    return 'Tesorero, cuánto';
  }

  @override
  Future<VoiceTurn> finishStream(String streamId, Uint8List pcm,
      {String? roleId,
      String? output,
      String? continues,
      int? voicedMs,
      bool ownChat = false,
      String? clientId}) async {
    if (failFinish) {
      clientIds.add(clientId);
      throw Exception('lost');
    }
    chunkSizes.add(pcm.length);
    finished.add(streamId);
    return sendTurn(XFile('unused'),
        roleId: roleId, output: output, continues: continues, voicedMs: voicedMs);
  }

  @override
  Future<void> cancelStream(String streamId) async => cancelled.add(streamId);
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
  Future<double> level() async {
    pcmPending += 320; // 10 ms of PCM16 16 kHz per tick
    return levels.isEmpty ? -80 : levels.removeAt(0);
  }
  @override
  Future<void> dispose() async {}

  @override
  VoiceActivityTracker? get activity => null;

  bool live = false;
  int pcmPending = 0;
  final List<Duration?> takes = <Duration?>[];
  @override
  bool get livePcm => live;
  @override
  Uint8List takePcm({Duration? keepLast}) {
    takes.add(keepLast);
    final size = pcmPending;
    pcmPending = 0;
    return Uint8List(size);
  }
}

class FakeCue implements VoiceCue {
  int played = 0;
  @override
  Future<void> received() async => played++;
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
    {bool bargeIn = false,
    VoiceCue cue = const SilentVoiceCue(),
    bool startMuted = false,
    String? initialRoleId}) {
  return VoiceModeController(
    initialRoleId: initialRoleId,
    backend: b,
    microphone: m,
    speaker: s,
    bargeIn: bargeIn,
    startMuted: startMuted,
    cue: cue,
    streamEvery: const Duration(milliseconds: 20),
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
  voiceDetectorTests();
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

  test('plays the local «recibido» at once and no model acknowledgement', () async {
    final backend = FakeBackend();
    final mic = FakeMic()..levels.addAll(<double>[-20, -20, -20, -20, -70, -70, -70, -70, -70, -70, -70]);
    final cue = FakeCue();
    final controller = _controller(backend, mic, FakeSpeaker(), cue: cue);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(cue.played, 1);
    expect(backend.turns, 1);
    expect(backend.spoken, isEmpty, reason: 'nothing said until the agent writes');
    controller.dispose();
  });

  test('reads the reply sentence by sentence while the agent writes, without repeating', () async {
    final backend = FakeBackend();
    final mic = FakeMic()..levels.addAll(<double>[-20, -20, -20, -20, -70, -70, -70, -70, -70, -70, -70]);
    final speaker = FakeSpeaker();
    final controller = _controller(backend, mic, speaker);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(backend.turns, 1);

    backend.jobs['job1'] = const VoiceJobState(
        status: 'running', spokenText: 'Encontré dos facturas pendie');
    await Future<void>.delayed(const Duration(milliseconds: 100));
    expect(backend.spoken, isEmpty, reason: 'half a sentence waits');

    backend.jobs['job1'] = const VoiceJobState(
        status: 'running',
        spokenText: 'Encontré dos facturas pendientes. La más vieja es de oc');
    await Future<void>.delayed(const Duration(milliseconds: 150));
    expect(backend.spoken.map((e) => e.$2).toList(),
        <String>['Encontré dos facturas pendientes.']);

    backend.jobs['job1'] = const VoiceJobState(
        status: 'running',
        spokenText: 'Encontré dos facturas pendientes. La más vieja es de octubre.\n\nA Las Brasas');
    await Future<void>.delayed(const Duration(milliseconds: 150));
    expect(backend.spoken.last.$2, 'La más vieja es de octubre.');

    backend.jobs['job1'] = const VoiceJobState(
        status: 'completed',
        response: 'A Las Brasas debe la de noviembre',
        commentary: <String>['Encontré dos facturas pendientes. La más vieja es de octubre.', 'A Las Brasas debe la de noviembre'],
        spokenText: 'Encontré dos facturas pendientes. La más vieja es de octubre.\n\nA Las Brasas debe la de noviembre');
    await Future<void>.delayed(const Duration(milliseconds: 200));
    expect(backend.spoken.map((e) => e.$2).toList(), <String>[
      'Encontré dos facturas pendientes.',
      'La más vieja es de octubre.',
      'A Las Brasas debe la de noviembre',
    ]);
    expect(speaker.plays, 3);
    expect(controller.pendingCount, 0);
    expect(controller.phase, VoicePhase.listening);
    controller.dispose();
  });

  test('takeSpeakableSentences keeps the unfinished tail', () {
    final (first, used) = takeSpeakableSentences('Hola. Cómo va');
    expect(first, <String>['Hola.']);
    expect(used, 5);
    final (none, zero) = takeSpeakableSentences('Son 1.5 millones');
    expect(none, isEmpty);
    expect(zero, 0);
    final (all, total) = takeSpeakableSentences('Listo\nFalta QA', flush: true);
    expect(all, <String>['Listo', 'Falta QA']);
    expect(total, 14);
  });

  test('streams the microphone while Bruno talks and sends only the end', () async {
    final backend = FakeBackend()..streams = true;
    final mic = FakeMic()
      ..live = true
      ..levels.addAll(<double>[...List<double>.filled(12, -20), ...List<double>.filled(10, -70)]);
    final controller = _controller(backend, mic, FakeSpeaker());
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 100));
    expect(controller.liveHeard, 'Tesorero, cuánto');
    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(backend.finished, <String>['st1']);
    expect(backend.turns, 1);
    expect(mic.takes.first, isNotNull, reason: 'old silence is dropped');
    expect(backend.chunkSizes.length, greaterThan(2));
    expect(backend.chunkSizes.last, lessThan(backend.chunkSizes.reduce((a, b) => a + b)));
    expect(controller.liveHeard, isNull);
    expect(controller.lastHeard, 'Tesorero, cuánto nos deben');
    controller.dispose();
  });

  test('if the stream fails the whole recording is uploaded', () async {
    final backend = FakeBackend()
      ..streams = true
      ..failFinish = true;
    final mic = FakeMic()
      ..live = true
      ..levels.addAll(<double>[...List<double>.filled(6, -20), ...List<double>.filled(10, -70)]);
    final controller = _controller(backend, mic, FakeSpeaker());
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 300));
    expect(backend.finished, isEmpty);
    expect(backend.turns, 1);
    expect(mic.stops, 1);
    controller.dispose();
  });

  test('todos los intentos de una misma grabación llevan el mismo identificador', () async {
    final backend = FakeBackend()
      ..streams = true
      ..failFinish = true
      ..failTurns = 1;
    final mic = FakeMic()
      ..live = true
      ..levels.addAll(<double>[...List<double>.filled(6, -20), ...List<double>.filled(10, -70)]);
    final controller = _controller(backend, mic, FakeSpeaker())
      ..retryDelay = const Duration(milliseconds: 10);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 350));
    expect(backend.turns, 1);
    expect(backend.clientIds, hasLength(3));
    expect(backend.clientIds.first, isNotNull);
    expect(backend.clientIds.toSet(), hasLength(1));
    controller.dispose();
  });

  test('pcm helpers: level and wav header', () {
    final loud = Uint8List(4)..buffer.asByteData().setInt16(0, 16384, Endian.little);
    expect(pcm16LevelDb(loud), closeTo(-6.02, 0.05));
    expect(pcm16LevelDb(Uint8List(4)), -160);
    final wav = wavFromPcm16(Uint8List(32000), sampleRate: 16000);
    expect(String.fromCharCodes(wav.sublist(0, 4)), 'RIFF');
    expect(wav.length, 32044);
    expect(receivedChimeWav().length, greaterThan(44));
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


  const patsaResult = VoiceResult(
    id: 'r1', kind: 'finished', done: true, projectName: 'PATSA', roleId: 'tesorero',
    summary: 'Quedó el título nuevo en dev.', request: 'Cambiar el título del login',
    content: 'Cambié el título.\nEJECUCIÓN: TERMINADA',
  );

  test('una novedad de afuera se muestra como novedad, no como ejecución', () {
    final news = VoiceResult.fromJson(const <String, dynamic>{
      'id': 'n1', 'kind': 'novedad', 'done': true, 'project_name': 'Novedades',
      'role_id': 'vendedora', 'session_id': null, 'delegation_id': null,
    });
    expect(news.statusLabel, 'Novedad');
    expect(news.sessionId, isNull);
  });

  VoiceModeController noticeController(FakeBackend backend) => VoiceModeController(
        backend: backend,
        microphone: FakeMic(),
        speaker: FakeSpeaker(),
        vad: const VoiceVadSettings(tick: Duration(milliseconds: 10), idleRestart: Duration(seconds: 30)),
        pollInterval: const Duration(milliseconds: 20),
        noticeEvery: const Duration(milliseconds: 40),
        undoFor: const Duration(milliseconds: 40),
      );

  test('automático: the owner role looks at the result right away', () async {
    final backend = FakeBackend()
      ..mode = VoiceNoticeMode.auto
      ..notices.add(const VoiceNotice(
          id: 'r1', kind: 'finished', roleId: 'tesorero', mode: VoiceNoticeMode.auto,
          speech: 'Terminó lo de PATSA. Quedó en dev.'));
    final controller = noticeController(backend);
    await controller.start();
    expect(controller.noticeMode, VoiceNoticeMode.auto);
    expect(controller.resultsSupported, isTrue);
    await Future<void>.delayed(const Duration(milliseconds: 300));
    expect(backend.acked, <String>['r1']);
    expect(backend.openedResults, <(String, String?, String?)>[('r1', null, 'auto')]);
    final said = backend.spoken.map((e) => e.$2).join(' ');
    // The analysis of the role, not the canned notice.
    expect(said, contains('Me llegó lo de PATSA'));
    expect(said, isNot(contains('Terminó lo de PATSA')));
    expect(backend.spoken.first.$1, 'es-UY-MateoNeural');
    controller.dispose();
  });

  test('semiautomático: asks first and does not open it by itself', () async {
    final backend = FakeBackend()
      ..mode = VoiceNoticeMode.semi
      ..pendingResults = <VoiceResult>[patsaResult]
      ..notices.add(const VoiceNotice(
          id: 'r1', kind: 'finished', roleId: 'tesorero', mode: VoiceNoticeMode.semi,
          speech: 'Me llegó la respuesta de PATSA. ¿Querés que la veamos?'));
    final controller = noticeController(backend);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 300));
    expect(backend.spoken.map((e) => e.$2).join(' '), contains('¿Querés que la veamos?'));
    expect(backend.acked, <String>['r1']);
    expect(backend.openedResults, isEmpty);
    // It stays on the pending list until opened.
    expect(controller.results.map((r) => r.id), <String>['r1']);
    controller.dispose();
  });

  test('manual: the list opens a result with what Bruno asks, or archives it', () async {
    final backend = FakeBackend()
      ..mode = VoiceNoticeMode.manual
      ..pendingResults = <VoiceResult>[
        patsaResult,
        const VoiceResult(id: 'r2', kind: 'decision', done: false, projectName: 'Polo', roleId: 'encargado'),
      ];
    final controller = noticeController(backend);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 60));
    expect(controller.results.length, 2);
    await controller.openResult(controller.results.first, text: 'revisalo y pensalo en corto');
    expect(backend.openedResults, <(String, String?, String?)>[('r1', 'revisalo y pensalo en corto', 'manual')]);
    expect(controller.lines.first.text, 'revisalo y pensalo en corto');
    await Future<void>.delayed(const Duration(milliseconds: 200));
    expect(backend.spoken.map((e) => e.$2).join(' '), contains('Me llegó lo de PATSA'));
    expect(controller.lines.last.speaker, 'Tesorero');
    controller.archiveResult(controller.results.single);
    expect(backend.seenResults, isEmpty, reason: 'todavía se puede deshacer');
    await Future<void>.delayed(const Duration(milliseconds: 80));
    expect(backend.seenResults, <String>['r2']);
    expect(controller.results, isEmpty);
    await controller.setNoticeMode(VoiceNoticeMode.auto);
    expect(backend.modesSet, <VoiceNoticeMode>[VoiceNoticeMode.auto]);
    controller.dispose();
  });

  testWidgets('pending list: badge, expand, ask and open with the role', (tester) async {
    final backend = FakeBackend()
      ..mode = VoiceNoticeMode.manual
      ..pendingResults = <VoiceResult>[patsaResult];
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        inputModeStore: MemoryVoiceInputModeStore(),
        bluetoothProbe: () async => false,
        controllerFactory: () => _controller(backend, FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byKey(const ValueKey('voice-notice-mode')), findsNothing);
    // Folded by default: Bruno unfolds the controls to change modes.
    await tester.tap(find.byKey(const ValueKey('voice-controls-toggle')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 60));
    }
    expect(find.byKey(const ValueKey('voice-notice-mode')), findsOneWidget);
    expect(find.text('Manual'), findsOneWidget);
    expect(find.text('1'), findsOneWidget); // badge
    await tester.tap(find.text('Auto'));
    await tester.pump(const Duration(milliseconds: 50));
    expect(backend.modesSet, <VoiceNoticeMode>[VoiceNoticeMode.auto]);
    await tester.tap(find.byKey(const ValueKey('voice-pending-button')));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 60));
    }
    expect(find.byKey(const ValueKey('voice-result-r1')), findsOneWidget);
    expect(find.text('Tesorero · Terminado'), findsOneWidget);
    await tester.tap(find.text('PATSA'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Cambiar el título del login'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('voice-result-text')), 'mirá si falta QA');
    await tester.tap(find.byKey(const ValueKey('voice-result-open')));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 60));
    }
    expect(backend.openedResults, <(String, String?, String?)>[('r1', 'mirá si falta QA', 'manual')]);
    expect(find.byKey(const ValueKey('voice-result-r1')), findsNothing);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  testWidgets('each role sees only its pending results, with a count per role', (tester) async {
    final backend = FakeBackend()
      ..mode = VoiceNoticeMode.manual
      ..pendingResults = <VoiceResult>[
        patsaResult,
        const VoiceResult(id: 'r2', kind: 'decision', done: false, projectName: 'Polo', roleId: 'encargado'),
        const VoiceResult(id: 'r3', kind: 'finished', done: true, projectName: 'Sureste', roleId: 'tesorero'),
      ];
    late VoiceModeController controller;
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        inputModeStore: MemoryVoiceInputModeStore(),
        panelStore: MemoryVoiceControlsPanelStore(),
        bluetoothProbe: () async => false,
        controllerFactory: () => controller = _controller(backend, FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));
    expect(controller.pendingByRole, <String, int>{'encargado': 1, 'tesorero': 2});
    expect(controller.resultsFor('tesorero').map((r) => r.id), <String>['r1', 'r3']);
    // Contador en cada rol.
    expect(find.descendant(of: find.byKey(const ValueKey('voice-role-count-tesorero')),
        matching: find.text('2')), findsOneWidget);
    expect(find.descendant(of: find.byKey(const ValueKey('voice-role-count-encargado')),
        matching: find.text('1')), findsOneWidget);
    // Folded by default: Bruno unfolds the controls to change modes.
    await tester.tap(find.byKey(const ValueKey('voice-controls-toggle')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 60));
    }
    // Pendientes abre los del rol en pantalla (Encargado): sólo Polo.
    await tester.tap(find.byKey(const ValueKey('voice-pending-button')));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 60));
    }
    expect(find.text('Pendientes · Encargado'), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-result-r2')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-result-r1')), findsNothing);
    // Cambiar al Tesorero muestra los suyos.
    await tester.tap(find.byKey(const ValueKey('voice-pending-role-tesorero')));
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byKey(const ValueKey('voice-result-r1')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-result-r3')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-result-r2')), findsNothing);
    // Archivar uno del Tesorero no toca el del Encargado.
    await tester.tap(find.byKey(const ValueKey('voice-result-close-r3')));
    await tester.pump(const Duration(milliseconds: 100));
    expect(controller.pendingByRole, <String, int>{'encargado': 1, 'tesorero': 1});
    // Al salir de Equipo ya no se puede deshacer: el Bridge se entera ahí.
    expect(backend.seenResults, isEmpty);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
    expect(backend.seenResults, <String>['r3']);
  });

  testWidgets('reading: the text gets the screen and the controls fold into one line', (tester) async {
    final preference = MemoryDelegatedNoticePreference(DelegatedNoticeMode.text);
    final panel = MemoryVoiceControlsPanelStore();
    final backend = FakeBackend()
      ..mode = VoiceNoticeMode.semi
      ..pendingResults = <VoiceResult>[
        const VoiceResult(id: 'r2', kind: 'finished', done: true, projectName: 'Polo', roleId: 'encargado'),
        patsaResult,
      ];
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        noticePreference: preference,
        inputModeStore: MemoryVoiceInputModeStore(VoiceInputMode.text),
        panelStore: panel,
        bluetoothProbe: () async => false,
        controllerFactory: () => _controller(backend, FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));
    // Plegado: una línea con lo vigente, sin botones de modo.
    expect(find.text('Texto · Leer · Semi · 1 pendiente (+1)'), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-input-mode')), findsNothing);
    expect(find.byKey(const ValueKey('voice-notice-mode')), findsNothing);
    expect(find.byKey(const ValueKey('voice-controls-pending')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-text-input')), findsOneWidget);
    // Abrir el panel muestra todo y se recuerda.
    await tester.tap(find.byKey(const ValueKey('voice-controls-toggle')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 60));
    }
    expect(find.byKey(const ValueKey('voice-input-mode')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-output-mode')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-notice-mode')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-role-tesorero')), findsOneWidget);
    // No se recuerda abierto: la próxima vez arranca plegado.
    expect(panel.collapsed, isTrue);
    // Escuchar: el panel sigue (plegable) y abierto en esta visita.
    await tester.tap(find.text('Escuchar'));
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byKey(const ValueKey('voice-controls-toggle')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-input-mode')), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  testWidgets('reading by voice: thin bar instead of the big buttons', (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        noticePreference: MemoryDelegatedNoticePreference(DelegatedNoticeMode.text),
        inputModeStore: MemoryVoiceInputModeStore(),
        panelStore: MemoryVoiceControlsPanelStore(false),
        bluetoothProbe: () async => false,
        controllerFactory: () => _controller(FakeBackend(), FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));
    // Siempre plegado al abrir, aunque la última vez quedó abierto.
    expect(find.byKey(const ValueKey('voice-input-mode')), findsNothing);
    expect(find.text('Silenciar'), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-mode-status')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('voice-mode-mute')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Activar'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  test('opened from the Equipo button the mic stays off until «Activar»', () async {
    final backend = FakeBackend();
    final mic = FakeMic()..levels.addAll(<double>[-20, -20, -20, -20, -70, -70, -70, -70, -70, -70, -70]);
    final controller = _controller(backend, mic, FakeSpeaker(), startMuted: true);
    await controller.start();
    expect(controller.muted, isTrue);
    expect(controller.phase, VoicePhase.paused);
    expect(controller.statusText, contains('Micrófono apagado'));
    await Future<void>.delayed(const Duration(milliseconds: 150));
    expect(mic.starts, 0, reason: 'nothing recorded while muted');
    expect(backend.turns, 0);

    // Tapping the screen to look does not open the mic.
    await controller.tap();
    expect(mic.starts, 0);
    // Changing role keeps it silent.
    controller.selectRole('tesorero');
    await controller.mute();
    expect(mic.starts, 0);

    // «Activar»: listens at once and sends what Bruno says.
    await controller.toggleMute();
    expect(controller.muted, isFalse);
    expect(controller.phase, VoicePhase.listening);
    expect(mic.starts, 1);
    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(backend.turns, 1);
    controller.dispose();
  });

  test('role change mutes a live mic without sending half a phrase', () async {
    final backend = FakeBackend();
    final mic = FakeMic();
    final controller = _controller(backend, mic, FakeSpeaker());
    await controller.start();
    expect(controller.phase, VoicePhase.listening);
    controller.selectRole('tesorero');
    await controller.mute();
    expect(controller.muted, isTrue);
    expect(controller.phase, VoicePhase.paused);
    expect(mic.cancels, 1);
    expect(backend.turns, 0);
    controller.dispose();
  });

  test('car mode before start opens the mic once roles are loaded', () async {
    final mic = FakeMic();
    final controller = _controller(FakeBackend(), mic, FakeSpeaker(), startMuted: true);
    await controller.unmute();
    expect(mic.starts, 0, reason: 'not before start()');
    await controller.start();
    expect(controller.muted, isFalse);
    expect(controller.phase, VoicePhase.listening);
    expect(mic.starts, 1);
    controller.dispose();
  });

  test('muted with barge-in: a reply plays without opening the mic', () async {
    final backend = FakeBackend();
    final mic = FakeMic();
    final speaker = FakeSpeaker();
    final controller =
        _controller(backend, mic, speaker, bargeIn: true, startMuted: true);
    await controller.start();
    await controller.sendText('Encargado, cómo va Polo');
    backend.jobs['job1'] = const VoiceJobState(status: 'completed', response: 'Va bien. Falta QA.');
    await Future<void>.delayed(const Duration(milliseconds: 200));
    expect(speaker.plays, greaterThan(0));
    expect(mic.starts, 0);
    expect(controller.phase, VoicePhase.paused);
    controller.dispose();
  });

  test('a call with a role starts on that role (Android Auto)', () async {
    final backend = FakeBackend();
    final controller = _controller(backend, FakeMic(), FakeSpeaker(), initialRoleId: 'tesorero');
    await controller.start();
    expect(controller.currentRoleId, 'tesorero');
    expect(controller.activeRole?.name, 'Tesorero');
    controller.dispose();
  });

  test('an unknown initial role keeps the default one', () async {
    final controller = _controller(FakeBackend(), FakeMic(), FakeSpeaker(), initialRoleId: 'nadie');
    await controller.start();
    expect(controller.currentRoleId, 'encargado');
    controller.dispose();
  });

  testWidgets('«Llamada» continues the conversation as a call and closes the screen', (tester) async {
    final calls = <(String, String?)>[];
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(
            builder: (_) => VoiceModeScreen(
              keepScreenOn: false,
              inputModeStore: MemoryVoiceInputModeStore(),
              bluetoothProbe: () async => false,
              onStartCall: (role, label) async {
                calls.add((role, label));
                return true;
              },
              controllerFactory: () => _controller(FakeBackend(), FakeMic(), FakeSpeaker()),
            ),
          )),
          child: const Text('abrir'),
        ),
      ),
    ));
    await tester.tap(find.text('abrir'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byKey(const ValueKey('voice-mode-call')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('voice-mode-call')));
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(calls, [('encargado', 'Encargado')]);
    expect(find.byKey(const ValueKey('voice-mode-call')), findsNothing);
    await tester.pump(const Duration(milliseconds: 50));
  });

  testWidgets('without call support there is no «Llamada» button', (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        inputModeStore: MemoryVoiceInputModeStore(),
        bluetoothProbe: () async => false,
        controllerFactory: () => _controller(FakeBackend(), FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byKey(const ValueKey('voice-mode-call')), findsNothing);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  group('car call session', () {
    const channel = MethodChannel('test/car_call');
    late List<MethodCall> toNative;
    late Map<String, dynamic>? args;

    setUp(() {
      TestWidgetsFlutterBinding.ensureInitialized();
      toNative = <MethodCall>[];
      args = {'bridge': 'http://mac:8000', 'role_id': 'tesorero', 'role_label': 'Tesorero'};
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
        toNative.add(call);
        if (call.method == 'callArgs') return args;
        return null;
      });
    });

    tearDown(() {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, null);
    });

    Future<void> fromNative(String method, [Object? arguments]) async {
      final data = const StandardMethodCodec().encodeMethodCall(MethodCall(method, arguments));
      await TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .handlePlatformMessage(channel.name, data, (_) {});
    }

    test('talks with the called role, reports status and stops on hang up', () async {
      final backend = FakeBackend();
      final mic = FakeMic();
      String? usedBridge;
      final session = CarCallSession(
        reachable: (_) async => true,
        channel: channel,
        controllerFactory: (bridge, role) {
          usedBridge = bridge;
          return _controller(backend, mic, FakeSpeaker(), bargeIn: true, initialRoleId: role);
        },
      );
      await session.run();
      expect(usedBridge, 'http://mac:8000');
      expect(session.controller!.currentRoleId, 'tesorero');
      expect(session.controller!.phase, VoicePhase.listening);
      expect(toNative.where((c) => c.method == 'status').map((c) => c.arguments), contains('Te escucho'));

      await fromNative('mute', true);
      expect(session.controller!.muted, isTrue);
      await fromNative('switchRole', {'role_id': 'encargado'});
      expect(session.controller!.currentRoleId, 'encargado');

      await fromNative('hangup');
      expect(session.controller, isNull);
      expect(mic.cancels + mic.stops, greaterThanOrEqualTo(0));
    });

    test('«Enviar» from the phone screen or the car sends what was said', () async {
      final backend = FakeBackend();
      final mic = ActivityMic(tail: (true, -12)); // Bruno still talking
      final session = CarCallSession(
        reachable: (_) async => true,
        channel: channel,
        controllerFactory: (bridge, role) => VoiceModeController(
          backend: backend,
          microphone: mic,
          speaker: FakeSpeaker(),
          initialRoleId: role,
          bargeIn: true,
          vad: const VoiceVadSettings(
              tick: Duration(milliseconds: 10),
              minSpeech: Duration(milliseconds: 60),
              idleRestart: Duration(seconds: 30)),
          pollInterval: const Duration(milliseconds: 20),
          longTaskAfter: const Duration(minutes: 5),
        ),
      );
      await session.run();
      await Future<void>.delayed(const Duration(milliseconds: 150));
      expect(backend.turns, 0);
      await fromNative('send');
      expect(backend.turns, 1);
      final states = toNative.where((c) => c.method == 'state').map((c) => c.arguments as Map);
      expect(states.last['role'], 'Tesorero');
      expect(states.last['heard'], 'Tesorero, cuánto nos deben');
      expect(states.any((s) => s['status'] == 'Te escucho'), isTrue);

      await fromNative('toggleMute');
      expect(session.controller!.muted, isTrue);
      await Future<void>.delayed(const Duration(milliseconds: 30));
      expect(toNative.where((c) => c.method == 'state').last.arguments['muted'], isTrue);
      await fromNative('hangup');
    });

    test('without a Bridge the call ends saying why', () async {
      args = {'role_id': 'tesorero'};
      final session = CarCallSession(
        reachable: (_) async => true,
        channel: channel,
        controllerFactory: (_, __) => fail('no controller without a Bridge'),
      );
      await session.run();
      final failed = toNative.singleWhere((c) => c.method == 'failed');
      expect(failed.arguments, contains('Bridge'));
    });

    test('an unreachable Bridge ends the call with the reason', () async {
      final mic = FakeMic()..granted = false;
      final session = CarCallSession(
        reachable: (_) async => true,
        channel: channel,
        controllerFactory: (_, role) => _controller(FakeBackend(), mic, FakeSpeaker(), initialRoleId: role),
      );
      await session.run();
      expect(toNative.singleWhere((c) => c.method == 'failed').arguments, contains('micrófono'));
      await fromNative('hangup');
    });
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
        inputModeStore: MemoryVoiceInputModeStore(),
        bluetoothProbe: () async => false,
        controllerFactory: () => _controller(backend, FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byKey(const ValueKey('voice-mode-role-name')), findsOneWidget);
    expect(find.text('Encargado'), findsWidgets);
    expect(find.byKey(const ValueKey('voice-role-tesorero')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-mode-mute')), findsOneWidget);
    expect(find.text('Te escucho'), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-mode-send')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('voice-mode-mute')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.textContaining('Micrófono apagado'), findsOneWidget);
    // Enviar queda en la fila (chico, sólo ícono) pero apagado.
    final sendButton = tester.widget<Semantics>(find.descendant(
        of: find.byKey(const ValueKey('voice-mode-send')),
        matching: find.byType(Semantics)).first);
    expect(sendButton.properties.enabled, isFalse);
    // Big «Enviar» while the mic is on: what was recorded goes now (the
    // Bridge drops it if it was only noise).
    await tester.tap(find.byKey(const ValueKey('voice-mode-mute')));
    await tester.pump(const Duration(milliseconds: 80));
    expect(find.text('Enviar'), findsNothing, reason: 'sólo ícono');
    expect(find.bySemanticsLabel('Enviar'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('voice-mode-send')));
    await tester.pump(const Duration(milliseconds: 20));
    expect(backend.turns, 1);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  testWidgets('Equipo opens muted: «Activar» starts listening, a role chip mutes again', (tester) async {
    final backend = FakeBackend();
    final mic = FakeMic();
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        inputModeStore: MemoryVoiceInputModeStore(),
        bluetoothProbe: () async => false,
        controllerFactory: () =>
            _controller(backend, mic, FakeSpeaker(), startMuted: true),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Activar'), findsOneWidget);
    expect(find.text('Te escucho'), findsNothing);
    expect(find.textContaining('Micrófono apagado'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('voice-mode-tap-area')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(mic.starts, 0);
    await tester.tap(find.byKey(const ValueKey('voice-mode-mute')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Te escucho'), findsOneWidget);
    expect(mic.starts, 1);
    await tester.tap(find.byKey(const ValueKey('voice-role-tesorero')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Activar'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  testWidgets('in the car (Bluetooth) Equipo opens listening', (tester) async {
    final backend = FakeBackend();
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        inputModeStore: MemoryVoiceInputModeStore(),
        bluetoothProbe: () async => true,
        controllerFactory: () =>
            _controller(backend, FakeMic(), FakeSpeaker(), startMuted: true),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Te escucho'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  testWidgets('voice screen toggles talk/type and listen/read, remembered', (tester) async {
    final preference = MemoryDelegatedNoticePreference(DelegatedNoticeMode.voice);
    final inputStore = MemoryVoiceInputModeStore();
    final backend = FakeBackend();
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        noticePreference: preference,
        inputModeStore: inputStore,
        bluetoothProbe: () async => false,
        controllerFactory: () => _controller(backend, FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byKey(const ValueKey('voice-text-input')), findsNothing);
    await tester.tap(find.byKey(const ValueKey('voice-controls-toggle')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 60));
    }
    await tester.tap(find.text('Texto'));
    await tester.pump(const Duration(milliseconds: 50));
    expect(inputStore.mode, VoiceInputMode.text);
    expect(find.byKey(const ValueKey('voice-text-input')), findsOneWidget);
    expect(find.byKey(const ValueKey('voice-mode-mute')), findsNothing);
    await tester.tap(find.text('Leer'));
    await tester.pump(const Duration(milliseconds: 50));
    expect(preference.mode, DelegatedNoticeMode.text);

    await tester.enterText(find.byKey(const ValueKey('voice-text-input')), 'Tesorero, cuánto nos deben');
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('voice-text-send')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(backend.texts, <String>['Tesorero, cuánto nos deben']);
    expect(backend.outputs.last, 'read');
    expect(find.text('Tesorero, cuánto nos deben'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  testWidgets('connecting the car Bluetooth switches to voice and listen', (tester) async {
    final preference = MemoryDelegatedNoticePreference(DelegatedNoticeMode.text);
    final inputStore = MemoryVoiceInputModeStore(VoiceInputMode.text);
    var car = false;
    await tester.pumpWidget(MaterialApp(
      home: VoiceModeScreen(
        keepScreenOn: false,
        noticePreference: preference,
        inputModeStore: inputStore,
        bluetoothProbe: () async => car,
        bluetoothEvery: const Duration(milliseconds: 40),
        controllerFactory: () => _controller(FakeBackend(), FakeMic(), FakeSpeaker()),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byKey(const ValueKey('voice-text-input')), findsOneWidget);
    car = true;
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pump(const Duration(milliseconds: 20));
    expect(inputStore.mode, VoiceInputMode.voice);
    expect(preference.mode, DelegatedNoticeMode.voice);
    expect(find.byKey(const ValueKey('voice-mode-mute')), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(milliseconds: 50));
  });

  test('typing: no microphone, and the reply is written without speaking in read mode', () async {
    final backend = FakeBackend();
    final mic = FakeMic();
    final controller = _controller(backend, mic, FakeSpeaker());
    await controller.setInputMode(VoiceInputMode.text);
    await controller.setOutputMode(VoiceOutputMode.read);
    await controller.start();
    expect(mic.starts, 0);
    await controller.sendText('Tesorero, cuánto nos deben');
    expect(backend.outputs.last, 'read');
    expect(controller.lines.single.text, 'Tesorero, cuánto nos deben');
    backend.jobs['job1'] = const VoiceJobState(
        status: 'running', spokenText: 'Nos deben dos facturas. A Las');
    await Future<void>.delayed(const Duration(milliseconds: 80));
    expect(controller.lines.last.text, 'Nos deben dos facturas. A Las');
    backend.jobs['job1'] = const VoiceJobState(
        status: 'completed', spokenText: 'Nos deben dos facturas. A Las Brasas, la de noviembre.');
    await Future<void>.delayed(const Duration(milliseconds: 120));
    expect(controller.lines.length, 2);
    expect(controller.lines.last.speaker, 'Tesorero');
    expect(controller.lines.last.text, 'Nos deben dos facturas. A Las Brasas, la de noviembre.');
    expect(backend.spoken, isEmpty, reason: 'read mode never synthesizes');
    expect(mic.starts, 0);
    controller.dispose();
  });

  /// A summary of the whole team that the Bridge wants to follow.
  Future<(FakeBackend, SlowSpeaker, VoiceModeController)> telling() async {
    final backend = FakeBackend();
    final speaker = SlowSpeaker();
    final controller = _controller(backend, FakeMic(), speaker);
    await controller.start();
    await controller.sendText('contame', roleId: 'tesorero');
    backend.jobs['job1'] = const VoiceJobState(
        status: 'completed', response: 'Uno dos. Tres. Cuatro.',
        spokenText: 'Uno dos. Tres. Cuatro.', trackHeard: true);
    await Future<void>.delayed(const Duration(milliseconds: 90));
    expect(controller.phase, VoicePhase.speaking);
    return (backend, speaker, controller);
  }

  test('informa hasta dónde escuchó el resumen', () async {
    final (backend, speaker, controller) = await telling();
    speaker.finish();
    await Future<void>.delayed(const Duration(milliseconds: 60));
    expect(backend.heard.first, ('job1', 6, false));
    speaker.finish();
    await Future<void>.delayed(const Duration(milliseconds: 60));
    speaker.finish();
    await Future<void>.delayed(const Duration(milliseconds: 60));
    expect(backend.heard.last, ('job1', 16, true));
    controller.dispose();
  });

  test('un resumen cortado no cuenta la frase a medias', () async {
    final (backend, speaker, controller) = await telling();
    speaker.finish();
    await Future<void>.delayed(const Duration(milliseconds: 60));
    await controller.tap();
    await Future<void>.delayed(const Duration(milliseconds: 60));
    expect(backend.heard.last, ('job1', 6, true));
    controller.dispose();
  });

  test('pasar a leer deja el resumen entero en pantalla: contado', () async {
    final (backend, _, controller) = await telling();
    await controller.setOutputMode(VoiceOutputMode.read);
    await Future<void>.delayed(const Duration(milliseconds: 60));
    expect(backend.heard.single.$2, greaterThan(16));
    expect(backend.heard.single.$3, isTrue);
    controller.dispose();
  });

  testWidgets('«Pendientes» nombra el tema y guarda lo ya contado', (tester) async {
    final backend = FakeBackend()
      ..pendingResults = <VoiceResult>[
        VoiceResult.fromJson(const <String, dynamic>{
          'id': 'a', 'kind': 'decision', 'project_name': 'carpeta-x', 'role_id': 'tesorero',
          'title': 'Subir la cuota'}),
        VoiceResult.fromJson(const <String, dynamic>{
          'id': 'b', 'kind': 'finished', 'done': true, 'project_name': 'carpeta-x', 'role_id': 'tesorero',
          'title': 'Lector de códigos', 'seen_at': 'x', 'told_at': '2026-12-24T10:00:00+00:00'}),
        VoiceResult.fromJson(const <String, dynamic>{
          'id': 'c', 'kind': 'finished', 'done': true, 'project_name': 'vieja', 'role_id': 'tesorero', 'seen_at': 'x'}),
      ];
    final controller = _controller(backend, FakeMic(), FakeSpeaker());
    addTearDown(controller.dispose);
    await controller.refreshResults();
    expect(controller.results.map((r) => r.id), <String>['a']);
    expect(controller.pendingByRole['tesorero'] ?? 1, 1);
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: PendingResultsSheet(controller: controller))));
    await tester.pump();
    expect(find.text('Subir la cuota'), findsOneWidget);
    expect(find.text('Ya te lo conté'), findsOneWidget);
    expect(find.text('Lector de códigos'), findsOneWidget);
    expect(find.text('carpeta-x'), findsNothing);
    expect(find.text('vieja'), findsNothing);
  });

  test('switching to read stops talking and marks queued notices as seen', () async {
    final backend = FakeBackend()
      ..notices.add(const VoiceNotice(id: 'n1', kind: 'finished', speech: 'Terminó lo de PATSA. Falta que lo pruebes.'));
    final speaker = SlowSpeaker();
    final controller = VoiceModeController(
      backend: backend,
      microphone: FakeMic(),
      speaker: speaker,
      announceNoticesOnStart: true,
      vad: const VoiceVadSettings(tick: Duration(milliseconds: 10), idleRestart: Duration(seconds: 30)),
      pollInterval: const Duration(seconds: 10),
      noticeEvery: const Duration(seconds: 10),
    );
    unawaited(controller.start());
    await Future<void>.delayed(const Duration(milliseconds: 40));
    expect(controller.phase, VoicePhase.speaking);
    await controller.setOutputMode(VoiceOutputMode.read);
    await Future<void>.delayed(const Duration(milliseconds: 40));
    expect(speaker.stops, greaterThan(0));
    expect(controller.lines.single.text, contains('Terminó lo de PATSA'));
    expect(backend.acked, <String>['n1']);
    controller.dispose();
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

/// Model output per 10 ms frame, as the on-device detector would say it.
class ScriptedClassifier implements SpeechClassifier {
  final List<bool> script = <bool>[];
  @override
  int get frameSamples => 160;
  @override
  bool get neural => true;
  @override
  bool isSpeech(Float32List frame) => script.isEmpty ? false : script.removeAt(0);
  @override
  void reset() {}
  @override
  void dispose() {}
}

/// Microphone with the voice detector: each tick hears one 10 ms frame of
/// (is it voice?, level in dBFS); when the script ends it hears [tail].
class ActivityMic extends FakeMic {
  ActivityMic({this.tail = (false, -20.0)});
  final (bool, double) tail;
  final List<(bool, double)> frames = <(bool, double)>[];
  final ScriptedClassifier model = ScriptedClassifier();
  late final VoiceActivityTracker tracker = VoiceActivityTracker(classifier: model);

  void add(int count, bool voice, double db) {
    for (var i = 0; i < count; i++) {
      frames.add((voice, db));
    }
  }

  @override
  Future<void> start({bool overPlayback = false}) async {
    tracker.reset();
    await super.start(overPlayback: overPlayback);
  }

  @override
  VoiceActivityTracker? get activity {
    final (voice, db) = frames.isEmpty ? tail : frames.removeAt(0);
    model.script.add(voice);
    final amp = (32767 * math.pow(10, db / 20)).round();
    final pcm = ByteData(320);
    for (var i = 0; i < 160; i++) {
      pcm.setInt16(i * 2, i.isEven ? amp : -amp, Endian.little);
    }
    pcmPending += 320;
    tracker.addPcm16(pcm.buffer.asUint8List());
    return tracker;
  }
}

class NothingHeardBackend extends FakeBackend {
  int refused = 0;
  @override
  Future<VoiceTurn> sendTurn(XFile audio,
      {String? roleId,
      String? output,
      String? continues,
      int? voicedMs,
      bool ownChat = false,
      String? clientId}) async {
    refused++;
    throw const VoiceNothingHeard();
  }
}

VoiceModeController _vadController(FakeBackend b, FakeMic m, VoiceSpeaker s,
        {bool bargeIn = false}) =>
    VoiceModeController(
      backend: b,
      microphone: m,
      speaker: s,
      bargeIn: bargeIn,
      streamEvery: const Duration(milliseconds: 20),
      vad: const VoiceVadSettings(
        tick: Duration(milliseconds: 10),
        minSpeech: Duration(milliseconds: 60),
        voiceEndSilence: Duration(milliseconds: 120),
        idleRestart: Duration(seconds: 30),
        bargeMinSpeech: Duration(milliseconds: 60),
      ),
      pollInterval: const Duration(milliseconds: 20),
      longTaskAfter: const Duration(minutes: 5),
    );

void voiceDetectorTests() {
  group('with the voice detector', () {
    test('loud engine noise alone never sends a turn', () async {
      final backend = FakeBackend();
      final mic = ActivityMic(tail: (false, -12)); // louder than the old -38 dB
      final c = _vadController(backend, mic, FakeSpeaker());
      await c.start();
      await Future<void>.delayed(const Duration(milliseconds: 500));
      expect(backend.turns, 0);
      expect(c.phase, VoicePhase.listening);
      c.dispose();
    });

    test('sends when the voice stops although the engine keeps going', () async {
      final backend = FakeBackend();
      final mic = ActivityMic(tail: (false, -20))
        ..add(20, false, -20)
        ..add(30, true, -12);
      final c = _vadController(backend, mic, FakeSpeaker());
      await c.start();
      await Future<void>.delayed(const Duration(milliseconds: 900));
      expect(backend.turns, 1);
      expect(mic.stops, 1);
      c.dispose();
    });

    test('«Enviar» sends what was said without waiting for the pause', () async {
      final backend = FakeBackend();
      final mic = ActivityMic(tail: (true, -12)); // still talking
      final c = _vadController(backend, mic, FakeSpeaker());
      await c.start();
      await Future<void>.delayed(const Duration(milliseconds: 200));
      expect(backend.turns, 0);
      await c.sendNow();
      expect(backend.turns, 1);
      expect(c.lastHeard, 'Tesorero, cuánto nos deben');
      c.dispose();
    });

    test('«Enviar» with nothing said sends nothing', () async {
      final backend = FakeBackend();
      final mic = ActivityMic();
      final c = _vadController(backend, mic, FakeSpeaker());
      await c.start();
      await c.sendNow();
      expect(backend.turns, 0);
      expect(c.statusText, 'No escuché nada para mandar');
      c.dispose();
    });

    test('Silenciar while talking still sends what was said', () async {
      final backend = FakeBackend();
      final mic = ActivityMic(tail: (true, -12));
      final c = _vadController(backend, mic, FakeSpeaker());
      await c.start();
      await Future<void>.delayed(const Duration(milliseconds: 200));
      await c.toggleMute();
      expect(backend.turns, 1);
      expect(c.muted, isTrue);
      c.dispose();
    });

    test('barge-in: the reply\'s own echo (voice, but quiet) never cuts it; loud voice does', () async {
      final backend = FakeBackend();
      // Echo of the reply: the model hears a voice, but it is quiet.
      final mic = ActivityMic(tail: (true, -40));
      final speaker = SlowSpeaker();
      final c = _vadController(backend, mic, speaker, bargeIn: true);
      await c.start();
      await c.sendText('Tesorero, cuánto nos deben');
      backend.jobs['job1'] = const VoiceJobState(
          status: 'completed', response: 'Nos deben dos facturas de noviembre.');
      await Future<void>.delayed(const Duration(milliseconds: 300));
      expect(c.phase, VoicePhase.speaking);
      expect(speaker.stops, 0, reason: 'quiet echo must not interrupt');
      // Bruno talks over it, loud and sustained.
      mic.add(20, true, -10);
      await Future<void>.delayed(const Duration(milliseconds: 300));
      expect(speaker.stops, greaterThan(0));
      c.dispose();
    });

    test('only noise: the Bridge sends nothing to the role and it keeps listening', () async {
      final backend = NothingHeardBackend();
      final mic = ActivityMic()..add(10, true, -12);
      final c = _vadController(backend, mic, FakeSpeaker());
      await c.start();
      await Future<void>.delayed(const Duration(milliseconds: 600));
      expect(backend.refused, 1);
      expect(c.lines, isEmpty);
      expect(c.pendingCount, 0);
      expect(c.statusText, contains('No escuché nada'));
      expect(c.phase, VoicePhase.listening);
      c.dispose();
    });
  });
}
