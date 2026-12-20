import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'package:shared_preferences/shared_preferences.dart';

import '../models/voice_mode.dart';
import '../services/android_audio_focus_controller.dart';
import '../services/delegated_notice_preference.dart';
import '../services/voice_mode_controller.dart';

/// Remembers whether Bruno last talked or typed to the team.
abstract class VoiceInputModeStore {
  Future<VoiceInputMode> read();
  Future<void> write(VoiceInputMode mode);
}

class SharedPrefsVoiceInputModeStore implements VoiceInputModeStore {
  const SharedPrefsVoiceInputModeStore();
  static const _key = 'voice_team_input_mode_v1';

  @override
  Future<VoiceInputMode> read() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      return prefs.getString(_key) == 'text'
          ? VoiceInputMode.text
          : VoiceInputMode.voice;
    } catch (_) {
      return VoiceInputMode.voice;
    }
  }

  @override
  Future<void> write(VoiceInputMode mode) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_key, mode == VoiceInputMode.text ? 'text' : 'voice');
    } catch (_) {}
  }
}

class MemoryVoiceInputModeStore implements VoiceInputModeStore {
  MemoryVoiceInputModeStore([this.mode = VoiceInputMode.voice]);
  VoiceInputMode mode;
  @override
  Future<VoiceInputMode> read() async => mode;
  @override
  Future<void> write(VoiceInputMode value) async => mode = value;
}

/// Equipo: una sola pantalla para hablar o escribir con todos los roles y
/// escuchar o leer lo que responden. Sin elegir chats: responde el rol.
class VoiceModeScreen extends StatefulWidget {
  const VoiceModeScreen({
    super.key,
    required this.controllerFactory,
    this.keepScreenOn = true,
    this.noticePreference,
    this.inputModeStore = const SharedPrefsVoiceInputModeStore(),
    this.bluetoothProbe = AndroidAudioFocusController.bluetoothAudioConnected,
    this.bluetoothEvery = const Duration(seconds: 4),
    this.forceListen = false,
  });

  final VoiceModeController Function() controllerFactory;
  final bool keepScreenOn;

  /// «Escuchar» / «Leer»: also how notices about delegated work open.
  final DelegatedNoticePreference? noticePreference;
  final VoiceInputModeStore inputModeStore;

  /// When the car (any Bluetooth audio) connects: voice and listen.
  final Future<bool> Function() bluetoothProbe;
  final Duration bluetoothEvery;

  /// Opened from «Escuchar» on a notification.
  final bool forceListen;

  @override
  State<VoiceModeScreen> createState() => _VoiceModeScreenState();
}

