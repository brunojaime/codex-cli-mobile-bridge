// «A veces no me escucha», botones de respuesta en la Llamada y salida de
// audio de Equipo (1.0.0+213).
import 'dart:async';

import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/car_call.dart';
import 'package:codex_mobile_frontend/src/services/voice_audio_output.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'voice_mode_controller_test.dart'
    show FakeBackend, FakeMic, FakeSpeaker;

/// Counts every PCM byte recorded until the turn is closed.
class CountingMic extends FakeMic {
  int produced = 0;
  final List<int> producedAtStop = <int>[];

  @override
  Future<double> level() async {
    produced += 320;
    return super.level();
  }

  @override
  Future<XFile?> stop() async {
    producedAtStop.add(produced);
    produced = 0;
    return super.stop();
  }
}

VoiceModeController controllerFor(FakeBackend b, FakeMic m,
        {VoiceSpeaker? speaker}) =>
    VoiceModeController(
      backend: b,
      microphone: m,
      speaker: speaker ?? FakeSpeaker(),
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
    )..retryDelay = const Duration(milliseconds: 10);

List<double> speech(int ticks) => List<double>.filled(ticks, -20);
List<double> silence(int ticks) => List<double>.filled(ticks, -70);

void main() {
  test('the start of the phrase (before the voice was confirmed) reaches the Bridge', () async {
    final backend = FakeBackend()..streams = true;
    final mic = CountingMic()
      ..live = true
      ..levels.addAll(<double>[...speech(12), ...silence(10)]);
    final controller = controllerFor(backend, mic);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 400));
    expect(backend.finished, <String>['st1']);
    final sent = backend.chunkSizes.reduce((a, b) => a + b);
    // Antes se tiraba lo grabado hasta confirmar la voz («último que…»).
    expect(sent, mic.producedAtStop.first);
    controller.dispose();
  });

  test('the microphone listens again right after the beep, while the turn is sent', () async {
    final backend = FakeBackend()..gate = Completer<void>();
    final mic = FakeMic()..levels.addAll(<double>[...speech(4), ...silence(8)]);
    final controller = controllerFor(backend, mic);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 200));
    expect(mic.stops, 1);
    expect(backend.turns, 0, reason: 'the Bridge has not answered yet');
    expect(mic.starts, 2, reason: 'already recording what comes next');
    backend.gate!.complete();
    await Future<void>.delayed(const Duration(milliseconds: 50));
    expect(backend.turns, 1);
    controller.dispose();
  });

  test('a sentence cut at a pause goes as one turn with what follows', () async {
    final backend = FakeBackend();
    final mic = FakeMic()
      ..levels.addAll(<double>[
        ...speech(4), ...silence(8), // «Lo último que…» (pausa: bip)
        ...speech(4), ...silence(8), // «…quería saber» enseguida
      ]);
    final controller = controllerFor(backend, mic);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 500));
    expect(backend.continues, <String?>[null, 'job1']);
    expect(controller.pendingCount, 1, reason: 'the first reply no longer goes');
    final said = controller.lines.where((l) => l.fromBruno).map((l) => l.text).toList();
    expect(said, <String>['Tesorero, cuánto nos deben y para cuándo']);
    // The first job finishing later is ignored.
    backend.jobs['job1'] = const VoiceJobState(status: 'cancelled');
    backend.jobs['job2'] = const VoiceJobState(status: 'completed', response: 'Nos deben dos.');
    await Future<void>.delayed(const Duration(milliseconds: 200));
    expect(backend.spoken.map((s) => s.$2), <String>['Nos deben dos.']);
    controller.dispose();
  });

  test('after hearing the reply, talking again is a new turn (not a continuation)', () async {
    final backend = FakeBackend()
      ..jobs['job1'] = const VoiceJobState(status: 'completed', response: 'Listo.');
    final mic = FakeMic()
      ..levels.addAll(<double>[...speech(4), ...silence(40), ...speech(4), ...silence(10)]);
    final controller = controllerFor(backend, mic);
    // sendTurn sets job1 to running; make it complete right after.
    unawaited(controller.start());
    await Future<void>.delayed(const Duration(milliseconds: 160));
    backend.jobs['job1'] = const VoiceJobState(status: 'completed', response: 'Listo.');
    await Future<void>.delayed(const Duration(milliseconds: 600));
    expect(backend.spoken.map((s) => s.$2), contains('Listo.'));
    expect(backend.continues, <String?>[null, null]);
    controller.dispose();
  });

  test('a turn that fails to upload is retried once, then reported (metrics only)', () async {
    final backend = FakeBackend()..failTurns = 1;
    final mic = FakeMic()..levels.addAll(<double>[...speech(4), ...silence(8)]);
    final controller = controllerFor(backend, mic);
    await controller.start();
    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(backend.turns, 1, reason: 'the retry got through');
    expect(backend.drops, isEmpty);
    controller.dispose();

    final down = FakeBackend()..failTurns = 2;
    final mic2 = FakeMic()..levels.addAll(<double>[...speech(4), ...silence(8)]);
    final lost = controllerFor(down, mic2)..dropMode = 'call';
    await lost.start();
    await Future<void>.delayed(const Duration(milliseconds: 250));
    expect(down.turns, 0);
    expect(lost.statusText, 'No te entendí, repetilo');
    expect(down.drops.single['reason'], 'lost_network');
    expect(down.drops.single['mode'], 'call');
    expect(down.drops.single.keys,
        everyElement(isIn(<String>['reason', 'recorded_ms', 'voiced_ms', 'level_db', 'noise_floor_db', 'mode'])));
    lost.dispose();
  });

  group('quick answers in the call', () {
    const channel = MethodChannel('test/car_call_options');
    late List<MethodCall> toNative;

    setUp(() {
      TestWidgetsFlutterBinding.ensureInitialized();
      toNative = <MethodCall>[];
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
        toNative.add(call);
        if (call.method == 'callArgs') {
          return {'bridge': 'http://mac:8000', 'role_id': 'tesorero', 'role_label': 'Tesorero'};
        }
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

    test('the role\'s options go to the call screens and tapping one says it', () async {
      final backend = FakeBackend();
      final mic = FakeMic()..levels.addAll(<double>[...speech(4), ...silence(8)]);
      final session = CarCallSession(
        reachable: (_) async => true,
        channel: channel,
        controllerFactory: (bridge, role) => controllerFor(backend, mic),
      );
      await session.run();
      await Future<void>.delayed(const Duration(milliseconds: 200));
      expect(backend.turns, 1);
      backend.jobs['job1'] = const VoiceJobState(
        status: 'completed',
        response: '¿Lo mando?',
        options: <String>['Sí, mandalo', 'Todavía no'],
      );
      await Future<void>.delayed(const Duration(milliseconds: 200));
      final states = toNative.where((c) => c.method == 'state').map((c) => c.arguments as Map);
      expect(states.last['options'], 'Sí, mandalo\nTodavía no');
      // Never read aloud: only the reply.
      expect(backend.spoken.map((s) => s.$2).join(' '), isNot(contains('opciones')));
      expect(backend.spoken.map((s) => s.$2).join(' '), isNot(contains('Todavía no')));

      await fromNative('option', 'Sí, mandalo');
      expect(backend.texts, <String>['Sí, mandalo']);
      await Future<void>.delayed(const Duration(milliseconds: 50));
      final after = toNative.where((c) => c.method == 'state').last.arguments as Map;
      expect(after['options'], '', reason: 'answered: the buttons go');
      // An option that is not offered is ignored.
      await fromNative('option', 'Otra cosa');
      expect(backend.texts, <String>['Sí, mandalo']);
      await fromNative('hangup');
    });
  });

  group('Equipo audio output', () {
    Future<void> open(WidgetTester tester, MemoryVoiceAudioRouter router) async {
      await tester.pumpWidget(MaterialApp(
        home: VoiceModeScreen(
          keepScreenOn: false,
          inputModeStore: MemoryVoiceInputModeStore(),
          bluetoothProbe: () async => router.bluetooth,
          bluetoothEvery: const Duration(milliseconds: 100),
          audioRouter: router,
          controllerFactory: () => controllerFor(FakeBackend(), FakeMic()),
        ),
      ));
      await tester.pump(const Duration(milliseconds: 100));
    }

    testWidgets('loudspeaker by default (never the earpiece) and the choice is kept', (tester) async {
      final router = MemoryVoiceAudioRouter();
      await open(tester, router);
      expect(router.applied.first, VoiceAudioOutput.speaker);
      expect(find.byKey(const ValueKey('voice-output-speaker')), findsOneWidget);
      expect(find.byKey(const ValueKey('voice-output-earpiece')), findsOneWidget);
      expect(find.byKey(const ValueKey('voice-output-bluetooth')), findsNothing);
      await tester.tap(find.byKey(const ValueKey('voice-output-earpiece')));
      await tester.pump(const Duration(milliseconds: 50));
      expect(router.choice, VoiceAudioOutput.earpiece);
      expect(router.applied.last, VoiceAudioOutput.earpiece);
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(milliseconds: 50));
      expect(router.releases, 1, reason: 'closing Equipo gives the route back');
    });

    testWidgets('Bluetooth shows only when connected and is the default then', (tester) async {
      final router = MemoryVoiceAudioRouter(bluetooth: true, choice: VoiceAudioOutput.speaker);
      await open(tester, router);
      expect(find.byKey(const ValueKey('voice-output-bluetooth')), findsOneWidget);
      // Bruno had picked the loudspeaker: it is kept.
      expect(router.applied.first, VoiceAudioOutput.speaker);
      // Disconnecting while on Bluetooth falls back to the loudspeaker.
      await tester.tap(find.byKey(const ValueKey('voice-output-bluetooth')));
      await tester.pump(const Duration(milliseconds: 50));
      expect(router.applied.last, VoiceAudioOutput.bluetooth);
      router.bluetooth = false;
      await tester.pump(const Duration(milliseconds: 150));
      await tester.pump(const Duration(milliseconds: 50));
      expect(router.applied.last, VoiceAudioOutput.speaker);
      expect(find.byKey(const ValueKey('voice-output-bluetooth')), findsNothing);
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(milliseconds: 50));
    });

    test('default output rule', () {
      expect(defaultVoiceOutput(bluetooth: false), VoiceAudioOutput.speaker);
      expect(defaultVoiceOutput(bluetooth: true), VoiceAudioOutput.bluetooth);
      expect(defaultVoiceOutput(bluetooth: false, remembered: VoiceAudioOutput.bluetooth),
          VoiceAudioOutput.speaker);
      expect(defaultVoiceOutput(bluetooth: true, remembered: VoiceAudioOutput.earpiece),
          VoiceAudioOutput.earpiece);
    });
  });
}
