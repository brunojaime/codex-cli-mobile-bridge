import 'dart:async';
import 'dart:math' as math;

import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'package:shared_preferences/shared_preferences.dart';

import '../models/slash_command.dart';
import '../models/voice_mode.dart';
import '../services/android_audio_focus_controller.dart';
import '../services/audio_note_recorder.dart';
import '../services/delegated_notice_preference.dart';
import '../services/voice_audio_output.dart';
import '../services/voice_mode_controller.dart';
import '../ui/app_theme.dart';
import '../widgets/pending_permissions.dart';
import '../widgets/chat_composer.dart';
import '../widgets/team_conversation.dart';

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
      await prefs.setString(
          _key, mode == VoiceInputMode.text ? 'text' : 'voice');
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

/// Remembers whether the controls panel is folded while reading.
abstract class VoiceControlsPanelStore {
  /// True (folded) unless Bruno opened it last time.
  Future<bool> readCollapsed();
  Future<void> writeCollapsed(bool collapsed);
}

class SharedPrefsVoiceControlsPanelStore implements VoiceControlsPanelStore {
  const SharedPrefsVoiceControlsPanelStore();
  static const _key = 'voice_team_read_panel_collapsed_v1';

  @override
  Future<bool> readCollapsed() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      return prefs.getBool(_key) ?? true;
    } catch (_) {
      return true;
    }
  }

  @override
  Future<void> writeCollapsed(bool collapsed) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setBool(_key, collapsed);
    } catch (_) {}
  }
}

class MemoryVoiceControlsPanelStore implements VoiceControlsPanelStore {
  MemoryVoiceControlsPanelStore([this.collapsed = true]);
  bool collapsed;
  @override
  Future<bool> readCollapsed() async => collapsed;
  @override
  Future<void> writeCollapsed(bool value) async => collapsed = value;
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
    this.panelStore = const SharedPrefsVoiceControlsPanelStore(),
    this.bluetoothProbe = AndroidAudioFocusController.bluetoothAudioConnected,
    this.bluetoothEvery = const Duration(seconds: 4),
    this.forceListen = false,
    this.onStartCall,
    this.audioRouter = const AndroidVoiceAudioRouter(),
    this.attachmentBaseUrl,
    this.onLinkTap,
    this.audioRecorderFactory = AudioNoteRecorder.new,
    this.drafts,
    this.header,
  });

  /// Permission to show, set by whoever handles the tap on its notice.
  static final ValueNotifier<String?> askedPermission =
      ValueNotifier<String?>(null);

  final VoiceModeController Function() controllerFactory;
  final bool keepScreenOn;

  /// «Escuchar» / «Leer»: also how notices about delegated work open.
  final DelegatedNoticePreference? noticePreference;
  final VoiceInputModeStore inputModeStore;

  /// Folded / open controls while reading (starts folded).
  final VoiceControlsPanelStore panelStore;

  /// When the car (any Bluetooth audio) connects: voice and listen.
  final Future<bool> Function() bluetoothProbe;
  final Duration bluetoothEvery;

  /// Opened from «Escuchar» on a notification.
  final bool forceListen;

  /// Android: continue the conversation as a call (Android Auto, Bluetooth).
  final Future<bool> Function(String roleId, String? roleLabel)? onStartCall;

  /// Where the replies sound outside the call (Altavoz, Auricular, Bluetooth).
  final VoiceAudioRouter audioRouter;

  /// Bridge of this chat: its photos are loaded from there.
  final String? attachmentBaseUrl;

  /// A link in a reply (a report opens in the file viewer). [sessionId]: the
  /// chat session it belongs to.
  final Future<void> Function(String target, String? sessionId)? onLinkTap;

  /// Voice notes of the composer.
  final AudioNoteRecorder Function() audioRecorderFactory;

  /// What Bruno left half written to each role; whoever opens the screen may
  /// keep it so it is still there next time.
  final Map<String, ComposerDraft>? drafts;

  /// Which machine this is, and what to do if it stops answering.
  final Widget? header;

  @override
  State<VoiceModeScreen> createState() => _VoiceModeScreenState();
}