class _VoiceModeScreenState extends State<VoiceModeScreen>
    with SingleTickerProviderStateMixin {
  late final VoiceModeController _controller;
  late final AnimationController _pulse;
  final TextEditingController _text = TextEditingController();
  Timer? _bluetoothTimer;
  bool _bluetooth = false;

  @override
  void initState() {
    super.initState();
    _controller = widget.controllerFactory();
    _pulse = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1600),
    )..repeat();
    if (widget.keepScreenOn) {
      unawaited(AndroidAudioFocusController.setKeepScreenOn(true).catchError((_) {}));
    }
    unawaited(_open());
  }

  Future<void> _open() async {
    try {
      final input = await widget.inputModeStore.read();
      await _controller.setInputMode(input);
      final notice = await widget.noticePreference?.read();
      if (notice != null && !widget.forceListen) {
        await _controller.setOutputMode(notice == DelegatedNoticeMode.voice
            ? VoiceOutputMode.listen
            : VoiceOutputMode.read);
      }
      _bluetooth = await widget.bluetoothProbe().catchError((_) => false);
      if (_bluetooth) await _carMode();
    } catch (_) {}
    if (!mounted) return;
    await _controller.start();
    _bluetoothTimer = Timer.periodic(widget.bluetoothEvery, (_) async {
      final now = await widget.bluetoothProbe().catchError((_) => false);
      if (now && !_bluetooth && mounted) await _carMode();
      _bluetooth = now;
    });
  }

  /// In the car: talk and listen, without touching the screen.
  Future<void> _carMode() async {
    await _setInput(VoiceInputMode.voice);
    await _setOutput(VoiceOutputMode.listen);
  }

  Future<void> _setInput(VoiceInputMode mode) async {
    await _controller.setInputMode(mode);
    unawaited(widget.inputModeStore.write(mode));
  }

  Future<void> _setOutput(VoiceOutputMode mode) async {
    await _controller.setOutputMode(mode);
    unawaited(widget.noticePreference?.write(mode == VoiceOutputMode.listen
        ? DelegatedNoticeMode.voice
        : DelegatedNoticeMode.text));
  }

  @override
  void dispose() {
    _bluetoothTimer?.cancel();
    if (widget.keepScreenOn) {
      unawaited(AndroidAudioFocusController.setKeepScreenOn(false).catchError((_) {}));
    }
    _text.dispose();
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
        if (c.typing) return c.statusText ?? 'Escribí tu mensaje';
        return '${c.statusText ?? 'Micrófono apagado'} · tocá para seguir';
      case VoicePhase.error:
        return c.statusText ?? 'Algo falló · tocá para reintentar';
    }
  }

  Future<void> _showPending() async {
    unawaited(_controller.refreshResults());
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: const Color(0xFF141A2A),
      shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(18))),
      builder: (context) => PendingResultsSheet(controller: _controller),
    );
  }

  void _send() {
    final text = _text.text;
    if (text.trim().isEmpty) return;
    _text.clear();
    unawaited(_controller.sendText(text));
  }

  @override
  Widget build(BuildContext context) {
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light,
      child: Scaffold(
        backgroundColor: const Color(0xFF0B0F1A),
        resizeToAvoidBottomInset: true,
        body: AnimatedBuilder(
          animation: Listenable.merge(<Listenable>[_controller, _pulse]),
          builder: (context, _) {
            final c = _controller;
            final role = c.activeRole;
            final color = role?.color ?? const Color(0xFF4F8DFD);
            return SafeArea(
              child: Semantics(
                label: 'Equipo',
                child: Column(
                  children: <Widget>[
                    const SizedBox(height: 12),
                    _RoleChips(controller: c),
                    _ModeToggles(
                      input: c.inputMode,
                      output: c.outputMode,
                      onInput: (m) => unawaited(_setInput(m)),
                      onOutput: (m) => unawaited(_setOutput(m)),
                    ),
                    if (c.resultsSupported)
                      _NoticeBar(
                        mode: c.noticeMode,
                        pending: c.results.length,
                        onMode: (m) => unawaited(c.setNoticeMode(m)),
                        onPending: () => unawaited(_showPending()),
                      ),
                    GestureDetector(
                      key: const ValueKey('voice-mode-tap-area'),
                      behavior: HitTestBehavior.opaque,
                      onTap: () => unawaited(c.tap()),
                      child: Column(
                        children: <Widget>[
                          const SizedBox(height: 8),
                          Text(
                            role?.name ?? '',
                            key: const ValueKey('voice-mode-role-name'),
                            style: TextStyle(
                              color: color,
                              fontSize: c.typing ? 20 : 26,
                              fontWeight: FontWeight.w700,
                              letterSpacing: 0.5,
                            ),
                          ),
                          if (!c.typing) ...<Widget>[
                            const SizedBox(height: 18),
                            _Orb(
                              color: color,
                              phase: c.phase,
                              level: c.inputLevel,
                              t: _pulse.value,
                              size: 130,
                            ),
                            const SizedBox(height: 18),
                          ] else
                            const SizedBox(height: 6),
                          Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 32),
                            child: Text(
                              _phaseLabel(c),
                              key: const ValueKey('voice-mode-status'),
                              textAlign: TextAlign.center,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                  color: Colors.white70, fontSize: 16),
                            ),
                          ),
                          if (c.liveHeard != null)
                            _Caption(
                              key: const ValueKey('voice-mode-heard'),
                              label: 'Vos',
                              text: c.liveHeard!,
                            ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 8),
                    Expanded(child: _Conversation(lines: c.lines, roles: c.roles)),
                    if (c.typing)
                      _Composer(controller: _text, onSend: _send,
                          onClose: () => Navigator.of(context).maybePop())
                    else
                      Padding(
                        padding: const EdgeInsets.only(bottom: 16, top: 8),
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
            );
          },
        ),
      ),
    );
  }
}

/// «Voz / Texto» for how Bruno talks, «Escuchar / Leer» for the answers.
class _ModeToggles extends StatelessWidget {
  const _ModeToggles({
    required this.input,
    required this.output,
    required this.onInput,
    required this.onOutput,
  });

  final VoiceInputMode input;
  final VoiceOutputMode output;
  final ValueChanged<VoiceInputMode> onInput;
  final ValueChanged<VoiceOutputMode> onOutput;

  @override
  Widget build(BuildContext context) {
    final style = ButtonStyle(
      foregroundColor: WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.selected) ? Colors.white : Colors.white60),
      backgroundColor: WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.selected) ? Colors.white24 : Colors.transparent),
      side: const WidgetStatePropertyAll(BorderSide(color: Colors.white24)),
      visualDensity: VisualDensity.compact,
    );
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 0),
      child: Wrap(
        alignment: WrapAlignment.center,
        spacing: 12,
        runSpacing: 8,
        children: <Widget>[
          SegmentedButton<VoiceInputMode>(
            key: const ValueKey('voice-input-mode'),
            style: style,
            showSelectedIcon: false,
            segments: const <ButtonSegment<VoiceInputMode>>[
              ButtonSegment(value: VoiceInputMode.voice,
                  icon: Icon(Icons.mic), label: Text('Voz')),
              ButtonSegment(value: VoiceInputMode.text,
                  icon: Icon(Icons.keyboard), label: Text('Texto')),
            ],
            selected: <VoiceInputMode>{input},
            onSelectionChanged: (s) => onInput(s.first),
          ),
          SegmentedButton<VoiceOutputMode>(
            key: const ValueKey('voice-output-mode'),
            style: style,
            showSelectedIcon: false,
            segments: const <ButtonSegment<VoiceOutputMode>>[
              ButtonSegment(value: VoiceOutputMode.listen,
                  icon: Icon(Icons.volume_up), label: Text('Escuchar')),
              ButtonSegment(value: VoiceOutputMode.read,
                  icon: Icon(Icons.chrome_reader_mode), label: Text('Leer')),
            ],
            selected: <VoiceOutputMode>{output},
            onSelectionChanged: (s) => onOutput(s.first),
          ),
        ],
      ),
    );
  }
}

