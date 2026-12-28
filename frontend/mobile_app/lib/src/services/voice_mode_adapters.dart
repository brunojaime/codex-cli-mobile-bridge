import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/foundation.dart';
import 'package:record/record.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/pending_permission.dart';
import '../models/run_overview.dart';
import '../models/saved_reel.dart';
import '../models/voice_mode.dart';
import 'android_audio_focus_controller.dart';
import 'api_client.dart';
import 'recording_target_stub.dart'
    if (dart.library.io) 'recording_target_io.dart';
import 'reply_audio_file_cache_stub.dart'
    if (dart.library.io) 'reply_audio_file_cache_io.dart';
import 'silero_speech_classifier.dart';
import 'voice_activity.dart';
import 'voice_audio_output.dart';
import 'voice_mode_controller.dart';

/// Remembers on this phone what Bruno already read of each role ([bridge]
/// apart: every Bridge keeps its own chats).
class SharedPrefsVoiceReadStore implements VoiceReadStore {
  const SharedPrefsVoiceReadStore(this.bridge);
  final String bridge;

  String get _key => 'voice_team_read_v1:$bridge';

  @override
  Future<Map<String, String>> read() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_key);
    if (raw == null) return const <String, String>{};
    return (jsonDecode(raw) as Map<String, dynamic>)
        .map((role, key) => MapEntry(role, key.toString()));
  }

  @override
  Future<void> write(Map<String, String> keys) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_key, jsonEncode(keys));
  }
}

/// What Bruno closed in «Pendientes», kept on this phone ([bridge] apart).
class SharedPrefsVoiceClosedStore implements VoiceClosedStore {
  const SharedPrefsVoiceClosedStore(this.bridge);
  final String bridge;

  /// Closed cards remembered; the Bridge forgets them long before.
  static const int _kept = 400;

  String _key(VoiceClosedList list) =>
      'voice_team_closed_${list.name}_v1:$bridge';

  /// One change at a time and in order, whichever screen of Equipo asks: an
  /// «Deshacer» never lands before what it undoes.
  static Future<void> _turn = Future<void>.value();

  Future<void> _change(VoiceClosedList list,
      List<String> Function(List<String> ids) change) {
    final done = _turn.then((_) async {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setStringList(_key(list),
          change(prefs.getStringList(_key(list)) ?? const <String>[]));
    });
    _turn = done.catchError((_) {});
    return done;
  }

  @override
  Future<Set<String>> read(VoiceClosedList list) async {
    await _turn;
    final prefs = await SharedPreferences.getInstance();
    return (prefs.getStringList(_key(list)) ?? const <String>[]).toSet();
  }

  @override
  Future<void> add(VoiceClosedList list, Iterable<String> ids) {
    final more = ids.toList();
    return _change(list, (now) {
      final all = <String>{...now, ...more}.toList();
      return all.length > _kept ? all.sublist(all.length - _kept) : all;
    });
  }

  @override
  Future<void> remove(VoiceClosedList list, Iterable<String> ids) {
    final gone = ids.toSet();
    return _change(list,
        (now) => now.where((id) => !gone.contains(id)).toList());
  }
}

class ApiVoiceBackend implements VoiceBackend {
  ApiVoiceBackend(this._api, {this.rich = false});

  final ApiClient _api;

  /// The screen shows the same bubbles as the agents' chat (Markdown, live
  /// activity). Off in the car call, which only speaks. Older Bridges ignore
  /// it.
  final bool rich;

  /// Last activity received of each task still running.
  final Map<String, VoiceBubble> _bubbles = <String, VoiceBubble>{};

  @override
  Future<List<VoiceRole>> roles() => _api.listVoiceRoles();

  @override
  Future<VoiceTurn> sendTurn(XFile audio,
          {String? roleId,
          String? output,
          String? continues,
          int? voicedMs,
          bool ownChat = false,
          String? clientId}) =>
      _heard(() => _api.sendVoiceTurn(audio,
          roleId: roleId,
          output: output,
          continues: continues,
          voicedMs: voicedMs,
          ownChat: ownChat,
          rich: rich,
          clientId: clientId));

