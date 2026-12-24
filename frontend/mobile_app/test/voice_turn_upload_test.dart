import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_adapters.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  final wav = XFile.fromData(
      wavFromPcm16(Uint8List(3200), sampleRate: 16000),
      name: 'voice-turn.wav',
      mimeType: 'audio/wav');

  test('the recorded turn goes up as a named file (not a text field)', () async {
    late String body;
    final client = MockClient((request) async {
      body = latin1.decode(request.bodyBytes);
      return http.Response(
          jsonEncode(<String, Object?>{
            'role_id': 'encargado',
            'role_name': 'Encargado',
            'role_source': 'default',
            'voice': 'v',
            'color_hex': '#4F8DFD',
            'transcript': 'hola',
            'message': 'hola',
            'session_id': 's',
            'job_id': 'j',
          }),
          202);
    });
    final api = ApiClient(baseUrl: 'http://bridge', client: client);
    await api.sendVoiceTurn(wav);
    expect(body, contains('name="audio"; filename="voice-turn.wav"'));
  });

  testWidgets('un Bridge colgado no deja el turno en «Mandando…» para siempre',
      (tester) async {
    final client = MockClient((_) => Completer<http.Response>().future);
    final backend = ApiVoiceBackend(ApiClient(baseUrl: 'http://bridge', client: client));
    final gaveUp = <String>[];
    void watch(String what, Future<Object?> Function() call) =>
        unawaited(call().then<void>((_) {}, onError: (_) => gaveUp.add(what)));
    watch('abrir', backend.openStream);
    watch('subir', () => backend.appendStream('s', Uint8List(2)));
    watch('terminar', () => backend.finishStream('s', Uint8List(2)));
    watch('grabación', () => backend.sendTurn(wav));
    await tester.pump(const Duration(milliseconds: 10));
    await tester.pump(const Duration(minutes: 4));
    expect(gaveUp, unorderedEquals(['abrir', 'subir', 'terminar', 'grabación']));
  });

  test('«only noise» from the Bridge becomes nothing heard', () async {
    final client = MockClient(
        (_) async => http.Response('{"detail":"no_speech"}', 422));
    final backend = ApiVoiceBackend(ApiClient(baseUrl: 'http://bridge', client: client));
    expect(backend.sendTurn(wav), throwsA(isA<VoiceNothingHeard>()));
    expect(backend.finishStream('s', Uint8List(2)), throwsA(isA<VoiceNothingHeard>()));
  });
}
