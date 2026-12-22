import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'api_client.dart';
import 'team_bridges.dart';
import 'voice_mode_adapters.dart';
import 'voice_mode_controller.dart';

/// Android Auto: the voice conversation with a role as a phone call. The call
/// itself (Telecom, car audio, notification) is native; the conversation is the
/// same voice mode, running in a headless engine started by the call service.
class CarCall {
  static const MethodChannel channel = MethodChannel('codex_mobile_frontend/car_call');

  static bool get supported => !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  /// Starts the call from the phone; Android Auto picks it up as an ongoing
  /// call. It goes on at [place], the machine of the conversation on screen.
  static Future<bool> start(
      {required String roleId, String? roleLabel, TeamPlace? place}) async {
    if (!supported) return false;
    try {
      return await channel.invokeMethod<bool>(
              'startCall', {
            'role_id': roleId,
            if (roleLabel != null) 'role_label': roleLabel,
            // Only a backup Bruno picked; the home is what the call uses anyway.
            if (place != null && !place.home) ...{
              'bridge': place.url,
              'bridge_name': place.name,
            },
          }) ??
          false;
    } catch (_) {
      return false;
    }
  }
}

/// Status line of the call notification for each phase.
String carCallStatus(VoiceModeController controller) {
  switch (controller.phase) {
    case VoicePhase.listening:
      return 'Te escucho';
    case VoicePhase.sending:
    case VoicePhase.thinking:
      return 'Pensando…';
    case VoicePhase.speaking:
      return 'Hablando';
    case VoicePhase.paused:
      return 'Micrófono silenciado';
    case VoicePhase.error:
      return controller.statusText ?? 'Problema con el Bridge';
    case VoicePhase.starting:
      return 'Conectando…';
  }
}

/// What the call screens show: status, what Bruno is saying (or said last),
/// the role's last answer and whether the microphone is off.
Map<String, Object?> carCallState(VoiceModeController controller) {
  final role = controller.activeRole;
  // Quick answers the role proposed ([[opciones: …]]): buttons on the phone
  // call screen and in the car. The line itself is never read aloud.
  final options = controller.decisionLine?.options ?? const <String>[];
  return <String, Object?>{
    'status': controller.phase == VoicePhase.listening &&
            (controller.statusText?.startsWith('No escuché') ?? false)
        ? controller.statusText
        : carCallStatus(controller),
    'heard': controller.liveHeard ?? controller.lastHeard,
    'reply': controller.lastReply,
    'muted': controller.muted,
    // One line per option (a plain string keeps the change check simple).
    'options': options.join('\n'),
    if (role != null) 'role': role.name,
    if (role != null) 'role_id': role.id,
  };
}

/// Runs one call: started by the native call service, ended by it (hang up in
/// the car, on the phone or the notification) or when the Bridge cannot be used.
class CarCallSession {
  CarCallSession({
    MethodChannel? channel,
    VoiceModeController Function(String bridge, String roleId)? controllerFactory,
    Future<bool> Function(String bridge)? reachable,
  })  : _channel = channel ?? CarCall.channel,
        _reachable = reachable ?? teamBridgeAnswers,
        _factory = controllerFactory ?? _defaultController;

  final MethodChannel _channel;
  final Future<bool> Function(String bridge) _reachable;
  final VoiceModeController Function(String bridge, String roleId) _factory;
  VoiceModeController? _controller;
  String? _lastStatus;
  Map<String, Object?>? _lastState;
  bool _ended = false;

  static VoiceModeController _defaultController(String bridge, String roleId) =>
      VoiceModeController(
        backend: ApiVoiceBackend(ApiClient(baseUrl: bridge)),
        microphone: RecordVoiceMicrophone(callMode: true),
        speaker: AudioPlayerVoiceSpeaker(callAudio: true),
        cue: ChimeVoiceCue(callAudio: true),
        // First the role's pending results, then it listens.
        announceNoticesOnStart: true,
        // Talking over the reply cuts it, as on the phone.
        bargeIn: true,
        initialRoleId: roleId,
        // The call shows one conversation with the team, not a chat per role.
        separateChats: false,
      )..dropMode = 'call';

  VoiceModeController? get controller => _controller;

  Future<void> run() async {
    _channel.setMethodCallHandler(_onNative);
    final args = await _channel.invokeMapMethod<String, dynamic>('callArgs');
    final bridge = args?['bridge'] as String?;
    final roleId = args?['role_id'] as String?;
    if (bridge == null || roleId == null) {
      await _channel.invokeMethod<void>('failed', 'Falta elegir el Bridge en el teléfono.');
      return;
    }
    if (!await _reachable(bridge)) {
      // It never tries another machine: Bruno picks it.
      if (_ended) return;
      await _channel.invokeMethod<void>('failed',
          teamNotAnswering(args?['bridge_name'] as String? ?? 'máquina de Equipo'));
      return;
    }
    if (_ended) return;
    final controller = _factory(bridge, roleId);
    _controller = controller;
    controller.addListener(_onChange);
    await controller.start();
    if (controller.phase == VoicePhase.error && !_ended) {
      await _channel.invokeMethod<void>(
          'failed', controller.statusText ?? 'No pude conectar con el Bridge.');
    }
  }

  void _onChange() {
    final controller = _controller;
    if (controller == null || _ended) return;
    final status = carCallStatus(controller);
    // The phone call screen (and the car screen) show this.
    final state = carCallState(controller);
    if (!mapEquals(state, _lastState)) {
      _lastState = state;
      unawaited(_channel.invokeMethod<void>('state', state).catchError((_) {}));
    }
    if (status == _lastStatus) return;
    _lastStatus = status;
    unawaited(_channel.invokeMethod<void>('status', status).catchError((_) {}));
  }

  Future<dynamic> _onNative(MethodCall call) async {
    final controller = _controller;
    switch (call.method) {
      case 'hangup':
        _end();
        return null;
      case 'mute':
        // Mute in the car (or Bluetooth): also sends what was said.
        final muted = call.arguments == true;
        if (controller != null && controller.muted != muted) {
          await controller.toggleMute();
        }
        return null;
      case 'toggleMute':
        await controller?.toggleMute();
        return null;
      case 'send':
        // «Enviar» on the phone call screen, the notification or the car.
        await controller?.sendNow();
        return null;
      case 'option':
        // A quick answer tapped on the phone call screen or in the car:
        // exactly as if Bruno said it.
        final text = call.arguments as String?;
        final line = controller?.decisionLine;
        if (controller != null && line != null && text != null &&
            line.options.contains(text)) {
          await controller.chooseOption(line, text);
        }
        return null;
      case 'switchRole':
        final role = (call.arguments as Map?)?['role_id'] as String?;
        if (controller != null && role != null) controller.selectRole(role);
        return null;
    }
    return null;
  }

  void _end() {
    if (_ended) return;
    _ended = true;
    final controller = _controller;
    _controller = null;
    controller?.removeListener(_onChange);
    controller?.dispose();
  }
}