const Map<VoiceNoticeMode, String> _noticeModeHelp = <VoiceNoticeMode, String>{
  VoiceNoticeMode.auto: 'Cuando termina una ejecución te la cuentan enseguida.',
  VoiceNoticeMode.semi: 'Te preguntan si querés verla; si decís que no, queda pendiente.',
  VoiceNoticeMode.manual: 'Sólo aparece en Pendientes; la abrís cuando quieras.',
};

/// «Avisos: Auto / Semi / Manual» and the «Pendientes» button.
class _NoticeBar extends StatelessWidget {
  const _NoticeBar({
    required this.mode,
    required this.pending,
    required this.onMode,
    required this.onPending,
  });

  final VoiceNoticeMode mode;
  final int pending;
  final ValueChanged<VoiceNoticeMode> onMode;
  final VoidCallback onPending;

  @override
  Widget build(BuildContext context) {
    final style = ButtonStyle(
      foregroundColor: WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.selected) ? Colors.white : Colors.white60),
      backgroundColor: WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.selected) ? Colors.white24 : Colors.transparent),
      side: const WidgetStatePropertyAll(BorderSide(color: Colors.white24)),
      visualDensity: VisualDensity.compact,
    );
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
      child: Wrap(
        alignment: WrapAlignment.center,
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 12,
        runSpacing: 8,
        children: <Widget>[
          Tooltip(
            message: _noticeModeHelp[mode]!,
            child: SegmentedButton<VoiceNoticeMode>(
              key: const ValueKey('voice-notice-mode'),
              style: style,
              showSelectedIcon: false,
              segments: const <ButtonSegment<VoiceNoticeMode>>[
                ButtonSegment(value: VoiceNoticeMode.auto,
                    icon: Icon(Icons.bolt), label: Text('Auto')),
                ButtonSegment(value: VoiceNoticeMode.semi,
                    icon: Icon(Icons.help_outline), label: Text('Semi')),
                ButtonSegment(value: VoiceNoticeMode.manual,
                    icon: Icon(Icons.list_alt), label: Text('Manual')),
              ],
              selected: <VoiceNoticeMode>{mode},
              onSelectionChanged: (s) => onMode(s.first),
            ),
          ),
          Badge(
            isLabelVisible: pending > 0,
            label: Text('$pending'),
            child: OutlinedButton.icon(
              key: const ValueKey('voice-pending-button'),
              onPressed: onPending,
              style: OutlinedButton.styleFrom(
                foregroundColor: pending > 0 ? Colors.white : Colors.white60,
                side: const BorderSide(color: Colors.white24),
                visualDensity: VisualDensity.compact,
              ),
              icon: const Icon(Icons.inbox_outlined, size: 18),
              label: const Text('Pendientes'),
            ),
          ),
        ],
      ),
    );
  }
}

