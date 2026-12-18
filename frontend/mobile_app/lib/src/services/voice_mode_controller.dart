import 'dart:async';

import 'package:cross_file/cross_file.dart';
import 'package:flutter/foundation.dart';

import '../models/voice_mode.dart';
import 'reply_speech_player.dart' show sanitizeTextForSpeech;

/// What the voice screen is doing right now.
enum VoicePhase { starting, listening, sending, thinking, speaking, paused, error }

/// Microphone access the controller needs: record to a file and report level.
abstract class VoiceMicrophone {
  Future<bool> hasPermission();
  Future<void> start();
  Future<XFile?> stop();
  Future<void> cancel();

  /// Current input level in dBFS (about -160 silence … 0 loud).
  Future<double> level();
  Future<void> dispose();
}

/// Server calls used by the voice mode.
abstract class VoiceBackend {
  Future<List<VoiceRole>> roles();
  Future<VoiceTurn> sendTurn(XFile audio, {String? roleId});

  /// Returns (status, response, latestActivity) for a job.
  Future<VoiceJobState> job(String jobId);
  Future<List<int>> speech(String text, {required String voice});
}

class VoiceJobState {
  const VoiceJobState({required this.status, this.response, this.activity, this.error});

  final String status;
  final String? response;
  final String? activity;
  final String? error;

  bool get isTerminal =>
      status == 'completed' || status == 'failed' || status == 'cancelled';
}

/// Plays one audio clip and completes when it ends (or is stopped).
abstract class VoiceSpeaker {
  Future<void> play(List<int> mp3Bytes);
  Future<void> stop();
  Future<void> dispose();
}

class VoiceVadSettings {
  const VoiceVadSettings({
    this.tick = const Duration(milliseconds: 100),
    this.speechThresholdDb = -38,
    this.minSpeech = const Duration(milliseconds: 300),
    this.endSilence = const Duration(milliseconds: 1300),
    this.maxUtterance = const Duration(seconds: 90),
    this.idleRestart = const Duration(seconds: 45),
  });

  final Duration tick;
  final double speechThresholdDb;
  final Duration minSpeech;
  final Duration endSilence;
  final Duration maxUtterance;
  final Duration idleRestart;
}

class _PendingReply {
  _PendingReply(this.turn, this.sentAt);

  final VoiceTurn turn;
  final DateTime sentAt;
  bool announcedLong = false;
}

class VoiceModeController extends ChangeNotifier {
  VoiceModeController({
    required VoiceBackend backend,
    required VoiceMicrophone microphone,
    required VoiceSpeaker speaker,
    this.vad = const VoiceVadSettings(),
    this.pollInterval = const Duration(milliseconds: 1500),
    this.longTaskAfter = const Duration(seconds: 25),
  })  : _backend = backend,
        _microphone = microphone,
        _speaker = speaker;

  final VoiceBackend _backend;
  final VoiceMicrophone _microphone;
  final VoiceSpeaker _speaker;
  final VoiceVadSettings vad;
  final Duration pollInterval;
  final Duration longTaskAfter;

  VoicePhase phase = VoicePhase.starting;
  List<VoiceRole> roles = const <VoiceRole>[];
  VoiceRole? activeRole;
  String? selectedRoleId;
  String? lastHeard;
  String? lastReply;
  String? statusText;
  double inputLevel = 0; // 0..1 for the orb animation
  bool muted = false;

  final List<_PendingReply> _pending = <_PendingReply>[];
  final List<_PendingReply> _readyToSpeak = <_PendingReply>[];
  final Map<String, List<VoiceJobState>> _results = <String, List<VoiceJobState>>{};
  Timer? _vadTimer;
  Timer? _pollTimer;
  bool _recording = false;
  bool _speechDetected = false;
  Duration _speechTime = Duration.zero;
  Duration _silenceTime = Duration.zero;
  Duration _recordTime = Duration.zero;
  bool _disposed = false;
  bool _speaking = false;
  bool _interrupted = false;
  bool _polling = false;

