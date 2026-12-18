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

  /// [overPlayback]: record while the app itself is speaking (barge-in), with
  /// the echo-cancelled voice-communication source and without taking audio
  /// focus away from the player.
  Future<void> start({bool overPlayback = false});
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

  /// Encargado's news about delegated project chats, one at a time.
  Future<VoiceNotice?> nextNotice();
  Future<void> ackNotice(String noticeId);
}

class VoiceJobState {
  const VoiceJobState({
    required this.status,
    this.response,
    this.activity,
    this.error,
    this.commentary = const <String>[],
    this.quickReady = false,
    this.quickReply,
  });

  final String status;
  final String? response;
  final String? activity;
  final String? error;

  /// Texts the agent wrote so far (spoken as they arrive).
  final List<String> commentary;

  /// Instant acknowledgement from the fast model, once ready.
  final bool quickReady;
  final String? quickReply;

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
    this.endSilence = const Duration(milliseconds: 800),
    this.maxUtterance = const Duration(seconds: 90),
    this.idleRestart = const Duration(seconds: 45),
    this.bargeThresholdDb = -30,
    this.bargeMinSpeech = const Duration(milliseconds: 400),
  });

  final Duration tick;
  final double speechThresholdDb;
  final Duration minSpeech;
  final Duration endSilence;
  final Duration maxUtterance;
  final Duration idleRestart;

  /// Louder and longer than normal speech so the app's own voice (left over
  /// after echo cancellation) does not cut itself off.
  final double bargeThresholdDb;
  final Duration bargeMinSpeech;
}

class _PendingReply {
  _PendingReply(this.turn, this.sentAt);

  final VoiceTurn turn;
  final DateTime sentAt;
  bool announcedLong = false;
  bool acknowledged = false;
  int commentaryHeard = 0;
  final Set<String> spoken = <String>{};
}

class _Utterance {
  _Utterance(this.role, this.text,
      {this.jobId, this.isAck = false, this.noticeId});

  final VoiceRole role;
  final String text;
  final String? jobId;
  final bool isAck;
  final String? noticeId;
}

String _speechKey(String text) =>
    text.toLowerCase().replaceAll(RegExp(r'[^a-z0-9áéíóúñü]+'), ' ').trim();

class VoiceModeController extends ChangeNotifier {
  VoiceModeController({
    required VoiceBackend backend,
    required VoiceMicrophone microphone,
    required VoiceSpeaker speaker,
    this.vad = const VoiceVadSettings(),
    this.pollInterval = const Duration(milliseconds: 500),
    this.longTaskAfter = const Duration(seconds: 25),
    this.noticeEvery = const Duration(seconds: 5),
    this.announceNoticesOnStart = false,
    this.bargeIn = false,
  })  : _backend = backend,
        _microphone = microphone,
        _speaker = speaker;

  final VoiceBackend _backend;
  final VoiceMicrophone _microphone;
  final VoiceSpeaker _speaker;
  final VoiceVadSettings vad;
  final Duration pollInterval;
  final Duration longTaskAfter;
  final Duration noticeEvery;

  /// Opened from «Escuchar» on a notification: say the pending notice right
  /// away, before listening.
  final bool announceNoticesOnStart;