  /// «Only noise» from the Bridge becomes [VoiceNothingHeard].
  static Future<VoiceTurn> _heard(Future<VoiceTurn> Function() send) async {
    try {
      return await send();
    } on VoiceTurnException catch (error) {
      if (error.nothingHeard) throw const VoiceNothingHeard();
      rethrow;
    }
  }

  @override
  Future<VoiceTurn> sendText(String text,
          {String? roleId, String? output, bool ownChat = false}) =>
      _api.sendVoiceTextTurn(text,
          roleId: roleId, output: output, ownChat: ownChat, rich: rich);

  @override
  Future<VoiceTurn> sendMessage(VoiceMessage message) async {
    final attaching = message.files.isNotEmpty || message.voiceNote != null;
    try {
      if (!attaching) {
        return await _api.sendVoiceTextTurn(message.text,
            roleId: message.roleId,
            output: message.output,
            ownChat: message.ownChat,
            rich: rich,
            steer: message.steer,
            clientId: message.clientId);
      }
      return await _heard(() => _api.sendVoiceAttachmentsTurn(message.files,
          voiceNote: message.voiceNote,
          text: message.text,
          roleId: message.roleId,
          output: message.output,
          ownChat: message.ownChat,
          rich: rich,
          steer: message.steer,
          clientId: message.clientId));
    } on VoiceTurnException catch (error) {
      final code = error.statusCode;
      if (attaching && (code == 404 || code == 405)) {
        throw const VoiceMessageRejected(voiceAttachmentsUnsupported);
      }
      if (code >= 400 && code < 500) {
        throw VoiceMessageRejected(_detailOf(error.body));
      }
      rethrow;
    }
  }

  static String _detailOf(String body) {
    try {
      final detail = (jsonDecode(body) as Map<String, dynamic>)['detail'];
      if (detail is String && detail.trim().isNotEmpty) return detail.trim();
    } catch (_) {}
    return 'El Bridge no lo aceptó';
  }

  @override
  Future<void> cancelTask(String jobId) async {
    await _api.cancelJob(jobId);
  }

  @override
  Future<Map<String, List<VoiceHistoryItem>>?> history({String? roleId}) =>
      _api.listVoiceHistory(roleId: roleId, rich: rich);

  @override
  Future<VoiceJobState> job(String jobId) async {
    final known = _bubbles[jobId];
    final json = await _api.getVoiceJob(jobId,
        rich: rich, knownActivities: known?.version);
    final bubble = VoiceBubble.fromJson(json, known: known);
    final status = json['status'] as String? ?? 'running';
    if (bubble != null) _bubbles[jobId] = bubble;
    if (status != 'running' && status != 'pending') _bubbles.remove(jobId);
    return VoiceJobState(
      status: status,
      bubble: bubble,
      response: json['response'] as String?,
      activity: json['latest_activity'] as String?,
      error: json['error'] as String?,
      commentary: ((json['commentary'] as List<dynamic>?) ?? const <dynamic>[])
          .map((item) => item.toString())
          .toList(),
      spokenText: json['spoken_text'] as String?,
      options: ((json['options'] as List<dynamic>?) ?? const <dynamic>[])
          .map((item) => item.toString())
          .where((item) => item.trim().isNotEmpty)
          .toList(),
      trackHeard: json['track_heard'] as bool? ?? false,
    );
  }

  @override
  Future<String?> openStream() => _api.openVoiceStream();

  @override
  Future<String?> appendStream(String streamId, Uint8List pcm) =>
      _api.appendVoiceStream(streamId, pcm);

