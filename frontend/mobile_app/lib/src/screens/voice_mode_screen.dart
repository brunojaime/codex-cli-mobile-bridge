import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../services/android_audio_focus_controller.dart';
import '../services/delegated_notice_preference.dart';
import '../services/voice_mode_controller.dart';

/// Modo voz: pantalla única, sin elegir chats. Hablás, responde el rol.
class VoiceModeScreen extends StatefulWidget {
  const VoiceModeScreen({
    super.key,
    required this.controllerFactory,
    this.keepScreenOn = true,
    this.noticePreference,
  });

  final VoiceModeController Function() controllerFactory;
  final bool keepScreenOn;

  /// How notices about delegated work open (voice or written chat).
  final DelegatedNoticePreference? noticePreference;

  @override
  State<VoiceModeScreen> createState() => _VoiceModeScreenState();
}

class _VoiceModeScreenState extends State<VoiceModeScreen>
    with SingleTickerProviderStateMixin {
  late final VoiceModeController _controller;
  late final AnimationController _pulse;
  DelegatedNoticeMode? _noticeMode;

  @override
  void initState() {
    super.initState();
    final preference = widget.noticePreference;
    if (preference != null) {
      unawaited(preference.read().then((mode) {
        if (mounted) setState(() => _noticeMode = mode);
      }));
    }
    _controller = widget.controllerFactory();
    _pulse = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1600),
    )..repeat();
    if (widget.keepScreenOn) {
      unawaited(AndroidAudioFocusController.setKeepScreenOn(true).catchError((_) {}));
    }
    unawaited(_controller.start());
  }

  @override
  void dispose() {
    if (widget.keepScreenOn) {
      unawaited(AndroidAudioFocusController.setKeepScreenOn(false).catchError((_) {}));
    }
    _pulse.dispose();
    _controller.dispose();
    super.dispose();
  }

  String _phaseLabel(VoiceModeController c) {
    switch (c.phase) {
      case VoicePhase.starting:
        return 'Conectando…';
      case VoicePhase.listening:
        return c.statusText ?? 'Te escucho';
      case VoicePhase.sending:
        return 'Mandando…';
      case VoicePhase.thinking:
        return c.statusText ?? 'Pensando…';
      case VoicePhase.speaking:
        return 'Hablando';
      case VoicePhase.paused:
        return '${c.statusText ?? 'Micrófono apagado'} · tocá para seguir';
      case VoicePhase.error:
        return c.statusText ?? 'Algo falló · tocá para reintentar';
    }
  }

  @override
  Widget build(BuildContext context) {
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light,
      child: Scaffold(
        backgroundColor: const Color(0xFF0B0F1A),
        body: AnimatedBuilder(
          animation: Listenable.merge(<Listenable>[_controller, _pulse]),
          builder: (context, _) {
            final c = _controller;
            final role = c.activeRole;
            final color = role?.color ?? const Color(0xFF4F8DFD);
            return SafeArea(
              child: Semantics(
                label: 'Modo voz',
                child: GestureDetector(
                  key: const ValueKey('voice-mode-tap-area'),
                  behavior: HitTestBehavior.opaque,
                  onTap: () => unawaited(c.tap()),
                  child: Column(
                    children: <Widget>[
                      const SizedBox(height: 12),
                      _RoleChips(controller: c),
                      if (_noticeMode != null)
                        _NoticeModeSwitch(
                          mode: _noticeMode!,
                          onChanged: (mode) {
                            setState(() => _noticeMode = mode);
                            unawaited(widget.noticePreference?.write(mode));
                          },
                        ),
                      const Spacer(),
                      Text(
                        role?.name ?? '',
                        key: const ValueKey('voice-mode-role-name'),
                        style: TextStyle(
                          color: color,
                          fontSize: 30,
                          fontWeight: FontWeight.w700,
                          letterSpacing: 0.5,
                        ),
                      ),
                      const SizedBox(height: 28),
                      _Orb(
                        color: color,
                        phase: c.phase,
                        level: c.inputLevel,
                        t: _pulse.value,
                      ),
                      const SizedBox(height: 28),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 32),
                        child: Text(
                          _phaseLabel(c),
                          key: const ValueKey('voice-mode-status'),
                          textAlign: TextAlign.center,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(color: Colors.white70, fontSize: 17),
                        ),
                      ),
                      const SizedBox(height: 16),
                      if ((c.liveHeard ?? c.lastHeard) != null)
                        _Caption(
                          key: const ValueKey('voice-mode-heard'),
                          label: 'Vos',
                          text: c.liveHeard ?? c.lastHeard!,
                        ),
                      if (c.lastReply != null)
                        _Caption(label: role?.name ?? '', text: c.lastReply!),
                      const Spacer(),
                      Padding(
                        padding: const EdgeInsets.only(bottom: 24),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                          children: <Widget>[
                            _BigButton(
                              key: const ValueKey('voice-mode-mute'),
                              icon: c.muted ? Icons.mic_off : Icons.mic,
                              label: c.muted ? 'Activar' : 'Silenciar',
                              onTap: () => unawaited(c.toggleMute()),
                            ),
                            _BigButton(
                              key: const ValueKey('voice-mode-close'),
                              icon: Icons.close,
                              label: 'Salir',
                              onTap: () => Navigator.of(context).maybePop(),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

/// «Avisos en voz»: the same preference «Escuchar» / «Leer» set from a
/// notification. On: a tapped notice opens here and is said aloud; off: it
/// opens the written chat.
class _NoticeModeSwitch extends StatelessWidget {
  const _NoticeModeSwitch({required this.mode, required this.onChanged});

  final DelegatedNoticeMode mode;
  final ValueChanged<DelegatedNoticeMode> onChanged;

  @override
  Widget build(BuildContext context) {
    final voice = mode == DelegatedNoticeMode.voice;
    return Padding(
      padding: const EdgeInsets.fromLTRB(24, 8, 16, 0),
      child: MergeSemantics(
        child: Row(
          children: <Widget>[
            Icon(voice ? Icons.record_voice_over : Icons.chat_bubble_outline,
                color: Colors.white60, size: 20),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                voice
                    ? 'Avisos de trabajos: escucharlos'
                    : 'Avisos de trabajos: leerlos en el chat',
                key: const ValueKey('voice-notice-mode-label'),
                style: const TextStyle(color: Colors.white70, fontSize: 14),
              ),
            ),
            Switch(
              key: const ValueKey('voice-notice-mode-switch'),
              value: voice,
              onChanged: (on) => onChanged(
                  on ? DelegatedNoticeMode.voice : DelegatedNoticeMode.text),
            ),
          ],
        ),
      ),
    );
  }
}

class _RoleChips extends StatelessWidget {
  const _RoleChips({required this.controller});

  final VoiceModeController controller;

  @override
  Widget build(BuildContext context) {
    final roles = controller.roles;
    if (roles.isEmpty) return const SizedBox(height: 40);
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.symmetric(horizontal: 12),
      child: Row(
        children: <Widget>[
          for (final role in roles)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 4),
              child: ChoiceChip(
                key: ValueKey('voice-role-${role.id}'),
                label: Text(role.name),
                selected: controller.selectedRoleId == role.id,
                selectedColor: role.color.withValues(alpha: 0.35),
                backgroundColor: Colors.white10,
                labelStyle: const TextStyle(color: Colors.white),
                side: BorderSide(color: role.color.withValues(alpha: 0.6)),
                onSelected: (selected) =>
                    controller.selectRole(selected ? role.id : null),
              ),
            ),
        ],
      ),
    );
  }
}

class _Orb extends StatelessWidget {
  const _Orb({
    required this.color,
    required this.phase,
    required this.level,
    required this.t,
  });

  final Color color;
  final VoicePhase phase;
  final double level;
  final double t;

  @override
  Widget build(BuildContext context) {
    final wave = math.sin(t * 2 * math.pi);
    double scale;
    switch (phase) {
      case VoicePhase.listening:
        scale = 1 + level * 0.35;
      case VoicePhase.speaking:
        scale = 1.05 + wave * 0.08;
      case VoicePhase.thinking:
      case VoicePhase.sending:
        scale = 0.95 + wave * 0.04;
      default:
        scale = 0.9;
    }
    final dim = phase == VoicePhase.paused || phase == VoicePhase.error;
    return Transform.scale(
      scale: scale,
      child: Container(
        width: 190,
        height: 190,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          gradient: RadialGradient(
            colors: <Color>[
              color.withValues(alpha: dim ? 0.25 : 0.95),
              color.withValues(alpha: dim ? 0.1 : 0.45),
              Colors.transparent,
            ],
            stops: const <double>[0.0, 0.65, 1.0],
          ),
          boxShadow: <BoxShadow>[
            BoxShadow(
              color: color.withValues(alpha: dim ? 0.1 : 0.45),
              blurRadius: 60,
              spreadRadius: 6,
            ),
          ],
        ),
      ),
    );
  }
}

class _Caption extends StatelessWidget {
  const _Caption({super.key, required this.label, required this.text});

  final String label;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 4),
      child: Text.rich(
        TextSpan(children: <InlineSpan>[
          TextSpan(
            text: '$label: ',
            style: const TextStyle(color: Colors.white54, fontWeight: FontWeight.w600),
          ),
          TextSpan(text: text, style: const TextStyle(color: Colors.white38)),
        ]),
        maxLines: 3,
        overflow: TextOverflow.ellipsis,
        textAlign: TextAlign.center,
      ),
    );
  }
}

class _BigButton extends StatelessWidget {
  const _BigButton({
    super.key,
    required this.icon,
    required this.label,
    required this.onTap,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Material(
          color: Colors.white12,
          shape: const CircleBorder(),
          child: InkWell(
            customBorder: const CircleBorder(),
            onTap: onTap,
            child: Padding(
              padding: const EdgeInsets.all(22),
              child: Icon(icon, color: Colors.white, size: 34, semanticLabel: label),
            ),
          ),
        ),
        const SizedBox(height: 8),
        Text(label, style: const TextStyle(color: Colors.white70)),
      ],
    );
  }
}
