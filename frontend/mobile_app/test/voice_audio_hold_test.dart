// Altavoz estable en Equipo: la salida elegida se sostiene mientras suena la
// respuesta y el grabador no se queda mudo cuando la app habla.
import 'dart:async';
import 'dart:io';

import 'package:audioplayers/audioplayers.dart';
import 'package:codex_mobile_frontend/src/services/voice_audio_output.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_adapters.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:record/record.dart';

class FakePlayer extends Fake implements AudioPlayer {
  FakePlayer(this.log);
  final List<String> log;
  final _complete = StreamController<void>.broadcast();
  bool _playing = false;

  /// Ends the phrase once it is really sounding: on a slow machine a fixed wait
  /// could end it before it started, and the test hung.
  Future<void> finish() async {
    while (!_playing || !_complete.hasListener) {
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    _playing = false;
    _complete.add(null);
  }

  @override
  Stream<void> get onPlayerComplete => _complete.stream;
  @override
  Future<void> setAudioContext(AudioContext ctx) async {}
  @override
  Future<void> play(Source source,
      {double? volume,
      double? balance,
      AudioContext? ctx,
      Duration? position,
      PlayerMode? mode}) async {
    log.add('play');
    _playing = true;
  }

  @override
  Future<void> stop() async => log.add('stop');
  @override
  Future<void> dispose() async {}
}

class FakeHold implements VoiceOutputHold {
  FakeHold(this.log);
  final List<String> log;
  Completer<void>? gate;
  @override
  Future<void> hold() async {
    log.add('hold');
    await gate?.future;
  }

  @override
  Future<void> release() async => log.add('release');
}

class FakeRecorder extends Fake implements AudioRecorder {
  RecordConfig? config;
  @override
  Future<Stream<Uint8List>> startStream(RecordConfig config) async {
    this.config = config;
    return const Stream<Uint8List>.empty();
  }
}

Future<void> settle() => Future<void>.delayed(const Duration(milliseconds: 60));

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory temp;
  setUp(() {
    temp = Directory.systemTemp.createTempSync('voice_hold');
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/path_provider'),
            (_) async => temp.path);
  });
  tearDown(() => temp.deleteSync(recursive: true));

  test('the output is held before each phrase and let go only after the last',
      () async {
    final log = <String>[];
    final player = FakePlayer(log);
    final speaker = AudioPlayerVoiceSpeaker(player: player, hold: FakeHold(log));
    for (var i = 0; i < 2; i++) {
      final playing = speaker.play(<int>[1, 2, 3]);
      await player.finish();
      await playing;
    }
    expect(log, <String>['hold', 'play', 'hold', 'play'],
        reason: 'between phrases it is not released');
    await Future<void>.delayed(
        AudioPlayerVoiceSpeaker.holdAfter + const Duration(milliseconds: 200));
    expect(log.last, 'release');
    expect(log.where((e) => e == 'release'), hasLength(1));
    await speaker.dispose();
  });

  test('interrupted while the route is being recovered: it never sounds',
      () async {
    final log = <String>[];
    final hold = FakeHold(log)..gate = Completer<void>();
    final speaker = AudioPlayerVoiceSpeaker(player: FakePlayer(log), hold: hold);
    final playing = speaker.play(<int>[1]);
    await settle();
    await speaker.stop();
    hold.gate!.complete();
    await playing;
    expect(log, isNot(contains('play')));
    await speaker.dispose();
    expect(log.last, 'release', reason: 'closing Equipo lets it go at once');
  });

  test('Android: hold and release reach the native route; the call does not use them',
      () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    final calls = <String>[];
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('codex_mobile_frontend/audio_focus'),
            (call) async {
      calls.add(call.method);
      return null;
    });
    final log = <String>[];
    for (final car in <bool>[false, true]) {
      final player = FakePlayer(log);
      final speaker = AudioPlayerVoiceSpeaker(
          player: player, equipoAudio: !car, callAudio: car);
      final playing = speaker.play(<int>[1]);
      await player.finish();
      await playing;
      await speaker.dispose();
      expect(calls, <String>['holdAudioOutput', 'unholdAudioOutput'],
          reason: car ? 'the call adds nothing' : 'Equipo');
    }
  });

  test('the recorder does not ask for focus: our own reply would pause it',
      () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    for (final call in <bool>[false, true]) {
      final recorder = FakeRecorder();
      final mic = RecordVoiceMicrophone(
          recorder: recorder, callMode: call, loadClassifier: () async => null);
      await mic.start(overPlayback: true);
      expect(recorder.config!.audioInterruption,
          call ? AudioInterruptionMode.pause : AudioInterruptionMode.none,
          reason: call ? 'the call stays as it was' : 'Equipo');
    }
  });
}
