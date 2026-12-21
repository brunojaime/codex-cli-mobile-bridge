import 'voice_activity.dart';
import 'silero_speech_classifier_stub.dart'
    if (dart.library.ffi) 'silero_speech_classifier_io.dart' as impl;

/// Asset with the Silero VAD model (ONNX, ~640 KB, MIT license).
const String sileroVadAsset = 'assets/vad/silero_vad.onnx';

/// The on-device neural voice detector, or null where it cannot run (web,
/// missing native library): callers fall back to [EnergySpeechClassifier].
Future<SpeechClassifier?> loadSileroSpeechClassifier() =>
    impl.loadSileroSpeechClassifier(sileroVadAsset);
