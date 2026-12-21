import 'dart:math' as math;
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show visibleForTesting;

/// Says whether one short frame of audio is a human voice.
///
/// The real one is Silero VAD (a small neural network) running on the phone:
/// it tells voice from engine, wind or room noise, which a volume threshold
/// cannot. [EnergySpeechClassifier] is the fallback when the model cannot run.
abstract class SpeechClassifier {
  /// Samples (16 kHz mono) per frame given to [isSpeech].
  int get frameSamples;

  /// Whether the model itself tells voice from noise. Without it the tracker
  /// asks for a bigger margin over the noise floor.
  bool get neural;

  bool isSpeech(Float32List frame);
  void reset();
  void dispose();
}

/// No model: every frame "could be voice"; the adaptive noise floor of
/// [VoiceActivityTracker] decides (loud and above the steady background).
class EnergySpeechClassifier implements SpeechClassifier {
  const EnergySpeechClassifier({this.frameSamples = 512});

  @override
  final int frameSamples;

  @override
  bool get neural => false;

  @override
  bool isSpeech(Float32List frame) => true;

  @override
  void reset() {}

  @override
  void dispose() {}
}

/// Voice activity of the current recording, frame by frame (32 ms).
///
/// A frame counts as voice when the classifier says so AND it is clearly
/// above the background noise, whose level is learned while nobody talks
/// (falls fast, rises slowly): steady engine or ambient noise becomes the floor
/// and never counts as voice, and it cannot keep the end of speech from
/// coming either.
class VoiceActivityTracker {
  VoiceActivityTracker({
    SpeechClassifier? classifier,
    this.sampleRate = 16000,
    double? marginDb,
    this.floorRisePerSecondDb = 3,
    this.initialFloorDb = -70,
    this.bridgeGap = const Duration(milliseconds: 160),
  })  : classifier = classifier ?? const EnergySpeechClassifier(),
        marginDb = marginDb ?? ((classifier?.neural ?? false) ? 1.5 : 12),
        continueMarginDb = (classifier?.neural ?? false) ? 1 : 6;

  final SpeechClassifier classifier;
  final int sampleRate;

  /// How far above the noise floor a frame must be to start a run of voice.
  final double marginDb;

  /// Inside a run (voice over loud engine noise is only a little above it);
  /// back at the floor the voice is over even if the model lingers.
  final double continueMarginDb;
  final double floorRisePerSecondDb;
  final double initialFloorDb;

  /// Short pauses inside a word do not break a run of voice.
  final Duration bridgeGap;

  /// Lowest background level considered (a real microphone never goes below).
  static const double minFloorDb = -90;

  /// What the model said about the last frame (before the noise-floor gate).
  @visibleForTesting
  bool lastModelSpeech = false;

  final List<int> _carry = <int>[];
  late double _floorDb = initialFloorDb;
  bool _floorKnown = false;
  int _frames = 0;
  int _voicedFrames = 0;
  int _runFrames = 0;
  int _gapFrames = 0;
  int _sinceVoiceFrames = 0;
  final List<bool> _recent = <bool>[];
  int _recentVoiced = 0;
  double _levelDb = -160;
  double _peakDb = -160;

  Duration get frameDuration =>
      Duration(microseconds: classifier.frameSamples * 1000000 ~/ sampleRate);

  Duration _frames2d(int n) => frameDuration * n;

  /// Audio analysed since [reset].
  Duration get heard => _frames2d(_frames);

  /// Total voice since [reset].
  Duration get voiced => _frames2d(_voicedFrames);

  /// Current run of voice (short gaps bridged), zero when not talking.
  Duration get voiceRun => _frames2d(_runFrames);

  /// Voice within the last second (choppy voice over loud noise counts).
  Duration get recentVoice => _frames2d(_recentVoiced);

  /// Time since the last voice frame (everything when there was none).
  Duration get sinceVoice => _frames2d(_sinceVoiceFrames);

  /// The last frame was voice.
  bool get talking => _sinceVoiceFrames == 0 && _voicedFrames > 0;

  /// RMS level of the last frame and peak of the last frame, in dBFS.
  double get levelDb => _levelDb;
  double get peakDb => _peakDb;

  /// Learned background level in dBFS.
  double get noiseFloorDb => _floorDb;

  /// New utterance: the learned noise floor is kept (same place, same noise),
  /// the counters and the model state start over.
  void reset({bool keepFloor = true}) {
    _carry.clear();
    _frames = 0;
    _voicedFrames = 0;
    _runFrames = 0;
    _gapFrames = 0;
    _sinceVoiceFrames = 0;
    _recent.clear();
    _recentVoiced = 0;
    _levelDb = -160;
    _peakDb = -160;
    if (!keepFloor) {
      _floorDb = initialFloorDb;
      _floorKnown = false;
    }
    classifier.reset();
  }