class _VoiceModeScreenState extends State<VoiceModeScreen>
    with SingleTickerProviderStateMixin {
  late final VoiceModeController _controller;
  late final AnimationController _pulse;
  final TextEditingController _text = TextEditingController();
  late final Map<String, ComposerDraft> _drafts =
      widget.drafts ?? <String, ComposerDraft>{};
  Timer? _bluetoothTimer;
  bool _bluetooth = false;

  /// The controls (voz/texto, escuchar/leer, avisos) fold into one line;
  /// always folded when the screen opens, open only when Bruno unfolds them.
  bool _collapsed = true;

  /// Output of the spoken replies and what can be picked right now.
  VoiceAudioOutput _output = VoiceAudioOutput.speaker;
  bool _bluetoothOutput = false;
  bool _earpiece = true;

  @override
  void initState() {
    super.initState();
    _controller = widget.controllerFactory();
    _pulse = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1600),
    )..repeat();
    if (widget.keepScreenOn) {
      unawaited(
          AndroidAudioFocusController.setKeepScreenOn(true).catchError((_) {}));
    }
    unawaited(_open());
    VoiceModeScreen.askedPermission.addListener(_openAsked);
    WidgetsBinding.instance.addPostFrameCallback((_) => _openAsked());
  }

  Future<void> _open() async {
    // The output is picked alongside; it never holds the screen back.
    unawaited(_chooseOutput().catchError((_) {}));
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
    // The players set their audio mode when created: route again after them.
    unawaited(widget.audioRouter.apply(_output));
    _bluetoothTimer = Timer.periodic(widget.bluetoothEvery, (_) async {
      final now = await widget.bluetoothProbe().catchError((_) => false);
      if (now && !_bluetooth && mounted) await _carMode();
      _bluetooth = now;
      await _followBluetooth();
    });
  }

  /// Bruno's last choice if it can be used now; else Bluetooth when
  /// connected, else the loudspeaker (never the earpiece by default).
  Future<void> _chooseOutput() async {
    final router = widget.audioRouter;
    _bluetoothOutput = await router.bluetoothAvailable().catchError((_) => false);
    _earpiece = await router.earpieceAvailable().catchError((_) => true);
    var output = defaultVoiceOutput(
        bluetooth: _bluetoothOutput, remembered: await router.readChoice());
    if (output == VoiceAudioOutput.earpiece && !_earpiece) {
      output = VoiceAudioOutput.speaker;
    }
    _output = output;
    await router.apply(output);
    if (mounted) setState(() {});
  }

  /// The car or a headset connected (it takes the audio) or went away.
  Future<void> _followBluetooth() async {
    final available =
        await widget.audioRouter.bluetoothAvailable().catchError((_) => false);
    if (!mounted || available == _bluetoothOutput) return;
    _bluetoothOutput = available;
    if (available) {
      _output = VoiceAudioOutput.bluetooth;
    } else if (_output == VoiceAudioOutput.bluetooth) {
      _output = VoiceAudioOutput.speaker;
    }
    await widget.audioRouter.apply(_output);
    if (mounted) setState(() {});
  }

  Future<void> _pickOutput(VoiceAudioOutput output) async {
    setState(() => _output = output);
    unawaited(widget.audioRouter.writeChoice(output));
    await widget.audioRouter.apply(output);
  }

  /// In the car: talk and listen, without touching the screen.
  Future<void> _carMode() async {
    await _setInput(VoiceInputMode.voice);
    await _setOutput(VoiceOutputMode.listen);
    await _controller.unmute();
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
    VoiceModeScreen.askedPermission.removeListener(_openAsked);
    _bluetoothTimer?.cancel();
    unawaited(widget.audioRouter.release());
    if (widget.keepScreenOn) {
      unawaited(AndroidAudioFocusController.setKeepScreenOn(false)
          .catchError((_) {}));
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
        // Another role may be saying its notice over this chat.
        final talking = c.activeRole;
        return talking == null || talking.id == c.currentRoleId
            ? 'Hablando'
            : 'Habla ${talking.name}';
      case VoicePhase.paused:
        if (c.typing) return c.statusText ?? 'Escribí tu mensaje';
        return '${c.statusText ?? 'Micrófono apagado'} · tocá para seguir';
      case VoicePhase.error:
        return c.statusText ?? 'Algo falló · tocá para reintentar';
    }
  }

  void _togglePanel() {
    setState(() => _collapsed = !_collapsed);
  }

  /// «Texto · Leer · Semi · 3 pendientes (+2)»: what is on, in one line.
  String _summary(VoiceModeController c) {
    final parts = <String>[
      c.typing ? 'Texto' : 'Voz',
      c.reading ? 'Leer' : 'Escuchar',
    ];
    if (c.resultsSupported) {
      parts.add(switch (c.noticeMode) {
        VoiceNoticeMode.auto => 'Auto',
        VoiceNoticeMode.semi => 'Semi',
        VoiceNoticeMode.manual => 'Manual',
      });
      final mine = c.resultsFor(c.currentRoleId).length;
      final others = c.results.length - mine;
      // De este rol; entre paréntesis, los de los otros roles.
      final waiting = c.permissions.waiting.length;
      if (waiting > 0) {
        parts.add(waiting == 1 ? '1 te necesita' : '$waiting te necesitan');
      }
      final label = mine == 1 ? '1 pendiente' : '$mine pendientes';
      parts.add(others > 0 ? '$label (+$others)' : label);
    }
    return parts.join(' · ');
  }

  /// A permission notice was tapped: its card, whole.
  void _openAsked() {
    final id = VoiceModeScreen.askedPermission.value;
    if (id == null || !mounted) return;
    VoiceModeScreen.askedPermission.value = null;
    unawaited(_controller
        .refreshPermissions()
        .then((_) => mounted ? _showPending(permissionId: id) : null));
  }

  Future<void> _showPending({String? permissionId}) async {
    unawaited(_controller.refreshResults());
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: const Color(0xFF141A2A),
      shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(18))),
      builder: (context) => PendingResultsSheet(
          controller: _controller,
          initialRoleId: _controller.currentRoleId,
          permissionId: permissionId),
    );
  }

  /// Send what is written. If it does not go, it comes back to the composer.
  Future<bool> _send(String roleKey) async {
    final text = _text.text;
    if (text.trim().isEmpty) return false;
    _drafts[roleKey] = const ComposerDraft();
    _text.clear();
    final sent = await _controller.sendText(text);
    if (sent) return true;
    final left = _drafts[roleKey] ?? const ComposerDraft();
    final back = left.text.trim().isEmpty ? text : '$text\n${left.text}';
    _drafts[roleKey] = ComposerDraft(text: back, attachments: left.attachments);
    if (!mounted) return false;
    if (_roleKey == roleKey) {
      _text.value = TextEditingValue(
          text: back, selection: TextSelection.collapsed(offset: back.length));
    }
    _tell('No pude mandarlo. Lo dejé escrito para que lo reintentes.');
    return false;
  }

  String get _roleKey => _controller.currentRoleId ?? '';

  void _tell(String message) =>
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(
          SnackBar(content: Text(message), duration: const Duration(seconds: 4)));

  /// Photos, files and voice notes. The composer keeps the draft if it fails.
  Future<bool> _sendFiles(String roleKey,
      {String? text,
      List<PendingAttachmentDraft> attachments =
          const <PendingAttachmentDraft>[],
      XFile? note}) async {
    // A note recorded before and not sent travels as Bruno's voice too.
    final notes = attachments.where((a) => a.isVoiceNote).toList();
    final voice = note ?? notes.lastOrNull?.file;
    final problem = await _controller.sendFiles(
      text: text ?? '',
      files: <XFile>[
        for (final a in attachments)
          if (!identical(a.file, voice)) a.file,
      ],
      voiceNote: voice,
    );
    if (problem == null) {
      _drafts[roleKey] = const ComposerDraft();
      return true;
    }
    if (mounted) _tell(problem);
    return false;
  }

  /// The composer of the agents' chat, writing to the role on screen.
  Widget _composer(VoiceModeController c) {
    final roleKey = _roleKey;
    final name = c.currentRole?.name ?? 'el equipo';
    final attachments = c.supports('attachments');
    final working = c.isWorking(c.currentRoleId);
    return ChatComposer(
      sessionId: roleKey,
      controller: _text,
      draft: _drafts[roleKey] ?? const ComposerDraft(),
      onDraftChanged: (draft) => _drafts[roleKey] = draft,
      onBackgroundDraftChanged: (draft) => _drafts[roleKey] = draft,
      onSend: () => _send(roleKey),
      onSendAudio: (file, {message}) =>
          _sendFiles(roleKey, text: message, note: file),
      onSendAttachments: (files, {prompt}) =>
          _sendFiles(roleKey, text: prompt, attachments: files),
      onBeginRecording: () async {},
      audioRecorderFactory: () =>
          _TeamNoteRecorder(widget.audioRecorderFactory, c),
      slashCommandsEnabled: false,
      onSlashCommand: (_, __) async => false,
      slashCommandContext: const SlashCommandContext(),
      activeJobCount: working ? 1 : 0,
      activeJobLabel: c.supports('steering')
          ? '$name está en eso · lo que escribas entra en la tarea'
          : '$name está en eso · lo que escribas va después',
      hintText: 'Escribile a $name',
      inputKey: const ValueKey('voice-text-input'),
      sendButtonKey: const ValueKey('voice-text-send'),
      isBusy: false,
      voiceEnabled: true,
      imageAttachmentsEnabled: attachments,
      fileAttachmentsEnabled: attachments,
      attachmentsUnavailableText: voiceAttachmentsUnsupported,
      voiceStatusText: '',
      isProjectFactoryIntake: false,
    );
  }

  /// Talk/type, listen/read, notices: inside the folded panel.
  List<Widget> _controls(VoiceModeController c) => <Widget>[
        _ModeToggles(
          input: c.inputMode,
          output: c.outputMode,
          onInput: (m) => unawaited(_setInput(m)),
          onOutput: (m) => unawaited(_setOutput(m)),
        ),
        if (c.resultsSupported)
          _NoticeBar(
            mode: c.noticeMode,
            pending: c.resultsFor(c.currentRoleId).length +
                c.permissions.waiting.length,
            onMode: (m) => unawaited(c.setNoticeMode(m)),
            onPending: () => unawaited(_showPending()),
          ),
      ];

  /// The conversation continues as a call (car audio): this screen closes so
  /// only the call listens.
  Future<void> _startCall(VoiceModeController c) async {
    final roleId = c.currentRoleId;
    final start = widget.onStartCall;
    if (roleId == null || start == null) return;
    final ok = await start(roleId, c.currentRole?.name);
    if (!mounted) return;
    if (ok) {
      await Navigator.of(context).maybePop();
    } else {
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(
          const SnackBar(content: Text('No pude iniciar la llamada.')));
    }
  }

  @override
  Widget build(BuildContext context) {
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light,
      child: Scaffold(
        backgroundColor: AppPalette.background,
        resizeToAvoidBottomInset: true,
        body: AnimatedBuilder(
          animation: _controller,
          builder: (context, _) {
            final c = _controller;
            final role = c.currentRole;
            final color = role?.color ?? const Color(0xFF4F8DFD);
            return SafeArea(
              child: Semantics(
                label: 'Equipo',
                child: Column(
                  children: <Widget>[
                    if (widget.header != null) widget.header!,
                    SizedBox(height: c.reading ? 4 : 8),
                    Row(
                      children: <Widget>[
                        // Writing, the composer takes the whole bottom.
                        if (c.typing)
                          IconButton(
                            key: const ValueKey('voice-mode-close'),
                            onPressed: () => Navigator.of(context).maybePop(),
                            icon: const Icon(Icons.close,
                                color: Colors.white70, semanticLabel: 'Salir'),
                          ),
                        Expanded(
                            child: _RoleChips(
                                controller: c, carMode: _bluetooth)),
                      ],
                    ),
                    _ControlsPanel(
                      collapsed: _collapsed,
                      summary: _summary(c),
                      color: color,
                      pending: c.resultsSupported
                          ? c.resultsFor(c.currentRoleId).length
                          : 0,
                      onPending: () => unawaited(_showPending()),
                      onToggle: _togglePanel,
                      children: _controls(c),
                    ),
                    if (c.reading)
                      _ReadingStatus(
                        roleName: role?.name ?? '',
                        color: color,
                        status: _phaseLabel(c),
                        heard: c.liveHeard,
                        onTap: () => unawaited(c.tap()),
                      )
                    else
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
                              // Smaller while the controls are unfolded.
                              SizedBox(height: _collapsed ? 18 : 8),
                              // Only the orb moves all the time.
                              AnimatedBuilder(
                                animation: _pulse,
                                builder: (context, _) => _Orb(
                                  color: color,
                                  phase: c.phase,
                                  level: c.inputLevel,
                                  t: _pulse.value,
                                  size: _collapsed ? 130 : 84,
                                ),
                              ),
                              SizedBox(height: _collapsed ? 18 : 8),
                            ] else
                              const SizedBox(height: 6),
                            Padding(
                              padding:
                                  const EdgeInsets.symmetric(horizontal: 32),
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
                    SizedBox(height: c.reading ? 2 : 8),
                    Expanded(
                      child: TeamConversation(
                          // A new list per role: it always opens at the end.
                          key: ValueKey('voice-chat-${c.currentRoleId}'),
                          roleName: role?.name,
                          lines: c.lines,
                          roles: c.roles,
                          showEmptyHint: c.reading || c.typing,
                          attachmentBaseUrl: widget.attachmentBaseUrl,
                          onLinkTap: widget.onLinkTap,
                          onCancelTask:
                              c.supports('rich') ? c.cancelTask : null,
                          onOption: (line, option) =>
                              unawaited(c.chooseOption(line, option))),
                    ),
                    if (!c.reading && !c.typing)
                      _OutputSelector(
                        output: _output,
                        bluetooth: _bluetoothOutput,
                        earpiece: _earpiece,
                        onPick: (o) => unawaited(_pickOutput(o)),
                      ),
                    if (c.typing)
                      _composer(c)
                    else if (c.reading)
                      _CompactVoiceBar(
                        muted: c.muted,
                        onMute: () => unawaited(c.toggleMute()),
                        onSend: () => unawaited(c.sendNow()),
                        onClose: () => Navigator.of(context).maybePop(),
                      )
                    else
                      Padding(
                        padding: const EdgeInsets.only(bottom: 16, top: 8),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: <Widget>[
                            _BigButton(
                              key: const ValueKey('voice-mode-mute'),
                              icon: c.muted ? Icons.mic_off : Icons.mic,
                              label: c.muted ? 'Activar' : 'Silenciar',
                              onTap: () => unawaited(c.toggleMute()),
                            ),
                            // «Enviar»: what Bruno said goes now and the role
                            // works (it also goes by itself when he stops).
                            _BigButton(
                              key: const ValueKey('voice-mode-send'),
                              icon: Icons.send,
                              label: 'Enviar',
                              showLabel: false,
                              color: _sendGreen,
                              onTap: c.muted
                                  ? null
                                  : () => unawaited(c.sendNow()),
                            ),
                            if (widget.onStartCall != null &&
                                c.currentRoleId != null)
                              _BigButton(
                                key: const ValueKey('voice-mode-call'),
                                icon: Icons.phone_forwarded,
                                label: 'Llamada',
                                color: _callBlue,
                                onTap: () => unawaited(_startCall(c)),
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
          states.contains(WidgetState.selected)
              ? Colors.white
              : Colors.white60),
      backgroundColor: WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.selected)
              ? Colors.white24
              : Colors.transparent),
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
              ButtonSegment(
                  value: VoiceInputMode.voice,
                  icon: Icon(Icons.mic),
                  label: Text('Voz')),
              ButtonSegment(
                  value: VoiceInputMode.text,
                  icon: Icon(Icons.keyboard),
                  label: Text('Texto')),
            ],
            selected: <VoiceInputMode>{input},
            onSelectionChanged: (s) => onInput(s.first),
          ),
          SegmentedButton<VoiceOutputMode>(
            key: const ValueKey('voice-output-mode'),
            style: style,
            showSelectedIcon: false,
            segments: const <ButtonSegment<VoiceOutputMode>>[
              ButtonSegment(
                  value: VoiceOutputMode.listen,
                  icon: Icon(Icons.volume_up),
                  label: Text('Escuchar')),
              ButtonSegment(
                  value: VoiceOutputMode.read,
                  icon: Icon(Icons.chrome_reader_mode),
                  label: Text('Leer')),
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
  VoiceNoticeMode.auto:
      'Cuando abrís Equipo te cuentan todas las novedades en un solo resumen.',
  VoiceNoticeMode.semi:
      'Te preguntan si querés el resumen de novedades; si decís que no, queda pendiente.',
  VoiceNoticeMode.manual:
      'No avisan nada: las novedades quedan en Pendientes.',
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
          states.contains(WidgetState.selected)
              ? Colors.white
              : Colors.white60),
      backgroundColor: WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.selected)
              ? Colors.white24
              : Colors.transparent),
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
                ButtonSegment(
                    value: VoiceNoticeMode.auto,
                    icon: Icon(Icons.bolt),
                    label: Text('Auto')),
                ButtonSegment(
                    value: VoiceNoticeMode.semi,
                    icon: Icon(Icons.help_outline),
                    label: Text('Semi')),
                ButtonSegment(
                    value: VoiceNoticeMode.manual,
                    icon: Icon(Icons.list_alt),
                    label: Text('Manual')),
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
  const PendingResultsSheet(
      {super.key,
      required this.controller,
      this.initialRoleId,
      this.permissionId});

  final VoiceModeController controller;

  /// Opened from the notice of this permission.
  final String? permissionId;

  /// The role whose pending results show first (the one on screen).
  final String? initialRoleId;

  @override
  State<PendingResultsSheet> createState() => _PendingResultsSheetState();
}

class _PendingResultsSheetState extends State<PendingResultsSheet> {
  String? _expanded;
  String? _roleId;
  final TextEditingController _text = TextEditingController();

  @override
  void initState() {
    super.initState();
    final c = widget.controller;
    _roleId = widget.initialRoleId ?? c.currentRoleId;
    // Nothing for this role but something for another: show that one.
    if (c.resultsFor(_roleId).isEmpty && c.results.isNotEmpty) {
      _roleId = c.results.first.roleId;
    }
  }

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
        final items = c.resultsFor(_roleId);
        final told = c.toldFor(_roleId);
        final counts = c.pendingByRole;
        final roleName =
            c.roles.where((r) => r.id == _roleId).firstOrNull?.name ?? '';
        final height = MediaQuery.sizeOf(context).height * 0.75;
        return Padding(
          padding:
              EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
          child: SizedBox(
            height: height,
            child: Column(
              children: <Widget>[
                const SizedBox(height: 10),
                Container(
                    width: 40,
                    height: 4,
                    decoration: BoxDecoration(
                        color: Colors.white24,
                        borderRadius: BorderRadius.circular(2))),
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                  child: Text(
                      roleName.isEmpty
                          ? 'Pendientes'
                          : 'Pendientes · $roleName',
                      key: const ValueKey('voice-pending-title'),
                      style: const TextStyle(
                          color: Colors.white,
                          fontSize: 18,
                          fontWeight: FontWeight.w700)),
                ),
                if (c.roles.isNotEmpty)
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    child: Row(
                      children: <Widget>[
                        for (final role in c.roles)
                          Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 4),
                            child: ChoiceChip(
                              key: ValueKey('voice-pending-role-${role.id}'),
                              label:
                                  Text('${role.name} ${counts[role.id] ?? 0}'),
                              selected: _roleId == role.id,
                              selectedColor: role.color.withValues(alpha: 0.35),
                              backgroundColor: Colors.white10,
                              labelStyle: const TextStyle(color: Colors.white),
                              side: BorderSide(
                                  color: role.color.withValues(alpha: 0.6)),
                              onSelected: (_) => setState(() {
                                _roleId = role.id;
                                _expanded = null;
                              }),
                            ),
                          ),
                      ],
                    ),
                  ),
                if (_hasPermissions(c))
                  ConstrainedBox(
                    constraints: BoxConstraints(maxHeight: height * 0.6),
                    child: SingleChildScrollView(
                        child: PendingPermissions(
                            controller: c, openId: widget.permissionId)),
                  ),
                Expanded(
                  child: items.isEmpty && told.isEmpty
                      ? Center(
                          child: Text(
                              roleName.isEmpty
                                  ? 'No hay resultados pendientes'
                                  : 'Sin pendientes de $roleName',
                              key: const ValueKey('voice-pending-empty'),
                              style: const TextStyle(color: Colors.white54)))
                      : ListView.builder(
                          key: const ValueKey('voice-pending-list'),
                          padding: const EdgeInsets.symmetric(
                              horizontal: 12, vertical: 6),
                          itemCount: items.length +
                              (told.isEmpty ? 0 : told.length + 1),
                          itemBuilder: (context, i) => i < items.length
                              ? _resultTile(context, c, items[i])
                              : i == items.length
                                  ? const Padding(
                                      key: ValueKey('voice-told-title'),
                                      padding: EdgeInsets.fromLTRB(4, 14, 4, 4),
                                      child: Text('Ya te lo conté',
                                          style: TextStyle(
                                              color: Colors.white54,
                                              fontSize: 13)))
                                  : _resultTile(
                                      context, c, told[i - items.length - 1]),
                        ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  bool _hasPermissions(VoiceModeController c) =>
      widget.permissionId != null ||
      c.permissionsNote != null ||
      c.permissions.waiting.isNotEmpty ||
      c.permissions.informed.isNotEmpty;

  Widget _resultTile(
      BuildContext context, VoiceModeController c, VoiceResult r) {
    final role = c.roles.where((x) => x.id == r.roleId).firstOrNull;
    final accent = role?.color ?? const Color(0xFF4F8DFD);
    final open = _expanded == r.id;
    final icon = switch (r.kind) {
      'decision' || 'question' => Icons.help_outline,
      'stopped' => Icons.pause_circle_outline,
      'failed' => Icons.error_outline,
      'novedad' => Icons.notifications_none,
      _ => Icons.check_circle_outline,
    };
    return Card(
      key: ValueKey('voice-result-${r.id}'),
      color: Colors.white10,
      margin: const EdgeInsets.symmetric(vertical: 5),
      shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(14),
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
                  child: Text(
                      r.originLabel == null
                          ? r.heading
                          : '${r.heading} · ${r.originLabel}',
                      style: const TextStyle(
                          color: Colors.white,
                          fontSize: 16,
                          fontWeight: FontWeight.w600)),
                ),
              ]),
              const SizedBox(height: 2),
              Text('${role?.name ?? ''} · ${r.statusLabel}',
                  style: TextStyle(color: accent, fontSize: 12)),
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
                  Text(r.kind == 'question' ? 'Lo que dijiste' : 'Lo que se mandó',
                      style: const TextStyle(color: Colors.white54, fontSize: 12)),
                  Text(r.request,
                      style: const TextStyle(color: Colors.white70)),
                ],
                if (r.content.isNotEmpty) ...<Widget>[
                  const SizedBox(height: 10),
                  Text(r.kind == 'novedad' ? 'Detalle' : 'Lo que respondió',
                      style: const TextStyle(color: Colors.white54, fontSize: 12)),
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxHeight: 220),
                    child: SingleChildScrollView(
                      child: SelectableText(r.content,
                          style: const TextStyle(
                              color: Colors.white, fontSize: 14)),
                    ),
                  ),
                ],
                if (r.originLabel != null) ...<Widget>[
                  const SizedBox(height: 10),
                  Text(
                      r.kind == 'question'
                          ? 'Quedó sin contestar en la ${r.originLabel}. Seguilo acá.'
                          : 'Corre en la ${r.originLabel}: lo que decidas le llega allá.',
                      key: const ValueKey('voice-result-origin'),
                      style:
                          const TextStyle(color: Colors.white54, fontSize: 12.5)),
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
                    if (!r.seen) TextButton(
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

/// Reading: every control folds into one line with what is on now
/// («Texto · Leer · Semi · 3 pendientes»); tapping it opens them all.
class _ControlsPanel extends StatelessWidget {
  const _ControlsPanel({
    required this.collapsed,
    required this.summary,
    required this.color,
    required this.pending,
    required this.onPending,
    required this.onToggle,
    required this.children,
  });

  final bool collapsed;
  final String summary;
  final Color color;
  final int pending;
  final VoidCallback onPending;
  final VoidCallback onToggle;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 10),
      child: AnimatedSize(
        duration: const Duration(milliseconds: 180),
        curve: Curves.easeOut,
        alignment: Alignment.topCenter,
        child: Container(
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.06),
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: Colors.white12),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Semantics(
                button: true,
                expanded: !collapsed,
                label: collapsed ? 'Mostrar opciones' : 'Ocultar opciones',
                child: InkWell(
                  key: const ValueKey('voice-controls-toggle'),
                  borderRadius: BorderRadius.circular(14),
                  onTap: onToggle,
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(minHeight: 44),
                    child: Padding(
                      padding: const EdgeInsets.fromLTRB(12, 4, 4, 4),
                      child: Row(
                        children: <Widget>[
                          Icon(Icons.tune, size: 18, color: color),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              summary,
                              key: const ValueKey('voice-controls-summary'),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                  color: Colors.white70, fontSize: 14),
                            ),
                          ),
                          if (collapsed && pending > 0)
                            IconButton(
                              key: const ValueKey('voice-controls-pending'),
                              tooltip: 'Pendientes',
                              visualDensity: VisualDensity.compact,
                              onPressed: onPending,
                              icon: Badge(
                                label: Text('$pending'),
                                child: const Icon(Icons.inbox_outlined,
                                    color: Colors.white70, size: 22),
                              ),
                            ),
                          Icon(
                              collapsed ? Icons.expand_more : Icons.expand_less,
                              color: Colors.white60),
                          const SizedBox(width: 6),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              if (!collapsed)
                Padding(
                  key: const ValueKey('voice-controls-expanded'),
                  padding: const EdgeInsets.only(bottom: 10),
                  child: Column(
                      mainAxisSize: MainAxisSize.min, children: children),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Reading: who answers and what is going on, in one short line.
class _ReadingStatus extends StatelessWidget {
  const _ReadingStatus({
    required this.roleName,
    required this.color,
    required this.status,
    required this.heard,
    required this.onTap,
  });

  final String roleName;
  final Color color;
  final String status;
  final String? heard;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      key: const ValueKey('voice-mode-tap-area'),
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 2),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                Text(roleName,
                    key: const ValueKey('voice-mode-role-name'),
                    style: TextStyle(
                        color: color,
                        fontSize: 15,
                        fontWeight: FontWeight.w700)),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(status,
                      key: const ValueKey('voice-mode-status'),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style:
                          const TextStyle(color: Colors.white54, fontSize: 14)),
                ),
              ],
            ),
            if (heard != null)
              Text('Vos: $heard',
                  key: const ValueKey('voice-mode-heard'),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: Colors.white38, fontSize: 14)),
          ],
        ),
      ),
    );
  }
}

