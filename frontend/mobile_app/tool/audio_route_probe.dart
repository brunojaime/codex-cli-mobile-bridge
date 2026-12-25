// Equipo con reproductor, micrófono y ruteo REALES y un Bridge simulado, para
// medir en un Android por dónde sale el audio. No va en la app publicada.
//   flutter build apk --debug --flavor dev -t tool/audio_route_probe.dart
// Lo maneja tool/audio_route_probe.py (pasos por HTTP y `dumpsys audio`).
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/voice_activity.dart';
import 'package:codex_mobile_frontend/src/services/voice_audio_output.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_adapters.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';

const _host = String.fromEnvironment('PROBE_HOST',
    defaultValue: 'http://10.0.2.2:8931');

void _log(String text) => debugPrint('PROBE $text');

/// The real recorder; only «Bruno is talking» is scripted (no real voice in
/// the emulator).
class ProbeMic implements VoiceMicrophone {
  final RecordVoiceMicrophone real = RecordVoiceMicrophone();
  DateTime _until = DateTime(2000);
  void talk(Duration d) => _until = DateTime.now().add(d);

  @override
  Future<bool> hasPermission() => real.hasPermission();
  @override
  Future<void> start({bool overPlayback = false}) {
    _log('mic.start over=$overPlayback');
    return real.start(overPlayback: overPlayback);
  }

  @override
  Future<XFile?> stop() {
    _log('mic.stop');
    return real.stop();
  }

  @override
  Future<void> cancel() {
    _log('mic.cancel');
    return real.cancel();
  }

  @override
  Future<double> level() async {
    // Whether the recorder keeps delivering audio (barge-in needs it).
    final all = real.takePcm().length;
    _fresh += all;
    if (++_ticks % 10 == 0) {
      _log('mic bytes/s=$_fresh');
      _fresh = 0;
    }
    return DateTime.now().isBefore(_until) ? -10 : -70;
  }

  int _fresh = 0, _ticks = 0;
  @override
  Future<void> dispose() => real.dispose();
  @override
  bool get livePcm => real.livePcm;
  @override
  Uint8List takePcm({Duration? keepLast}) => real.takePcm(keepLast: keepLast);
  @override
  VoiceActivityTracker? get activity => null;
}

class ProbeSpeaker implements VoiceSpeaker {
  final AudioPlayerVoiceSpeaker real = AudioPlayerVoiceSpeaker(equipoAudio: true);
  @override
  Future<void> play(List<int> bytes) async {
    _log('speaker.play');
    await real.play(bytes);
    _log('speaker.done');
  }

  @override
  Future<void> stop() => real.stop();
  @override
  Future<void> dispose() => real.dispose();
}

class ProbeBackend extends VoiceBackend {
  Duration think = const Duration(seconds: 3);
  int sentences = 6;
  int clip = 3;
  int _n = 0;
  final Map<String, DateTime> _ready = <String, DateTime>{};

  @override
  Future<List<VoiceRole>> roles() async => const <VoiceRole>[
        VoiceRole(
            id: 'encargado',
            name: 'Encargado',
            voice: 'v',
            colorHex: '#4F8DFD',
            summary: '',
            isDefault: true),
      ];

  @override
  Future<VoiceTurn> sendTurn(XFile audio,
      {String? roleId,
      String? output,
      String? continues,
      int? voicedMs,
      bool ownChat = false,
      String? clientId}) async {
    final id = 'job${++_n}';
    _ready[id] = DateTime.now().add(think);
    _log('turn $id');
    return VoiceTurn(
        roleId: 'encargado',
        roleName: 'Encargado',
        roleSource: 'default',
        voice: 'v',
        colorHex: '#4F8DFD',
        transcript: 'Pregunta $_n',
        message: 'Pregunta $_n',
        sessionId: 's',
        jobId: id,
        replacesJobId: continues);
  }

