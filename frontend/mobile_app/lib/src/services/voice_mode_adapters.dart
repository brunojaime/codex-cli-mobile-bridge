import 'dart:async';

import 'package:audioplayers/audioplayers.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/foundation.dart';
import 'package:record/record.dart';

import '../models/voice_mode.dart';
import 'android_audio_focus_controller.dart';
import 'api_client.dart';
import 'recording_target_stub.dart'
    if (dart.library.io) 'recording_target_io.dart';
import 'reply_audio_file_cache_stub.dart'
    if (dart.library.io) 'reply_audio_file_cache_io.dart';
import 'voice_mode_controller.dart';

class ApiVoiceBackend implements VoiceBackend {
  ApiVoiceBackend(this._api);

  final ApiClient _api;

  @override
  Future<List<VoiceRole>> roles() => _api.listVoiceRoles();

  @override
  Future<VoiceTurn> sendTurn(XFile audio, {String? roleId}) =>
      _api.sendVoiceTurn(audio, roleId: roleId);

  @override
  Future<VoiceJobState> job(String jobId) async {
    final json = await _api.getVoiceJob(jobId);
    return VoiceJobState(
      status: json['status'] as String? ?? 'running',
      response: json['response'] as String?,
      activity: json['latest_activity'] as String?,
      error: json['error'] as String?,
      commentary: ((json['commentary'] as List<dynamic>?) ?? const <dynamic>[])
          .map((item) => item.toString())
          .toList(),
      quickReady: json['quick_ready'] as bool? ?? false,
      quickReply: json['quick_reply'] as String?,
    );
  }

  @override
  Future<VoiceNotice?> nextNotice() async {
    final json = await _api.nextVoiceNotice();
    return json == null ? null : VoiceNotice.fromJson(json);
  }

  @override
  Future<void> ackNotice(String noticeId) => _api.ackVoiceNotice(noticeId);

  @override
  Future<List<int>> speech(String text, {required String voice}) async {
    final clip = await _api.synthesizeSpeech(text, voice: voice, rate: '+20%');
    return clip.audioBytes;
  }
}

class RecordVoiceMicrophone implements VoiceMicrophone {
  RecordVoiceMicrophone({AudioRecorder? recorder})
      : _recorder = recorder ?? AudioRecorder();

  final AudioRecorder _recorder;
  RecordingTarget? _target;

  @override
  Future<bool> hasPermission() => _recorder.hasPermission();

  @override
  Future<void> start({bool overPlayback = false}) async {
    final fileName = kIsWeb ? 'voice-turn.wav' : 'voice-turn.m4a';
    final target = await createRecordingTarget(fileName);
    _target = target;
    if (!overPlayback) {
      // Taking focus while our own reply plays would pause or duck it.
      await AndroidAudioFocusController.requestTransientRecordingFocus();
    }
    await _recorder.start(
      RecordConfig(
        encoder: kIsWeb ? AudioEncoder.wav : AudioEncoder.aacLc,
        bitRate: kIsWeb ? 1411200 : 64000,
        sampleRate: 16000,
        numChannels: 1,
        echoCancel: true,
        noiseSuppress: true,
        autoGain: true,
        androidConfig: AndroidRecordConfig(
          // Echo-cancelled source: the reply playing on the speaker is
          // subtracted, so Bruno can talk over it.
          audioSource: overPlayback
              ? AndroidAudioSource.voiceCommunication
              : AndroidAudioSource.defaultSource,
        ),
      ),
      path: target.path,
    );
  }

  @override
  Future<XFile?> stop() async {
    final target = _target;
    _target = null;
    final path = await _recorder.stop();
    await AndroidAudioFocusController.releaseRecordingFocus();
    if (path == null) return null;
    return XFile(path, name: target?.fileName ?? 'voice-turn.m4a');
  }

  @override
  Future<void> cancel() async {
    final target = _target;
    _target = null;
    await _recorder.cancel();
    await AndroidAudioFocusController.releaseRecordingFocus();
    if (target != null && !kIsWeb) {
      await cleanupRecordingTarget(target.path);
    }
  }

  @override
  Future<double> level() async {
    final amplitude = await _recorder.getAmplitude();
    return amplitude.current.isFinite ? amplitude.current : -160;
  }

  @override
  Future<void> dispose() => _recorder.dispose();
}

class AudioPlayerVoiceSpeaker implements VoiceSpeaker {
  AudioPlayerVoiceSpeaker({AudioPlayer? player}) : _player = player ?? AudioPlayer();

  final AudioPlayer _player;
  Completer<void>? _done;
  StreamSubscription<void>? _completeSub;

  @override
  Future<void> play(List<int> mp3Bytes) async {
    final path = await cacheReplyAudioFile(mp3Bytes, fileExtension: 'mp3');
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
      await deleteReplyAudioFile(path);
    }
  }

  @override
  Future<void> stop() async {
    await _player.stop();
    final done = _done;
    if (done != null && !done.isCompleted) done.complete();
  }

  @override
  Future<void> dispose() async {
    await _completeSub?.cancel();
    await _player.dispose();
  }
}