/// Reading while talking: microphone and exit in a thin bar.
class _CompactVoiceBar extends StatelessWidget {
  const _CompactVoiceBar({
    required this.muted,
    required this.onMute,
    required this.onSend,
    required this.onClose,
  });

  final bool muted;
  final VoidCallback onMute;
  final VoidCallback onSend;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 4, 12, 8),
      child: Row(
        children: <Widget>[
          FilledButton.tonalIcon(
            key: const ValueKey('voice-mode-mute'),
            onPressed: onMute,
            style: FilledButton.styleFrom(
              backgroundColor: Colors.white12,
              foregroundColor: Colors.white,
              minimumSize: const Size(0, 48),
            ),
            icon: Icon(muted ? Icons.mic_off : Icons.mic),
            label: Text(muted ? 'Activar' : 'Silenciar'),
          ),
          const SizedBox(width: 10),
          IconButton.filled(
            key: const ValueKey('voice-mode-send'),
            onPressed: muted ? null : onSend,
            tooltip: 'Enviar',
            style: IconButton.styleFrom(
              backgroundColor: _sendGreen,
              foregroundColor: Colors.white,
              minimumSize: const Size(48, 48),
            ),
            icon: const Icon(Icons.send, semanticLabel: 'Enviar lo que dije'),
          ),
          const Spacer(),
          IconButton(
            key: const ValueKey('voice-mode-close'),
            onPressed: onClose,
            iconSize: 28,
            icon: const Icon(Icons.close,
                color: Colors.white70, semanticLabel: 'Salir'),
          ),
        ],
      ),
    );
  }
}

