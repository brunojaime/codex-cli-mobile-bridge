import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';
import 'package:sherpa_onnx/sherpa_onnx.dart' as sherpa;

import 'voice_activity.dart';

bool _bindingsReady = false;
String? _modelPath;

/// Loads the native library once per isolate (the call has its own engine)
/// and copies the model out of the bundle, where sherpa-onnx can open it.
Future<SpeechClassifier?> loadSileroSpeechClassifier(String asset) async {
  try {
    if (!_bindingsReady) {
      sherpa.initBindings();
      _bindingsReady = true;
    }
    _modelPath ??= await _extract(asset);
    return SileroSpeechClassifier(_modelPath!);
  } catch (error) {
    debugPrint('Silero VAD unavailable, using the noise floor only: $error');
    return null;
  }
}

Future<String> _extract(String asset) async {
  final data = await rootBundle.load(asset);
  final dir = await getApplicationSupportDirectory();
  final file = File('${dir.path}${Platform.pathSeparator}silero_vad.onnx');
  final bytes = data.buffer.asUint8List(data.offsetInBytes, data.lengthInBytes);
  if (!await file.exists() || await file.length() != bytes.length) {
    await file.writeAsBytes(bytes, flush: true);
  }
  return file.path;
}

/// Silero VAD through sherpa-onnx, one 32 ms window at a time.
///
/// sherpa-onnx keeps a small hysteresis of its own (speech starts after
/// [minSpeech] above the threshold, ends after [minSilence] below it); the
/// pauses that end a turn are decided by the caller.
class SileroSpeechClassifier implements SpeechClassifier {
  SileroSpeechClassifier(
    String modelPath, {
    double threshold = 0.5,
    double minSpeech = 0.064,
    double minSilence = 0.096,
  }) : _vad = sherpa.VoiceActivityDetector(
          config: sherpa.VadModelConfig(
            sileroVad: sherpa.SileroVadModelConfig(
              model: modelPath,
              threshold: threshold,
              minSpeechDuration: minSpeech,
              minSilenceDuration: minSilence,
              windowSize: 512,
              // Never force-split long speech (that raises the threshold).
              maxSpeechDuration: 600,
            ),
            sampleRate: 16000,
            numThreads: 1,
            debug: false,
          ),
          bufferSizeInSeconds: 30,
        );

  final sherpa.VoiceActivityDetector _vad;
  bool _disposed = false;

  @override
  int get frameSamples => 512;

  @override
  bool get neural => true;

  @override
  bool isSpeech(Float32List frame) {
    if (_disposed) return false;
    _vad.acceptWaveform(frame);
    final detected = _vad.isDetected();
    // Finished segments are not used: drop them so memory stays flat.
    while (!_vad.isEmpty()) {
      _vad.pop();
    }
    return detected;
  }

  @override
  void reset() {
    if (!_disposed) _vad.reset();
  }

  @override
  void dispose() {
    if (_disposed) return;
    _disposed = true;
    _vad.free();
  }
}

/// For tests on the desktop: the model file and native library from disk.
@visibleForTesting
SileroSpeechClassifier sileroFromFiles(
    {required String libraryDir, required String modelPath}) {
  if (!_bindingsReady) {
    sherpa.initBindings(libraryDir);
    _bindingsReady = true;
  }
  return SileroSpeechClassifier(modelPath);
}