  @override
  Future<VoiceTurn> finishStream(String streamId, Uint8List pcm,
          {String? roleId,
          String? output,
          String? continues,
          int? voicedMs,
          bool ownChat = false,
          String? clientId}) =>
      _heard(() => _api.finishVoiceStream(streamId, pcm,
          roleId: roleId,
          output: output,
          continues: continues,
          voicedMs: voicedMs,
          ownChat: ownChat,
          rich: rich,
          clientId: clientId));

  @override
  Future<void> reportDrop(Map<String, Object?> metrics) =>
      _api.reportVoiceDrop(metrics);

  @override
  Future<void> cancelStream(String streamId) => _api.cancelVoiceStream(streamId);

  @override
  Future<VoiceNotice?> nextNotice() async {
    final json = await _api.nextVoiceNotice();
    return json == null ? null : VoiceNotice.fromJson(json);
  }

  @override
  Future<void> ackNotice(String noticeId) => _api.ackVoiceNotice(noticeId);

  @override
  Future<void> reportHeard(String jobId, int letters, {bool done = false}) =>
      _api.reportVoiceHeard(jobId, letters, done);

  @override
  Future<List<VoiceResult>> results() => _api.listVoiceResults();

  @override
  Future<PermissionBoard> permissions() => _api.listPermissions();

  @override
  Future<bool> answerPermission(String id, InteractionDecision decision) =>
      _api.answerPermission(id, decision);

  @override
  Future<VoiceNoticeMode?> noticeMode() => _api.getVoiceNoticeMode();

  @override
  Future<void> setNoticeMode(VoiceNoticeMode mode) => _api.setVoiceNoticeMode(mode);

  @override
  Future<VoiceTurn> openResult(String resultId,
          {String? text, String? via, String? output}) =>
      _api.openVoiceResult(resultId,
          text: text, via: via, output: output, rich: rich);

  @override
  Future<ReelBoard> reels() => _api.listReels();

  @override
  Future<VoiceTurn> openReel(String code, {String? output}) =>
      _api.openReel(code, output: output, rich: rich);

  @override
  Future<void> retryReel(String code) => _api.retryReel(code);

  @override
  Future<void> markResultSeen(String resultId) async {
    try {
      await _api.markVoiceResultSeen(resultId);
    } on VoiceTurnException catch (e) {
      final later = const <int>{408, 425, 429}.contains(e.statusCode);
      if (e.statusCode ~/ 100 == 4 && !later) throw VoiceArchiveRejected();
      rethrow;
    }
  }

  @override
  Future<List<int>> speech(String text, {required String voice}) async {
    final clip = await _api.synthesizeSpeech(text, voice: voice, rate: '+20%');
    return clip.audioBytes;
  }
}

/// Records PCM16 mono 16 kHz from a stream: the chunks go to the Bridge while
/// Bruno talks and, if streaming fails, the same audio is sent as a WAV file.
/// On web the plain WAV file recorder is used.
class RecordVoiceMicrophone implements VoiceMicrophone {
  RecordVoiceMicrophone({
    AudioRecorder? recorder,
    this.callMode = false,
    Future<SpeechClassifier?> Function()? loadClassifier,
  })  : _recorder = recorder ?? AudioRecorder(),
        _loadClassifier = loadClassifier ?? loadSileroSpeechClassifier;

  /// Android Auto call: the microphone is the call's (car's) one, always the
  /// echo-cancelled voice source; the permission was checked before calling.
  final bool callMode;

  static const int sampleRate = 16000;
  static const int _bytesPerSecond = sampleRate * 2;

  final AudioRecorder _recorder;
  RecordingTarget? _target;
  StreamSubscription<Uint8List>? _sub;
  final BytesBuilder _all = BytesBuilder(copy: false);
  final BytesBuilder _pending = BytesBuilder(copy: false);
  double _levelDb = -160;
  bool _streaming = false;

  /// Human voice vs noise (Silero on the phone, else the noise floor alone).
  final Future<SpeechClassifier?> Function() _loadClassifier;
  Future<VoiceActivityTracker>? _tracker;
  VoiceActivityTracker? _activity;