class _RoleChips extends StatelessWidget {
  const _RoleChips({required this.controller, this.carMode = false});

  final VoiceModeController controller;

  /// Bluetooth audio connected: hands-free, a role change keeps the mic on.
  final bool carMode;

  String? _tooltip(VoiceRole role, int pending) {
    final parts = <String>[
      if (controller.hasUnread(role.id)) 'mensaje nuevo',
      if (pending > 0) '$pending pendientes',
    ];
    return parts.isEmpty ? null : '${role.name}: ${parts.join(', ')}';
  }

  @override
  Widget build(BuildContext context) {
    final roles = controller.roles;
    if (roles.isEmpty) return const SizedBox(height: 40);
    final counts = controller.pendingByRole;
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
                tooltip: _tooltip(role, counts[role.id] ?? 0),
                label: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    // New message: a speech bubble before the name, so it is
                    // not taken for the pending count (a number after it).
                    if (controller.hasUnread(role.id)) ...<Widget>[
                      Icon(
                        Icons.mark_chat_unread,
                        key: ValueKey('voice-role-new-${role.id}'),
                        size: 18,
                        color: _newMessage,
                        semanticLabel: 'Mensaje nuevo',
                      ),
                      const SizedBox(width: 6),
                    ],
                    Text(role.name),
                    if ((counts[role.id] ?? 0) > 0) ...<Widget>[
                      const SizedBox(width: 6),
                      Container(
                        key: ValueKey('voice-role-count-${role.id}'),
                        padding: const EdgeInsets.symmetric(
                            horizontal: 6, vertical: 1),
                        decoration: BoxDecoration(
                          color: role.color,
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: Text('${counts[role.id]}',
                            style: const TextStyle(
                                color: Colors.white,
                                fontSize: 12,
                                fontWeight: FontWeight.w700)),
                      ),
                    ],
                  ],
                ),
                selected: controller.selectedRoleId == role.id,
                selectedColor: role.color.withValues(alpha: 0.35),
                backgroundColor: Colors.white10,
                labelStyle: const TextStyle(color: Colors.white),
                side: BorderSide(color: role.color.withValues(alpha: 0.6)),
                onSelected: (selected) {
                  controller.selectRole(selected ? role.id : null);
                  // A new role starts silent too (except hands-free in the car).
                  if (!carMode) unawaited(controller.mute());
                },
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
            style: const TextStyle(
                color: Colors.white54, fontWeight: FontWeight.w600),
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

const Color _sendGreen = Color(0xFF2FBF71);
const Color _newMessage = Color(0xFFFFC857);
const Color _callBlue = Color(0xFF3B6FD8);

/// Where the replies sound: Altavoz, Auricular and (connected) Bluetooth.
class _OutputSelector extends StatelessWidget {
  const _OutputSelector({
    required this.output,
    required this.bluetooth,
    required this.earpiece,
    required this.onPick,
  });

