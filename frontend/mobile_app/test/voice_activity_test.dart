// Voice detector on real audio: synthetic Spanish speech over engine and room
// noise (test/fixtures/voice_vad, made by tool/make_vad_fixtures.py).
@TestOn('vm')
library;

import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:codex_mobile_frontend/src/services/silero_speech_classifier_io.dart';
import 'package:codex_mobile_frontend/src/services/voice_activity.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:flutter_test/flutter_test.dart';

const _fixtures = 'test/fixtures/voice_vad';
const _chunk = 3200; // 100 ms of PCM16 at 16 kHz, like the recorder stream.
const _vad = VoiceVadSettings();

Uint8List _pcm(String name) {
  final bytes = File('$_fixtures/$name.wav').readAsBytesSync();
  // Python's wave module writes a plain 44-byte header.
  return Uint8List.sublistView(bytes, 44);
}

Map<String, double> _truth(String name) =>
    (jsonDecode(File('$_fixtures/$name.json').readAsStringSync()) as Map)
        .map((k, v) => MapEntry(k as String, (v as num).toDouble()));

/// Where the native sherpa-onnx library of this desktop lives (pub cache).
String? _sherpaLibraryDir() {
  final config = jsonDecode(
      File('.dart_tool/package_config.json').readAsStringSync()) as Map;
  final platform = Platform.isMacOS ? 'macos' : (Platform.isLinux ? 'linux' : null);
  if (platform == null) return null;
  for (final pkg in config['packages'] as List) {
    if (pkg['name'] != 'sherpa_onnx_$platform') continue;
    var root = Uri.parse(pkg['rootUri'] as String);
    if (!root.isAbsolute) {
      root = Uri.file('${Directory.current.path}/.dart_tool/').resolveUri(root);
    }
    final dir = root.toFilePath();
    if (Platform.isMacOS) return '$dir/macos';
    final arch = Platform.version.contains('arm64') ||
            Platform.version.contains('aarch64')
        ? 'aarch64'
        : 'x64';
    return '$dir/linux/$arch';
  }
  return null;
}

class _Run {
  double? start;
  double? end;
}

/// Feeds a recording as the phone would and applies the controller's rules.
_Run _simulate(VoiceActivityTracker tracker, Uint8List pcm) {
  final run = _Run();
  tracker.reset(keepFloor: false);
  for (var i = 0; i < pcm.length; i += _chunk) {
    final end = i + _chunk > pcm.length ? pcm.length : i + _chunk;
    tracker.addPcm16(Uint8List.sublistView(pcm, i, end));
    final t = end / 32000;
    if (run.start == null && voiceTurnStarted(tracker, _vad)) run.start = t;
    if (run.start != null && run.end == null && voiceTurnEnded(tracker, _vad)) {
      run.end = t;
      break;
    }
  }
  return run;
}

void main() {
  final libraryDir = _sherpaLibraryDir();
  SileroSpeechClassifier? silero;
  try {
    if (libraryDir != null) {
      silero = sileroFromFiles(
          libraryDir: libraryDir, modelPath: 'assets/vad/silero_vad.onnx');
    }
  } catch (error) {
    // ignore: avoid_print
    print('sherpa-onnx native library not loadable here: $error');
  }

  group('Silero voice detector (on-device model)', () {
    VoiceActivityTracker tracker() =>
        VoiceActivityTracker(classifier: silero);

    for (final noise in <String>['silence', 'engine', 'ambient']) {
      test('$noise alone never starts a turn', () {
        final run = _simulate(tracker(), _pcm(noise));
        expect(run.start, isNull, reason: '$noise counted as voice');
      });
    }

    for (final name in <String>[
      'speech_silence',
      'speech_engine',
      'speech_ambient',
    ]) {
      test('$name: starts with the voice and ends < 1 s after it stops', () {
        final truth = _truth(name);
        final run = _simulate(tracker(), _pcm(name));
        expect(run.start, isNotNull, reason: 'voice not detected');
        expect(run.start!, greaterThan(truth['speech_start']! - 0.05));
        // Over loud engine noise (only ~4 dB below the voice, no noise
        // suppression in the file) the first syllables may be missed; the
        // turn keeps the 1.5 s before the detection, so nothing is lost.
        expect(run.start!, lessThan(truth['speech_start']! + 1.2));
        expect(run.end, isNotNull,
            reason: 'turn never ended: the noise kept it open');
        final delay = run.end! - truth['speech_end']!;
        // ignore: avoid_print
        print('$name: turn ended ${delay.toStringAsFixed(2)} s after the voice');
        expect(delay, lessThan(1.0));
        // Not cut in the middle of the phrase (a short final syllable may
        // already be under the model's threshold).
        expect(delay, greaterThan(-0.6));
      });
    }
  }, skip: silero == null ? 'sherpa-onnx native library not available' : false);

  group('fallback without the model (adaptive noise floor)', () {
    test('steady engine and room noise do not start a turn', () {
      for (final noise in <String>['silence', 'engine', 'ambient']) {
        final run = _simulate(VoiceActivityTracker(), _pcm(noise));
        expect(run.start, isNull, reason: noise);
      }
    });

    test('voice over silence starts and ends', () {
      final truth = _truth('speech_silence');
      final run = _simulate(VoiceActivityTracker(), _pcm('speech_silence'));
      expect(run.start, isNotNull);
      expect(run.end, isNotNull);
      expect(run.end! - truth['speech_end']!, lessThan(1.0));
    });
  });

  test('the old volume threshold never ends a turn over engine noise', () {
    // Documents the bug Bruno hit in the call: peak level per 100 ms chunk
    // over -38 dBFS counted as voice, and engine noise always is.
    final pcm = _pcm('speech_engine');
    var quiet = 0;
    for (var i = 0; i + _chunk <= pcm.length; i += _chunk) {
      final data = ByteData.sublistView(pcm, i, i + _chunk);
      var peak = 0;
      for (var j = 0; j < _chunk; j += 2) {
        final v = data.getInt16(j, Endian.little).abs();
        if (v > peak) peak = v;
      }
      final db = peak == 0 ? -160 : 20 * math.log(peak / 32768) / math.ln10;
      if (db <= -38) quiet++;
    }
    expect(quiet, 0);
  });

  test('noise transcripts made up by speech recognition', () {
    for (final text in <String>[
      'Gracias.',
      '¡Gracias!',
      ' gracias por ver el video ',
      '¡Suscríbete al canal!',
      'Subtítulos realizados por la comunidad de Amara.org',
      '...',
      'Thank you.',
    ]) {
      expect(isLikelyNoiseTranscript(text), isTrue, reason: text);
    }
    for (final text in <String>[
      'Gracias, ahora mandale el presupuesto a Mariano.',
      'Sí, mandalo',
      'Listo',
    ]) {
      expect(isLikelyNoiseTranscript(text), isFalse, reason: text);
    }
  });
}