  Future<VoiceActivityTracker> _ensureTracker() =>
      _tracker ??= _loadClassifier()
          .catchError((Object _) => null)
          .then((classifier) => VoiceActivityTracker(classifier: classifier));

  @override
  bool get livePcm => _streaming;

  @override
  VoiceActivityTracker? get activity => _streaming ? _activity : null;

  @override
  Future<bool> hasPermission() async =>
      callMode || await _recorder.hasPermission();

  @override
  Future<void> start({bool overPlayback = false}) async {
    if (!overPlayback && !callMode) {
      // Taking focus while our own reply plays would pause or duck it.
      await AndroidAudioFocusController.requestTransientRecordingFocus();
    }
    final config = RecordConfig(
      encoder: kIsWeb ? AudioEncoder.wav : AudioEncoder.pcm16bits,
      bitRate: kIsWeb ? 1411200 : 256000,
      sampleRate: sampleRate,
      numChannels: 1,
      echoCancel: true,
      noiseSuppress: true,
      autoGain: true,
      // Focus is asked above. The recorder's own request (its default) lost it
      // to our own reply and paused itself: the microphone stayed deaf during
      // the reply and after it. In the call our replies take no focus.
      audioInterruption:
          !callMode && defaultTargetPlatform == TargetPlatform.android
              ? AudioInterruptionMode.none
              : AudioInterruptionMode.pause,
      androidConfig: AndroidRecordConfig(
        // Never start/stop Bluetooth SCO per turn: in the call Telecom routes
        // (the car), in Equipo the output selector does. Stopping SCO when a
        // turn ends used to be able to take the call audio away from the car.
        manageBluetooth: false,
        // Echo-cancelled source: the reply playing on the speaker is
        // subtracted, so Bruno can talk over it.
        audioSource: overPlayback || callMode
            ? AndroidAudioSource.voiceCommunication
            : AndroidAudioSource.defaultSource,
      ),
    );
    _all.clear();
    _pending.clear();
    _levelDb = -160;
    if (kIsWeb) {
      _streaming = false;
      final target = await createRecordingTarget('voice-turn.wav');
      _target = target;
      await _recorder.start(config, path: target.path);
      return;
    }
    final tracker = await _ensureTracker();
    // Same place, same noise: the learned floor carries over between turns.
    tracker.reset();
    _activity = tracker;
    _streaming = true;
    final stream = await _recorder.startStream(config);
    await _sub?.cancel();
    _sub = stream.listen((chunk) {
      _all.add(chunk);
      _pending.add(chunk);
      _levelDb = pcm16LevelDb(chunk);
      tracker.addPcm16(chunk);
    });
  }

  @override
  Uint8List takePcm({Duration? keepLast}) {
    final bytes = _pending.takeBytes();
    if (keepLast == null) return bytes;
    var keep = (keepLast.inMilliseconds * _bytesPerSecond) ~/ 1000;
    keep -= keep % 2;
    return keep >= bytes.length
        ? bytes
        : Uint8List.sublistView(bytes, bytes.length - keep);
  }

  @override
  Future<XFile?> stop() async {
    if (!_streaming) {
      final target = _target;
      _target = null;
      final path = await _recorder.stop();
      await AndroidAudioFocusController.releaseRecordingFocus();
      if (path == null) return null;
      return XFile(path, name: target?.fileName ?? 'voice-turn.wav');
    }
    await _recorder.stop();
    await _sub?.cancel();
    _sub = null;
    _streaming = false;
    await AndroidAudioFocusController.releaseRecordingFocus();
    final pcm = _all.takeBytes();
    if (pcm.isEmpty) return null;
    return XFile.fromData(wavFromPcm16(pcm, sampleRate: sampleRate),
        name: 'voice-turn.wav', mimeType: 'audio/wav');
  }