  int get pendingCount => _pending.length;

  Future<void> start() async {
    try {
      roles = await _backend.roles();
      activeRole = roles.firstWhere((r) => r.isDefault, orElse: () => roles.first);
    } catch (_) {
      _fail('No pude conectar con el Bridge.');
      return;
    }
    if (!await _microphone.hasPermission()) {
      _fail('Necesito permiso de micrófono.');
      return;
    }
    _pollTimer = Timer.periodic(pollInterval, (_) => unawaited(_pollJobs()));
    await _listen();
  }

  void selectRole(String? roleId) {
    selectedRoleId = roleId;
    if (roleId != null) {
      activeRole = roles.firstWhere((r) => r.id == roleId, orElse: () => activeRole!);
    }
    _notify();
  }

  Future<void> toggleMute() async {
    muted = !muted;
    if (muted) {
      await _stopListening(discard: true);
      phase = VoicePhase.paused;
      statusText = 'Micrófono apagado';
      _notify();
    } else {
      await _listen();
    }
  }

  /// Tap anywhere: stop talking and listen; or resume when paused.
  Future<void> tap() async {
    if (_speaking) {
      _interrupted = true;
      _readyToSpeak.clear();
      await _speaker.stop();
      return;
    }
    if (phase == VoicePhase.paused || phase == VoicePhase.error) {
      muted = false;
      await _listen();
    }
  }

  // -- listening ----------------------------------------------------------

  Future<void> _listen() async {
    if (_disposed || _speaking) return;
    if (muted) {
      phase = VoicePhase.paused;
      statusText = 'Micrófono apagado';
      _notify();
      return;
    }
    if (_readyToSpeak.isNotEmpty) {
      await _speakNext();
      return;
    }
    if (!_recording) {
      try {
        await _microphone.start();
      } catch (_) {
        _fail('No pude abrir el micrófono.');
        return;
      }
      _recording = true;
      _speechDetected = false;
      _speechTime = Duration.zero;
      _silenceTime = Duration.zero;
      _recordTime = Duration.zero;
      _vadTimer?.cancel();
      _vadTimer = Timer.periodic(vad.tick, (_) => unawaited(_onVadTick()));
    }
    phase = _pending.isEmpty ? VoicePhase.listening : VoicePhase.thinking;
    statusText = _pending.isEmpty ? 'Te escucho' : _thinkingText();
    _notify();
  }

  Future<void> _onVadTick() async {
    if (!_recording) return;
    final db = await _microphone.level();
    inputLevel = ((db + 60) / 60).clamp(0.0, 1.0);
    _recordTime += vad.tick;
    if (db > vad.speechThresholdDb) {
      _speechTime += vad.tick;
      _silenceTime = Duration.zero;
      if (_speechTime >= vad.minSpeech) _speechDetected = true;
    } else {
      _silenceTime += vad.tick;
      if (!_speechDetected) _speechTime = Duration.zero;
    }
    if (_speechDetected &&
        (_silenceTime >= vad.endSilence || _recordTime >= vad.maxUtterance)) {
      await _finishUtterance();
      return;
    }
    if (!_speechDetected && _recordTime >= vad.idleRestart) {
      // Keep files small while nobody talks.
      await _stopListening(discard: true);
      await _listen();
      return;
    }
    _notify();
  }

  Future<void> _stopListening({required bool discard}) async {
    _vadTimer?.cancel();
    _vadTimer = null;
    if (!_recording) return;
    _recording = false;
    inputLevel = 0;
    if (discard) {
      await _microphone.cancel();
    }
  }

  Future<void> _finishUtterance() async {
    _vadTimer?.cancel();
    _vadTimer = null;
    _recording = false;
    inputLevel = 0;
    final file = await _microphone.stop();
    if (file == null) {
      await _listen();
      return;
    }
    phase = VoicePhase.sending;
    statusText = 'Mandando…';
    _notify();
    try {
      final turn = await _backend.sendTurn(file, roleId: selectedRoleId);
      lastHeard = turn.transcript;
      activeRole = _roleFor(turn);
      _pending.add(_PendingReply(turn, DateTime.now()));
      statusText = _thinkingText();
    } catch (_) {
      statusText = 'No te entendí, repetilo';
    }
    await _listen();
  }

