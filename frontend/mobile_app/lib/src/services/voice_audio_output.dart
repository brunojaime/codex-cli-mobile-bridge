import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Where the spoken replies of Equipo come out (outside the call, where
/// Telecom picks the car or Bluetooth by itself).
enum VoiceAudioOutput { speaker, earpiece, bluetooth }

extension VoiceAudioOutputLabel on VoiceAudioOutput {
  String get label => switch (this) {
        VoiceAudioOutput.speaker => 'Altavoz',
        VoiceAudioOutput.earpiece => 'Auricular',
        VoiceAudioOutput.bluetooth => 'Bluetooth',
      };
}

/// Chooses the output and remembers Bruno's choice.
abstract class VoiceAudioRouter {
  /// A Bluetooth output (car, headset) is connected now.
  Future<bool> bluetoothAvailable();

  /// The phone has an earpiece (tablets do not).
  Future<bool> earpieceAvailable() async => true;

  /// Route the replies (and the microphone, for Bluetooth) there.
  Future<bool> apply(VoiceAudioOutput output);

  /// Equipo closed: back to the system default.
  Future<void> release();

  Future<VoiceAudioOutput?> readChoice();
  Future<void> writeChoice(VoiceAudioOutput output);
}

/// Default when Bruno never chose (or his choice is not available now):
/// Bluetooth when connected, else the loudspeaker — never the earpiece.
VoiceAudioOutput defaultVoiceOutput(
    {required bool bluetooth, VoiceAudioOutput? remembered}) {
  if (remembered == VoiceAudioOutput.bluetooth && !bluetooth) {
    return VoiceAudioOutput.speaker;
  }
  if (remembered != null) return remembered;
  return bluetooth ? VoiceAudioOutput.bluetooth : VoiceAudioOutput.speaker;
}

class AndroidVoiceAudioRouter implements VoiceAudioRouter {
  const AndroidVoiceAudioRouter();

  static const MethodChannel _channel =
      MethodChannel('codex_mobile_frontend/audio_focus');
  static const _key = 'voice_team_audio_output_v1';

  static bool get _android =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  Future<bool> bluetoothAvailable() async {
    if (!_android) return false;
    try {
      return await _channel.invokeMethod<bool>('bluetoothAudioConnected') ??
          false;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<bool> earpieceAvailable() async {
    if (!_android) return false;
    try {
      return await _channel.invokeMethod<bool>('earpieceAvailable') ?? true;
    } catch (_) {
      return true;
    }
  }

  @override
  Future<bool> apply(VoiceAudioOutput output) async {
    if (!_android) return false;
    try {
      return await _channel.invokeMethod<bool>('setAudioOutput', output.name) ??
          false;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<void> release() async {
    if (!_android) return;
    try {
      await _channel.invokeMethod<void>('releaseAudioOutput');
    } catch (_) {}
  }

  @override
  Future<VoiceAudioOutput?> readChoice() async {
    if (!_android) return null;
    try {
      final prefs = await SharedPreferences.getInstance();
      final name = prefs.getString(_key);
      return VoiceAudioOutput.values.where((o) => o.name == name).firstOrNull;
    } catch (_) {
      return null;
    }
  }

  @override
  Future<void> writeChoice(VoiceAudioOutput output) async {
    if (!_android) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_key, output.name);
    } catch (_) {}
  }
}

/// Keeps the replies on the chosen output while they play: Android forgets it
/// after a few seconds in which it believes the app is silent.
abstract class VoiceOutputHold {
  /// Before each phrase. Completes when the output is right (or after a short
  /// wait); costs nothing if it already is.
  Future<void> hold();

  /// Nothing else to say.
  Future<void> release();
}

class AndroidVoiceOutputHold implements VoiceOutputHold {
  const AndroidVoiceOutputHold();

  @override
  Future<void> hold() => _call('holdAudioOutput');
  @override
  Future<void> release() => _call('unholdAudioOutput');

  static Future<void> _call(String method) async {
    if (!AndroidVoiceAudioRouter._android) return;
    try {
      await AndroidVoiceAudioRouter._channel.invokeMethod<void>(method);
    } catch (_) {
      // The reply plays anyway.
    }
  }
}

/// Tests and non-Android: remembers in memory, routes nothing.
class MemoryVoiceAudioRouter implements VoiceAudioRouter {
  MemoryVoiceAudioRouter({this.bluetooth = false, this.choice, this.earpiece = true});

  bool bluetooth;
  bool earpiece;
  VoiceAudioOutput? choice;
  final List<VoiceAudioOutput> applied = <VoiceAudioOutput>[];
  int releases = 0;

  @override
  Future<bool> bluetoothAvailable() async => bluetooth;
  @override
  Future<bool> earpieceAvailable() async => earpiece;
  @override
  Future<bool> apply(VoiceAudioOutput output) async {
    applied.add(output);
    return true;
  }

  @override
  Future<void> release() async => releases++;
  @override
  Future<VoiceAudioOutput?> readChoice() async => choice;
  @override
  Future<void> writeChoice(VoiceAudioOutput output) async => choice = output;
}