  @override
  Future<void> cancel() async {
    final target = _target;
    _target = null;
    await _recorder.cancel();
    await _sub?.cancel();
    _sub = null;
    _streaming = false;
    _all.clear();
    _pending.clear();
    await AndroidAudioFocusController.releaseRecordingFocus();
    if (target != null && !kIsWeb) {
      await cleanupRecordingTarget(target.path);
    }
  }

  @override
  Future<double> level() async {
    if (_streaming) return _levelDb;
    final amplitude = await _recorder.getAmplitude();
    return amplitude.current.isFinite ? amplitude.current : -160;
  }

  @override
  Future<void> dispose() async {
    await _sub?.cancel();
    await _recorder.dispose();
    final tracker = _tracker;
    _tracker = null;
    _activity = null;
    if (tracker != null) (await tracker).dispose();
  }
}

/// Loudness of a PCM16 little-endian chunk in dBFS (peak, like getAmplitude).
double pcm16LevelDb(Uint8List chunk) {
  final data = ByteData.sublistView(chunk);
  var peak = 0;
  for (var i = 0; i + 1 < chunk.length; i += 2) {
    final v = data.getInt16(i, Endian.little).abs();
    if (v > peak) peak = v;
  }
  if (peak == 0) return -160;
  return 20 * math.log(peak / 32768) / math.ln10;
}

/// A WAV container around PCM16 mono audio.
Uint8List wavFromPcm16(Uint8List pcm, {required int sampleRate}) {
  final header = ByteData(44);
  void ascii(int offset, String text) {
    for (var i = 0; i < text.length; i++) {
      header.setUint8(offset + i, text.codeUnitAt(i));
    }
  }

  ascii(0, 'RIFF');
  header.setUint32(4, 36 + pcm.length, Endian.little);
  ascii(8, 'WAVE');
  ascii(12, 'fmt ');
  header.setUint32(16, 16, Endian.little);
  header.setUint16(20, 1, Endian.little); // PCM
  header.setUint16(22, 1, Endian.little); // mono
  header.setUint32(24, sampleRate, Endian.little);
  header.setUint32(28, sampleRate * 2, Endian.little);
  header.setUint16(32, 2, Endian.little);
  header.setUint16(34, 16, Endian.little);
  ascii(36, 'data');
  header.setUint32(40, pcm.length, Endian.little);
  return (BytesBuilder(copy: false)
        ..add(header.buffer.asUint8List())
        ..add(pcm))
      .takeBytes();
}

/// A short soft two-note chime, made in code (no asset, no network).
Uint8List receivedChimeWav({int sampleRate = 22050}) {
  const notes = <(double, int)>[(660, 70), (990, 110)];
  final samples = <int>[];
  for (final (freq, ms) in notes) {
    final n = sampleRate * ms ~/ 1000;
    for (var i = 0; i < n; i++) {
      final fadeIn = math.min(1.0, i / (sampleRate * 0.006));
      final fadeOut = math.min(1.0, (n - i) / (sampleRate * 0.04));
      final v = math.sin(2 * math.pi * freq * i / sampleRate) *
          0.28 *
          math.min(fadeIn, fadeOut);
      samples.add((v * 32767).round());
    }
  }
  final pcm = ByteData(samples.length * 2);
  for (var i = 0; i < samples.length; i++) {
    pcm.setInt16(i * 2, samples[i], Endian.little);
  }
  return wavFromPcm16(pcm.buffer.asUint8List(), sampleRate: sampleRate);
}

/// Plays the «recibido» chime from a local file with a low-latency player.
/// Audio of an Android Auto call: the call stream (car speakers), not media.
final AudioContext callAudioContext = AudioContext(
  android: const AudioContextAndroid(
    isSpeakerphoneOn: false,
    stayAwake: true,
    contentType: AndroidContentType.speech,
    usageType: AndroidUsageType.voiceCommunication,
    audioFocus: AndroidAudioFocus.none,
    audioMode: AndroidAudioMode.inCommunication,
  ),
);