  @override
  Future<VoiceTurn> sendText(String text,
          {String? roleId, String? output, bool ownChat = false}) =>
      sendTurn(XFile('unused'));

  @override
  Future<VoiceJobState> job(String jobId) async =>
      DateTime.now().isBefore(_ready[jobId]!)
          ? const VoiceJobState(status: 'running')
          : VoiceJobState(
              status: 'completed',
              response: List<String>.generate(
                  sentences,
                  (i) => 'Esta es la frase número ${i + 1} de una respuesta '
                      'larga para comprobar que el audio sale siempre igual.').join(' '));

  /// A modulated tone: loud enough to hear, no network.
  @override
  Future<List<int>> speech(String text, {required String voice}) async {
    const rate = 22050;
    final pcm = ByteData(rate * clip * 2);
    for (var i = 0; i < rate * clip; i++) {
      final v = math.sin(2 * math.pi * 330 * i / rate) *
          (0.3 + 0.2 * math.sin(2 * math.pi * 3 * i / rate));
      pcm.setInt16(i * 2, (v * 32767).round(), Endian.little);
    }
    return wavFromPcm16(pcm.buffer.asUint8List(), sampleRate: rate);
  }

  @override
  Future<VoiceNotice?> nextNotice() async => null;
  @override
  Future<void> ackNotice(String noticeId) async {}
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const MaterialApp(home: ProbeHome()));
}

class ProbeHome extends StatefulWidget {
  const ProbeHome({super.key});
  @override
  State<ProbeHome> createState() => _ProbeHomeState();
}

class _ProbeHomeState extends State<ProbeHome> {
  ProbeMic? _mic;
  ProbeBackend? _backend;
  VoiceModeController? _controller;
  final _http = HttpClient();

  @override
  void initState() {
    super.initState();
    unawaited(_loop());
  }

  Future<void> _loop() async {
    while (true) {
      await Future<void>.delayed(const Duration(milliseconds: 200));
      try {
        final request = await _http.getUrl(Uri.parse('$_host/next'));
        final response = await request.close();
        final body = await response.transform(utf8.decoder).join();
        if (body.isEmpty) continue;
        _log('command $body');
        await _run(jsonDecode(body) as Map<String, dynamic>);
      } catch (error) {
        _log('error $error');
      }
    }
  }

  Future<void> _run(Map<String, dynamic> c) async {
    final navigator = Navigator.of(context);
    switch (c['do']) {
      case 'open':
        const router = AndroidVoiceAudioRouter();
        await router.writeChoice(
            VoiceAudioOutput.values.byName(c['output'] as String));
        await const SharedPrefsVoiceInputModeStore().write(
            c['text'] == true ? VoiceInputMode.text : VoiceInputMode.voice);
        _mic = ProbeMic();
        _backend = ProbeBackend();
        unawaited(navigator.push(MaterialPageRoute<void>(
          builder: (_) => VoiceModeScreen(
            forceListen: true,
            controllerFactory: () => _controller = VoiceModeController(
              backend: _backend!,
              microphone: _mic!,
              speaker: ProbeSpeaker(),
              cue: ChimeVoiceCue(equipoAudio: true),
              startMuted: false,
              bargeIn: true,
            ),
          ),
        )));
      case 'talk':
        _backend!
          ..think = Duration(milliseconds: c['think'] as int? ?? 3000)
          ..clip = c['clip'] as int? ?? 3
          ..sentences = c['sentences'] as int? ?? 6;
        _mic!.talk(const Duration(milliseconds: 1200));
      case 'write':
        _backend!
          ..think = Duration(milliseconds: c['think'] as int? ?? 3000)
          ..clip = c['clip'] as int? ?? 3
          ..sentences = c['sentences'] as int? ?? 6;
        await _controller!.sendText('Pregunta escrita');
      case 'close':
        navigator.pop();
    }
  }

  @override
  Widget build(BuildContext context) =>
      const Scaffold(body: Center(child: Text('Prueba de salida de audio')));
}