  VoiceRole _roleFor(VoiceTurn turn) {
    return roles.firstWhere(
      (r) => r.id == turn.roleId,
      orElse: () => VoiceRole(
        id: turn.roleId,
        name: turn.roleName,
        voice: turn.voice,
        colorHex: turn.colorHex,
        summary: '',
      ),
    );
  }

  String _thinkingText() {
    final names = _pending.map((p) => p.turn.roleName).toSet().join(', ');
    return '$names en eso…';
  }

  // -- replies ------------------------------------------------------------

  Future<void> _pollJobs() async {
    if (_polling || _pending.isEmpty || _disposed) return;
    _polling = true;
    try {
      for (final pending in List<_PendingReply>.from(_pending)) {
        final VoiceJobState state;
        try {
          state = await _backend.job(pending.turn.jobId);
        } catch (_) {
          continue;
        }
        if (state.isTerminal) {
          _pending.remove(pending);
          _results[pending.turn.jobId] = <VoiceJobState>[state];
          _readyToSpeak.add(pending);
        } else {
          if (state.activity != null) {
            statusText = '${pending.turn.roleName}: ${state.activity}';
          }
          if (!pending.announcedLong &&
              DateTime.now().difference(pending.sentAt) >= longTaskAfter &&
              !_speaking &&
              !_speechDetected) {
            pending.announcedLong = true;
            await _stopListening(discard: true);
            await _say(_roleFor(pending.turn),
                'Esto lleva un rato. Te aviso cuando termine.');
            await _listen();
          }
        }
      }
      if (_readyToSpeak.isNotEmpty && !_speaking && !_speechDetected) {
        await _stopListening(discard: true);
        await _speakNext();
      } else if (phase != VoicePhase.speaking) {
        _notify();
      }
    } finally {
      _polling = false;
    }
  }

  Future<void> _speakNext() async {
    if (_readyToSpeak.isEmpty || _disposed) {
      await _listen();
      return;
    }
    final reply = _readyToSpeak.removeAt(0);
    final state = _results.remove(reply.turn.jobId)!.single;
    final role = _roleFor(reply.turn);
    final text = state.status == 'completed'
        ? sanitizeTextForSpeech(state.response ?? '')
        : '${role.name}: no pude terminarlo. ${state.error ?? ''}'.trim();
    await _say(role, text.isEmpty ? 'Listo.' : text);
    await _listen();
  }

  Future<void> _say(VoiceRole role, String text) async {
    activeRole = role;
    lastReply = text;
    phase = VoicePhase.speaking;
    statusText = role.name;
    _speaking = true;
    _interrupted = false;
    _notify();
    try {
      final chunks = splitIntoSpeechChunks(text);
      Future<List<int>>? next =
          chunks.isEmpty ? null : _backend.speech(chunks.first, voice: role.voice);
      for (var i = 0; i < chunks.length && !_interrupted && !_disposed; i++) {
        final audio = await next!;
        next = i + 1 < chunks.length
            ? _backend.speech(chunks[i + 1], voice: role.voice)
            : null;
        if (_interrupted) break;
        await _speaker.play(audio);
      }
    } catch (_) {
      statusText = 'No pude leer la respuesta; quedó escrita';
    } finally {
      _speaking = false;
    }
  }

  void _fail(String message) {
    phase = VoicePhase.error;
    statusText = message;
    _notify();
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _vadTimer?.cancel();
    _pollTimer?.cancel();
    unawaited(_speaker.stop());
    if (_recording) unawaited(_microphone.cancel());
    unawaited(_microphone.dispose());
    unawaited(_speaker.dispose());
    super.dispose();
  }
}