  /// Feed PCM16 little-endian mono audio as it arrives.
  void addPcm16(Uint8List bytes) {
    final data = ByteData.sublistView(bytes);
    for (var i = 0; i + 1 < bytes.length; i += 2) {
      _carry.add(data.getInt16(i, Endian.little));
      if (_carry.length == classifier.frameSamples) {
        _frame(_carry);
        _carry.clear();
      }
    }
  }

  void _frame(List<int> samples) {
    final frame = Float32List(samples.length);
    var sum = 0.0;
    var peak = 0;
    for (var i = 0; i < samples.length; i++) {
      final v = samples[i];
      frame[i] = v / 32768.0;
      sum += v * v;
      final a = v.abs();
      if (a > peak) peak = a;
    }
    final rms = math.sqrt(sum / samples.length);
    _levelDb = rms <= 0 ? -160 : 20 * math.log(rms / 32768) / math.ln10;
    _peakDb = peak <= 0 ? -160 : 20 * math.log(peak / 32768) / math.ln10;
    _frames++;

    // The model keeps its own state: every frame goes through it.
    final model = classifier.isSpeech(frame);
    if (!_floorKnown) {
      // First frame: start the floor from what we hear (not from speech).
      _floorDb = model && classifier.neural
          ? math.min(_levelDb, initialFloorDb + 30)
          : _levelDb;
      _floorKnown = true;
    }
    lastModelSpeech = model;
    // A run of voice must start clearly above the background; once started
    // a smaller margin keeps it (speech over loud engine noise is only a few
    // dB above it), and back at the background it ends.
    final voice = model &&
        _levelDb > _floorDb + (_runFrames > 0 ? continueMarginDb : marginDb);
    // The background is learned from what is not voice: for the model, any
    // frame it does not hear as speech.
    final background = classifier.neural ? !model : !voice;
    // Digital silence (muted mic, gaps) says nothing about the background.
    if (_levelDb >= minFloorDb) {
      final seconds = frameDuration.inMicroseconds / 1e6;
      if (background && _levelDb < _floorDb) {
        _floorDb += (_levelDb - _floorDb) * 0.3; // follow quieter noise fast
      } else if (background || !classifier.neural) {
        // Louder background: rise slowly (without the model also while
        // "voice", so a noise that got louder cannot hold the turn open).
        final rate = background ? floorRisePerSecondDb : floorRisePerSecondDb / 2;
        _floorDb = math.min(_levelDb, _floorDb + rate * seconds);
      }
    }
    _recent.add(voice);
    if (voice) _recentVoiced++;
    if (_frames2d(_recent.length) > const Duration(seconds: 1)) {
      if (_recent.removeAt(0)) _recentVoiced--;
    }
    if (voice) {
      _voicedFrames++;
      _runFrames += 1 + _gapFrames;
      _gapFrames = 0;
      _sinceVoiceFrames = 0;
    } else {
      _sinceVoiceFrames++;
      if (_runFrames > 0) {
        _gapFrames++;
        if (_frames2d(_gapFrames) > bridgeGap) {
          _runFrames = 0;
          _gapFrames = 0;
        }
      }
    }
  }

  void dispose() => classifier.dispose();
}

/// Phrases speech recognition makes up from silence or noise («Gracias.»,
/// «Suscríbete al canal»…). A turn that is only one of these is not sent.
bool isLikelyNoiseTranscript(String text) {
  final key = normalizeTranscriptKey(text);
  if (key.isEmpty) return true;
  return noiseTranscripts.contains(key);
}

String normalizeTranscriptKey(String text) {
  const from = 'áàäâéèëêíìïîóòöôúùüûñç';
  const to = 'aaaaeeeeiiiioooouuuunc';
  final lower = text.toLowerCase();
  final buffer = StringBuffer();
  for (final rune in lower.runes) {
    final ch = String.fromCharCode(rune);
    final i = from.indexOf(ch);
    buffer.write(i >= 0 ? to[i] : ch);
  }
  return buffer
      .toString()
      .replaceAll(RegExp(r'[^a-z0-9]+'), ' ')
      .trim()
      .replaceAll(RegExp(r'\s+'), ' ');
}

/// Kept in sync with the Bridge (backend voice_speech_guard.py).
const Set<String> noiseTranscripts = <String>{
  'gracias',
  'muchas gracias',
  'gracias gracias',
  'gracias por ver',
  'gracias por ver el video',
  'gracias por mirar',
  'gracias por su atencion',
  'suscribete',
  'suscribete al canal',
  'suscribanse',
  'suscribete y dale like',
  'no olvides suscribirte',
  'dale like y suscribete',
  'subtitulos realizados por la comunidad de amara org',
  'subtitulos por la comunidad de amara org',
  'subtitulado por la comunidad de amara org',
  'amara org',
  'musica',
  'musica de fondo',
  'aplausos',
  'risas',
  'silencio',
  'chau',
  'adios',
  'hasta la proxima',
  'nos vemos',
  'nos vemos en el proximo video',
  'thank you',
  'thanks for watching',
  'thank you for watching',
  'you',
  'bye',
  'music',
  'amen',
  'mm',
  'mmm',
  'eh',
  'ah',
  'oh',
  'um',
  'uh',
};
