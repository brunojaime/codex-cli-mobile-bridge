import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

class AndroidAudioFocusController {
  static const MethodChannel _channel =
      MethodChannel('codex_mobile_frontend/audio_focus');

  static bool get _isAndroidMobile =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  static Future<void> requestTransientRecordingFocus() async {
    if (!_isAndroidMobile) {
      return;
    }
    await _channel.invokeMethod<void>('requestTransientRecordingFocus');
  }

  static Future<void> releaseRecordingFocus() async {
    if (!_isAndroidMobile) {
      return;
    }
    await _channel.invokeMethod<void>('releaseRecordingFocus');
  }

  /// Keeps the screen awake while the voice mode is open.
  static Future<void> setKeepScreenOn(bool enabled) async {
    if (!_isAndroidMobile) {
      return;
    }
    await _channel.invokeMethod<void>('setKeepScreenOn', enabled);
  }

  /// A Bluetooth audio output (the car, a headset) is connected.
  static Future<bool> bluetoothAudioConnected() async {
    if (!_isAndroidMobile) {
      return false;
    }
    return await _channel.invokeMethod<bool>('bluetoothAudioConnected') ?? false;
  }
}