  final VoiceAudioOutput output;
  final bool bluetooth;
  final bool earpiece;
  final ValueChanged<VoiceAudioOutput> onPick;

  @override
  Widget build(BuildContext context) {
    final options = <VoiceAudioOutput>[
      VoiceAudioOutput.speaker,
      if (earpiece) VoiceAudioOutput.earpiece,
      if (bluetooth) VoiceAudioOutput.bluetooth,
    ];
    IconData icon(VoiceAudioOutput o) => switch (o) {
          VoiceAudioOutput.speaker => Icons.volume_up,
          VoiceAudioOutput.earpiece => Icons.hearing,
          VoiceAudioOutput.bluetooth => Icons.bluetooth_audio,
        };
    return Padding(
      key: const ValueKey('voice-output-selector'),
      padding: const EdgeInsets.fromLTRB(12, 6, 12, 0),
      child: Semantics(
        label: 'Salida de audio',
        child: Wrap(
          alignment: WrapAlignment.center,
          spacing: 8,
          children: <Widget>[
            for (final o in options)
              ChoiceChip(
                key: ValueKey('voice-output-${o.name}'),
                selected: o == output,
                showCheckmark: false,
                avatar: Icon(icon(o),
                    size: 18,
                    color: o == output ? Colors.white : Colors.white70),
                label: Text(o.label),
                labelStyle: TextStyle(
                    color: o == output ? Colors.white : Colors.white70),
                selectedColor: Colors.white24,
                backgroundColor: Colors.white.withValues(alpha: 0.06),
                side: const BorderSide(color: Colors.white12),
                onSelected: (_) => onPick(o),
              ),
          ],
        ),
      ),
    );
  }
}

/// Round button of the bottom row (label under it unless [showLabel] is off;
/// the label still names it for TalkBack).
class _BigButton extends StatelessWidget {
  const _BigButton({
    super.key,
    required this.icon,
    required this.label,
    required this.onTap,
    this.color,
    this.showLabel = true,
  });