  /// Keep listening while speaking: when Bruno starts talking the reply stops
  /// and what he says becomes the next turn (like ChatGPT voice).
  final bool bargeIn;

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
  final List<_Utterance> _queue = <_Utterance>[];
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
  bool _checkingNotice = false;
  DateTime? _lastNoticeCheck;
  final Set<String> _noticesQueued = <String>{};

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
    if (announceNoticesOnStart) {
      await _checkNotice();
      if (_queue.isNotEmpty) return; // _drainSpeech listens when it ends.
    }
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
      if (_recording && _speechDetected) {
        // Bruno ya habló: mandar lo dicho en vez de tirarlo (después queda en pausa).
        await _finishUtterance();
        return;
      }
      await _stopListening(discard: true);
      phase = VoicePhase.paused;
      statusText = _pausedText();
      _notify();
    } else if (_speaking) {
      await _startBargeListening();
    } else {
      await _listen();
    }
  }

  /// Tap anywhere: stop talking and listen; or resume when paused.
  Future<void> tap() async {
    if (_speaking) {
      _interrupted = true;
      _queue.clear();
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
      statusText = _pausedText();
      _notify();
      return;
    }
    if (_queue.isNotEmpty) {
      unawaited(_drainSpeech());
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
    if (!_recording) return;
    _recordTime += vad.tick;
    if (_speaking && !_speechDetected) {
      // Barge-in: only clear, sustained speech interrupts the reply.
      if (db > vad.bargeThresholdDb) {
        _speechTime += vad.tick;
        if (_speechTime >= vad.bargeMinSpeech) {
          _speechDetected = true;
          _silenceTime = Duration.zero;
          await _interruptSpeech();
        }
      } else {
        _speechTime = Duration.zero;
      }
      return;
    }
    inputLevel = ((db + 60) / 60).clamp(0.0, 1.0);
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

  /// Bruno started talking over the reply: stop it and keep recording him.
  Future<void> _interruptSpeech() async {
    _interrupted = true;
    _queue.clear();
    phase = VoicePhase.listening;
    statusText = 'Te escucho';
    _notify();
    await _speaker.stop();
  }

  /// Open the microphone (fresh file) while the app is about to speak.
  Future<void> _startBargeListening() async {
    if (!bargeIn || muted || _disposed || _speechDetected) return;
    if (_recording) {
      await _stopListening(discard: true);
    }
    try {
      await _microphone.start(overPlayback: true);
    } catch (_) {
      return; // Without barge-in the reply still plays; tap still works.
    }
    _recording = true;
    _speechDetected = false;
    _speechTime = Duration.zero;
    _silenceTime = Duration.zero;
    _recordTime = Duration.zero;
    _vadTimer?.cancel();
    _vadTimer = Timer.periodic(vad.tick, (_) => unawaited(_onVadTick()));
  }

  Future<void> _stopListening({required bool discard}) async {
    _vadTimer?.cancel();
    _vadTimer = null;
    if (!_recording) return;
    _recording = false;
    _speechDetected = false;
    inputLevel = 0;
    if (discard) {
      await _microphone.cancel();
    }
  }

  Future<void> _finishUtterance() async {
    _vadTimer?.cancel();
    _vadTimer = null;
    _recording = false;
    _speechDetected = false;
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

  String _pausedText() => _pending.isEmpty
      ? 'Micrófono apagado'
      : 'Micrófono apagado · ${_thinkingText()}';

  String _thinkingText() {
    final names = _pending.map((p) => p.turn.roleName).toSet().join(', ');
    return '$names en eso…';
  }

  // -- replies ------------------------------------------------------------

  /// Speak finished delegated work when nothing else is going on.
  Future<void> _checkNotice() async {
    if (_checkingNotice || _disposed || _speaking || _speechDetected) return;
    if (_pending.isNotEmpty || _queue.isNotEmpty) return;
    final now = DateTime.now();
    if (_lastNoticeCheck != null &&
        now.difference(_lastNoticeCheck!) < noticeEvery) {
      return;
    }
    _lastNoticeCheck = now;
    _checkingNotice = true;
    try {
      final notice = await _backend.nextNotice();
      if (notice == null ||
          notice.speech.trim().isEmpty ||
          _noticesQueued.contains(notice.id)) {
        return;
      }
      _noticesQueued.add(notice.id);
      // The role that owns the job says it; the Encargado otherwise.
      final speaker = roles.firstWhere((r) => r.id == notice.roleId,
          orElse: () => roles.firstWhere((r) => r.isDefault,
              orElse: () => activeRole ?? roles.first));
      _queue.add(_Utterance(speaker, notice.speech.trim(),
          noticeId: notice.id));
      if (!_speaking && !_speechDetected) unawaited(_drainSpeech());
    } catch (_) {
      // Older Bridges have no board: stay quiet.
    } finally {
      _checkingNotice = false;
    }
  }

  Future<void> _pollJobs() async {
    if (_pending.isEmpty) {
      await _checkNotice();
      return;
    }
    if (_polling || _disposed) return;
    _polling = true;
    try {
      for (final pending in List<_PendingReply>.from(_pending)) {
        final VoiceJobState state;
        try {
          state = await _backend.job(pending.turn.jobId);
        } catch (_) {
          continue;
        }
        final role = _roleFor(pending.turn);
        if (state.isTerminal) {
          _pending.remove(pending);
          _finish(pending, role, state);
          continue;
        }
        if (state.commentary.length > pending.commentaryHeard) {
          for (final text in state.commentary.skip(pending.commentaryHeard)) {
            _enqueue(pending, role, text);
          }
          pending.commentaryHeard = state.commentary.length;
          pending.acknowledged = true;
          _queue.removeWhere((u) => u.isAck && u.jobId == pending.turn.jobId);
        } else if (!pending.acknowledged && state.quickReady) {
          pending.acknowledged = true;
          final ack = state.quickReply;
          if (ack != null && ack.trim().isNotEmpty) {
            _queue.add(_Utterance(role, ack.trim(),
                jobId: pending.turn.jobId, isAck: true));
          }
        }
        if (state.activity != null && !_speaking) {
          statusText = '${pending.turn.roleName}: ${state.activity}';
        }
        if (!pending.announcedLong &&
            pending.commentaryHeard == 0 &&
            DateTime.now().difference(pending.sentAt) >= longTaskAfter) {
          pending.announcedLong = true;
          _queue.add(_Utterance(role, 'Esto lleva un rato. Te aviso cuando termine.',
              jobId: pending.turn.jobId, isAck: true));
        }
      }
      if (_queue.isNotEmpty && !_speaking && !_speechDetected) {
        unawaited(_drainSpeech());
      } else if (phase != VoicePhase.speaking) {
        _notify();
      }
    } finally {
      _polling = false;
    }
  }

  void _enqueue(_PendingReply pending, VoiceRole role, String raw) {
    final text = sanitizeTextForSpeech(raw).trim();
    final key = _speechKey(text);
    if (text.isEmpty || pending.spoken.contains(key)) return;
    pending.spoken.add(key);
    _queue.add(_Utterance(role, text, jobId: pending.turn.jobId));
  }

  void _finish(_PendingReply pending, VoiceRole role, VoiceJobState state) {
    final jobId = pending.turn.jobId;
    // The real answer is here: a pending acknowledgement would only delay it.
    _queue.removeWhere((u) => u.isAck && u.jobId == jobId);
    if (state.status != 'completed') {
      _queue.add(_Utterance(
          role, 'No pude terminarlo. ${state.error ?? ''}'.trim(),
          jobId: jobId));
      return;
    }
    final before = pending.spoken.length;
    for (final text in state.commentary.skip(pending.commentaryHeard)) {
      _enqueue(pending, role, text);
    }
    final response = state.response ?? '';
    final responseKey = _speechKey(sanitizeTextForSpeech(response));
    // Claude's final answer repeats text already spoken while it worked.
    if (!pending.spoken.join(' ').contains(responseKey)) {
      _enqueue(pending, role, response);
    }
    if (pending.spoken.length == before && before == 0) {
      _queue.add(_Utterance(role, 'Listo.', jobId: jobId));
    }
  }

  Future<void> _drainSpeech() async {
    if (_speaking || _disposed || _speechDetected) return;
    await _stopListening(discard: true);
    while (_queue.isNotEmpty && !_disposed) {
      final next = _queue.removeAt(0);
      // A fresh recording per utterance keeps leftover echo out of the turn.
      await _startBargeListening();
      await _say(next.role, next.text);
      final noticeId = next.noticeId;
      if (noticeId != null) {
        // Heard (or skipped with a tap): the next notice comes after it.
        unawaited(_backend.ackNotice(noticeId).catchError((_) {}));
      }
      if (_interrupted) {
        _queue.clear();
        break;
      }
    }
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