/// Pending results of executions: tap one to see it and tell its role what to do.
class PendingResultsSheet extends StatefulWidget {
  const PendingResultsSheet({super.key, required this.controller});

  final VoiceModeController controller;

  @override
  State<PendingResultsSheet> createState() => _PendingResultsSheetState();
}

class _PendingResultsSheetState extends State<PendingResultsSheet> {
  String? _expanded;
  final TextEditingController _text = TextEditingController();

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  Future<void> _open(VoiceResult result) async {
    final text = _text.text;
    _text.clear();
    Navigator.of(context).maybePop();
    await widget.controller.openResult(result, text: text);
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: widget.controller,
      builder: (context, _) {
        final c = widget.controller;
        final items = c.results;
        final height = MediaQuery.sizeOf(context).height * 0.75;
        return Padding(
          padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
          child: SizedBox(
            height: height,
            child: Column(
              children: <Widget>[
                const SizedBox(height: 10),
                Container(width: 40, height: 4,
                    decoration: BoxDecoration(color: Colors.white24,
                        borderRadius: BorderRadius.circular(2))),
                const Padding(
                  padding: EdgeInsets.fromLTRB(16, 12, 16, 4),
                  child: Text('Pendientes',
                      style: TextStyle(color: Colors.white, fontSize: 18,
                          fontWeight: FontWeight.w700)),
                ),
                Expanded(
                  child: items.isEmpty
                      ? const Center(
                          child: Text('No hay resultados pendientes',
                              key: ValueKey('voice-pending-empty'),
                              style: TextStyle(color: Colors.white54)))
                      : ListView.builder(
                          key: const ValueKey('voice-pending-list'),
                          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                          itemCount: items.length,
                          itemBuilder: (context, i) =>
                              _resultTile(context, c, items[i]),
                        ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _resultTile(BuildContext context, VoiceModeController c, VoiceResult r) {
    final role = c.roles.where((x) => x.id == r.roleId).firstOrNull;
    final accent = role?.color ?? const Color(0xFF4F8DFD);
    final open = _expanded == r.id;
    final icon = switch (r.kind) {
      'decision' => Icons.help_outline,
      'stopped' => Icons.pause_circle_outline,
      'failed' => Icons.error_outline,
      _ => Icons.check_circle_outline,
    };
    return Card(
      key: ValueKey('voice-result-${r.id}'),
      color: Colors.white10,
      margin: const EdgeInsets.symmetric(vertical: 5),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14),
          side: BorderSide(color: accent.withValues(alpha: 0.5))),
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: () => setState(() => _expanded = open ? null : r.id),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(children: <Widget>[
                Icon(icon, color: accent, size: 20),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(r.projectName,
                      style: const TextStyle(color: Colors.white, fontSize: 16,
                          fontWeight: FontWeight.w600)),
                ),
                Text('${role?.name ?? ''} · ${r.statusLabel}',
                    style: TextStyle(color: accent, fontSize: 12)),
              ]),
              if (r.summary.isNotEmpty) ...<Widget>[
                const SizedBox(height: 6),
                Text(r.summary,
                    maxLines: open ? null : 2,
                    overflow: open ? null : TextOverflow.ellipsis,
                    style: const TextStyle(color: Colors.white70)),
              ],
              if (open) ...<Widget>[
                if (r.request.isNotEmpty) ...<Widget>[
                  const SizedBox(height: 10),
                  const Text('Lo que se mandó',
                      style: TextStyle(color: Colors.white54, fontSize: 12)),
                  Text(r.request, style: const TextStyle(color: Colors.white70)),
                ],
                if (r.content.isNotEmpty) ...<Widget>[
                  const SizedBox(height: 10),
                  const Text('Lo que respondió',
                      style: TextStyle(color: Colors.white54, fontSize: 12)),
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxHeight: 220),
                    child: SingleChildScrollView(
                      child: SelectableText(r.content,
                          style: const TextStyle(color: Colors.white, fontSize: 14)),
                    ),
                  ),
                ],
                const SizedBox(height: 10),
                TextField(
                  key: const ValueKey('voice-result-text'),
                  controller: _text,
                  minLines: 1,
                  maxLines: 4,
                  style: const TextStyle(color: Colors.white),
                  decoration: InputDecoration(
                    hintText: '¿Qué hacemos? (opcional)',
                    hintStyle: const TextStyle(color: Colors.white38),
                    filled: true,
                    fillColor: Colors.white10,
                    border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(12),
                        borderSide: BorderSide.none),
                  ),
                ),
                const SizedBox(height: 8),
                Row(
                  mainAxisAlignment: MainAxisAlignment.end,
                  children: <Widget>[
                    TextButton(
                      key: const ValueKey('voice-result-archive'),
                      onPressed: () => unawaited(c.archiveResult(r)),
                      child: const Text('Archivar',
                          style: TextStyle(color: Colors.white60)),
                    ),
                    const SizedBox(width: 8),
                    FilledButton.icon(
                      key: const ValueKey('voice-result-open'),
                      style: FilledButton.styleFrom(backgroundColor: accent),
                      onPressed: () => unawaited(_open(r)),
                      icon: const Icon(Icons.forum_outlined, size: 18),
                      label: Text('Verlo con ${role?.name ?? 'el equipo'}'),
                    ),
                  ],
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

/// The written conversation, newest at the bottom.
class _Conversation extends StatelessWidget {
  const _Conversation({required this.lines, required this.roles});

  final List<VoiceLine> lines;
  final List<VoiceRole> roles;

  @override
  Widget build(BuildContext context) {
    if (lines.isEmpty) return const SizedBox.shrink();
    final items = lines.reversed.toList();
    return ListView.builder(
      key: const ValueKey('voice-conversation'),
      reverse: true,
      padding: const EdgeInsets.symmetric(horizontal: 14),
      itemCount: items.length,
      itemBuilder: (context, i) {
        final line = items[i];
        final role = roles.where((r) => r.id == line.roleId).firstOrNull;
        final mine = line.fromBruno;
        final accent = role?.color ?? const Color(0xFF4F8DFD);
        return Align(
          alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
          child: Container(
            margin: const EdgeInsets.symmetric(vertical: 4),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            constraints: BoxConstraints(
                maxWidth: MediaQuery.sizeOf(context).width * 0.82),
            decoration: BoxDecoration(
              color: mine ? Colors.white12 : accent.withValues(alpha: 0.16),
              borderRadius: BorderRadius.circular(14),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                if (!mine)
                  Text(line.speaker,
                      style: TextStyle(
                          color: accent, fontSize: 12, fontWeight: FontWeight.w700)),
                SelectableText(line.text,
                    style: const TextStyle(color: Colors.white, fontSize: 15)),
              ],
            ),
          ),
        );
      },
    );
  }
}

class _Composer extends StatelessWidget {
  const _Composer({required this.controller, required this.onSend, required this.onClose});

  final TextEditingController controller;
  final VoidCallback onSend;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 6, 8, 10),
      child: Row(
        children: <Widget>[
          IconButton(
            key: const ValueKey('voice-mode-close'),
            onPressed: onClose,
            icon: const Icon(Icons.close, color: Colors.white70, semanticLabel: 'Salir'),
          ),
          Expanded(
            child: TextField(
              key: const ValueKey('voice-text-input'),
              controller: controller,
              minLines: 1,
              maxLines: 5,
              textInputAction: TextInputAction.send,
              onSubmitted: (_) => onSend(),
              style: const TextStyle(color: Colors.white),
              decoration: InputDecoration(
                hintText: 'Escribile al equipo (nombrá a quién, si querés)',
                hintStyle: const TextStyle(color: Colors.white38),
                filled: true,
                fillColor: Colors.white10,
                border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(22),
                    borderSide: BorderSide.none),
                contentPadding:
                    const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              ),
            ),
          ),
          IconButton(
            key: const ValueKey('voice-text-send'),
            onPressed: onSend,
            icon: const Icon(Icons.send, color: Colors.white, semanticLabel: 'Mandar'),
          ),
        ],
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
    this.size = 190,
  });

  final Color color;
  final VoicePhase phase;
  final double level;
  final double t;
  final double size;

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
        width: size,
        height: size,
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