  final IconData icon;
  final String label;
  final VoidCallback? onTap;
  final Color? color;
  final bool showLabel;

  @override
  Widget build(BuildContext context) {
    final enabled = onTap != null;
    return Semantics(
      button: true,
      enabled: enabled,
      label: label,
      excludeSemantics: true,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          // Icon-only buttons (Enviar) are smaller (48 dp, still a good
          // touch target), centred on the big ones (64 dp).
          SizedBox(
            height: 64,
            child: Center(
              child: Material(
                color: enabled
                    ? (color ?? Colors.white12)
                    : (color ?? Colors.white).withValues(alpha: 0.12),
                shape: const CircleBorder(),
                child: InkWell(
                  customBorder: const CircleBorder(),
                  onTap: onTap,
                  child: Padding(
                    padding: EdgeInsets.all(showLabel ? 18 : 13),
                    child: Icon(icon,
                        color: enabled ? Colors.white : Colors.white38,
                        size: showLabel ? 28 : 22),
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(height: 6),
          if (showLabel)
            Text(label, style: const TextStyle(color: Colors.white70))
          else
            const SizedBox(height: 20),
        ],
      ),
    );
  }
}

/// The recorder of the composer: keeps the team quiet while Bruno records and
/// only exists from then on (creating or disposing one touches the audio
/// focus the hands-free microphone and the voices use).
class _TeamNoteRecorder implements AudioNoteRecorder {
  _TeamNoteRecorder(this._create, this._team);

  final AudioNoteRecorder Function() _create;
  final VoiceModeController _team;
  AudioNoteRecorder? _recorder;
  bool _holding = false;

  void _release() {
    if (!_holding) return;
    _holding = false;
    _team.endNote();
  }

  @override
  Future<void> start() async {
    if (!_holding) {
      _holding = true;
      await _team.beginNote();
    }
    try {
      await (_recorder ??= _create()).start();
    } catch (_) {
      _release();
      rethrow;
    }
  }

  @override
  Future<XFile?> stop() async {
    try {
      return await _recorder?.stop();
    } finally {
      _release();
    }
  }

  @override
  Future<void> cancel() async {
    try {
      await _recorder?.cancel();
    } finally {
      _release();
    }
  }

  @override
  Future<void> cleanup(XFile file) async => _recorder?.cleanup(file);

  @override
  Future<void> dispose() async {
    _release();
    await _recorder?.dispose();
  }
}