/// Equipo outside the call: replies as voice communication, so the output
/// Bruno picks (Altavoz, Auricular, Bluetooth) is the one that sounds and the
/// echo-cancelled microphone hears them as echo, not as Bruno.
final AudioContext equipoAudioContext = AudioContext(
  android: const AudioContextAndroid(
    isSpeakerphoneOn: false,
    stayAwake: true,
    contentType: AndroidContentType.speech,
    usageType: AndroidUsageType.voiceCommunication,
    audioFocus: AndroidAudioFocus.gainTransientMayDuck,
    audioMode: AndroidAudioMode.inCommunication,
  ),
);

class ChimeVoiceCue implements VoiceCue {
  ChimeVoiceCue(
      {AudioPlayer? player, bool callAudio = false, bool equipoAudio = false})
      : _player = player ?? AudioPlayer() {
    if (callAudio) {
      unawaited(_player.setAudioContext(callAudioContext));
    } else if (equipoAudio) {
      unawaited(_player.setAudioContext(equipoAudioContext));
    }
  }

  final AudioPlayer _player;
  Future<String>? _path;

  @override
  Future<void> received() async {
    try {
      final path = await (_path ??=
          cacheReplyAudioFile(receivedChimeWav(), fileExtension: 'wav'));
      await _player.stop();
      await _player.play(DeviceFileSource(path), mode: PlayerMode.lowLatency);
    } catch (_) {
      // The chime is a courtesy: never block a turn on it.
    }
  }

  @override
  Future<void> dispose() async {
    final path = _path;
    await _player.dispose();
    if (path != null) {
      try {
        await deleteReplyAudioFile(await path);
      } catch (_) {}
    }
  }
}

class AudioPlayerVoiceSpeaker implements VoiceSpeaker {
  AudioPlayerVoiceSpeaker(
      {AudioPlayer? player,
      bool callAudio = false,
      bool equipoAudio = false,
      VoiceOutputHold? hold})
      : _player = player ?? AudioPlayer(),
        // In the call Telecom routes.
        _hold = hold ?? (equipoAudio ? const AndroidVoiceOutputHold() : null) {
    if (callAudio) {
      unawaited(_player.setAudioContext(callAudioContext));
    } else if (equipoAudio) {
      unawaited(_player.setAudioContext(equipoAudioContext));
    }
  }

  /// Between two phrases the output is not let go.
  static const Duration holdAfter = Duration(milliseconds: 1500);

  final AudioPlayer _player;
  final VoiceOutputHold? _hold;
  Timer? _letGo;
  int _stops = 0;
  Completer<void>? _done;
  StreamSubscription<void>? _completeSub;

  @override
  Future<void> play(List<int> mp3Bytes) async {
    final stops = _stops;
    _letGo?.cancel();
    final caching = cacheReplyAudioFile(mp3Bytes, fileExtension: 'mp3');
    await _hold?.hold();
    final path = await caching;
    if (stops != _stops) {
      _releaseSoon();
      await deleteReplyAudioFile(path);
      return; // Interrupted before it sounded.
    }
    final done = Completer<void>();
    _done = done;
    await _completeSub?.cancel();
    _completeSub = _player.onPlayerComplete.listen((_) {
      if (!done.isCompleted) done.complete();
    });
    try {
      await _player.play(DeviceFileSource(path));
      await done.future;
    } finally {
      _releaseSoon();
      await deleteReplyAudioFile(path);
    }
  }

  void _releaseSoon() {
    final hold = _hold;
    if (hold == null) return;
    _letGo?.cancel();
    _letGo = Timer(holdAfter, () => unawaited(hold.release()));
  }

  @override
  Future<void> stop() async {
    _stops++;
    await _player.stop();
    final done = _done;
    if (done != null && !done.isCompleted) done.complete();
  }

  @override
  Future<void> dispose() async {
    _stops++;
    _letGo?.cancel();
    unawaited(_hold?.release());
    await _completeSub?.cancel();
    await _player.dispose();
  }
}
