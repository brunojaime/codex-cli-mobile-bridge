import 'dart:async';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import '../models/codex_tooling.dart';
import '../models/project_factory.dart';
import '../models/slash_command.dart';
import '../services/attachment_type.dart';
import '../services/audio_note_recorder.dart';
import '../services/clipboard_image_paste_listener_stub.dart'
    if (dart.library.js_interop) '../services/clipboard_image_paste_listener_web.dart';
import '../ui/app_theme.dart';
import 'image_attachment_editor.dart';

// El cuadro de escritura de la app: texto, fotos, archivos, pegar imágenes y
// notas de voz. Lo usan el chat de agentes y la pantalla Equipo.

class _SlashCommandPalette extends StatelessWidget {
  const _SlashCommandPalette({
    required this.commands,
    required this.selectedIndex,
    required this.errorText,
    required this.onSelected,
    required this.onHighlightChanged,
  });

  final List<SlashCommand> commands;
  final int selectedIndex;
  final String? errorText;
  final ValueChanged<SlashCommand> onSelected;
  final ValueChanged<int> onHighlightChanged;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: const Color(0xFF17181C),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: const Color(0xFF30333A)),
      ),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxHeight: 280),
        child: commands.isEmpty
            ? const Padding(
                padding: EdgeInsets.all(14),
                child: Row(
                  children: <Widget>[
                    Icon(Icons.search_off_rounded, color: Color(0xFF939BAD)),
                    SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'No matching commands',
                        style: TextStyle(color: Color(0xFFDCE5FF)),
                      ),
                    ),
                  ],
                ),
              )
            : ListView.builder(
                shrinkWrap: true,
                itemCount: commands.length + (errorText == null ? 0 : 1),
                itemBuilder: (context, index) {
                  if (errorText != null && index == commands.length) {
                    return Padding(
                      padding: const EdgeInsets.fromLTRB(12, 6, 12, 12),
                      child: Text(
                        errorText!,
                        style: const TextStyle(color: Color(0xFFFFB4A8)),
                      ),
                    );
                  }
                  final command = commands[index];
                  final selected = index == selectedIndex;
                  final enabled = command.isEnabled;
                  return Material(
                    color:
                        selected ? const Color(0xFF25282D) : Colors.transparent,
                    child: InkWell(
                      onTap: () => onSelected(command),
                      onHover: (_) => onHighlightChanged(index),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 12,
                          vertical: 10,
                        ),
                        child: Row(
                          children: <Widget>[
                            Icon(
                              enabled
                                  ? Icons.keyboard_command_key_rounded
                                  : Icons.block_rounded,
                              color: enabled
                                  ? const Color(0xFF55D6BE)
                                  : const Color(0xFF939BAD),
                              size: 18,
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: <Widget>[
                                  Text(
                                    '${command.slash}  ${command.title}',
                                    style: TextStyle(
                                      color: enabled
                                          ? Colors.white
                                          : const Color(0xFF939BAD),
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    command.disabledReason ??
                                        command.description,
                                    style: const TextStyle(
                                      color: Color(0xFFCBCED7),
                                      fontSize: 12,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            Text(
                              command.scope,
                              style: const TextStyle(
                                color: Color(0xFF939BAD),
                                fontSize: 11,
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

class ChatComposer extends StatefulWidget {
  const ChatComposer({
    super.key,
    required this.sessionId,
    required this.controller,
    required this.draft,
    required this.onDraftChanged,
    this.onBackgroundDraftChanged,
    required this.onSend,
    this.activeJobCount = 0,
    this.queuedJobCount = 0,
    required this.onSendAudio,
    required this.onSendAttachments,
    required this.onBeginRecording,
    required this.onSlashCommand,
    required this.slashCommandContext,
    required this.audioRecorderFactory,
    required this.isBusy,
    required this.voiceEnabled,
    required this.imageAttachmentsEnabled,
    required this.fileAttachmentsEnabled,
    required this.voiceStatusText,
    required this.isProjectFactoryIntake,
    this.hintText = 'Escribí un mensaje · / para comandos',
    this.slashCommandsEnabled = true,
    this.activeJobLabel,
    this.attachmentsUnavailableText =
        'This server does not currently accept attachments.',
    this.inputKey,
    this.sendButtonKey,
  });

  final String? sessionId;
  final TextEditingController controller;
  final ComposerDraft draft;
  final ValueChanged<ComposerDraft> onDraftChanged;
  final ValueChanged<ComposerDraft>? onBackgroundDraftChanged;
  final Future<bool> Function() onSend;
  final int activeJobCount;
  final int queuedJobCount;
  final Future<bool> Function(XFile audioFile, {String? message}) onSendAudio;
  final Future<bool> Function(
    List<PendingAttachmentDraft> attachments, {
    String? prompt,
  }) onSendAttachments;
  final Future<void> Function() onBeginRecording;
  final Future<bool> Function(String commandId, String payload) onSlashCommand;
  final SlashCommandContext slashCommandContext;
  final AudioNoteRecorder Function() audioRecorderFactory;
  final bool isBusy;
  final bool voiceEnabled;
  final bool imageAttachmentsEnabled;
  final bool fileAttachmentsEnabled;
  final String voiceStatusText;
  final bool isProjectFactoryIntake;
  final String hintText;

  /// Sin comandos «/», lo escrito siempre se manda como mensaje.
  final bool slashCommandsEnabled;

  /// Reemplaza la línea «en curso · en cola» del chat de agentes.
  final String? activeJobLabel;
  final String attachmentsUnavailableText;
  final Key? inputKey;
  final Key? sendButtonKey;

  @override
  State<ChatComposer> createState() => _ChatComposerState();
}

class _ChatComposerState extends State<ChatComposer> {
  late AudioNoteRecorder _audioRecorder;
  final FocusNode _composerFocusNode = FocusNode();
  bool _refocusAfterBusy = false;
  final ImagePicker _imagePicker = ImagePicker();
  late final ClipboardImagePasteListener _clipboardImagePasteListener;
  Stopwatch? _recordingStopwatch;
  Timer? _recordingTicker;
  bool _hasText = false;
  bool _isRecording = false;
  bool _isSubmittingAttachments = false;
  int _submissionRevision = 0;
  bool _attachmentsExpanded = true;
  bool _didStartRecordingFromPrimaryDrag = false;
  bool _isApplyingDraft = false;
  double _primaryActionDragDy = 0;
  int _selectedSlashCommandIndex = 0;
  String? _slashCommandErrorText;
  final List<PendingAttachmentDraft> _pendingAttachments =
      <PendingAttachmentDraft>[];

  @override
  void initState() {
    super.initState();
    _composerFocusNode.onKeyEvent = _handleComposerKeyEvent;
    _audioRecorder = widget.audioRecorderFactory();
    _applyDraft(widget.draft, notifyParent: false);
    _hasText = widget.controller.text.trim().isNotEmpty;
    widget.controller.addListener(_handleTextChanged);
    _clipboardImagePasteListener = attachClipboardImagePasteListener(
      canHandlePaste: _canAcceptPastedImages,
      onImagesPasted: _handlePastedImages,
    );
  }

  @override
  void didUpdateWidget(covariant ChatComposer oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!oldWidget.isBusy && widget.isBusy) {
      _refocusAfterBusy = _composerFocusNode.hasFocus;
    } else if (oldWidget.isBusy && !widget.isBusy && _refocusAfterBusy) {
      _refocusAfterBusy = false;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _composerFocusNode.requestFocus();
      });
    }
    if (oldWidget.controller != widget.controller) {
      oldWidget.controller.removeListener(_handleTextChanged);
      _hasText = widget.controller.text.trim().isNotEmpty;
      widget.controller.addListener(_handleTextChanged);
    }
    if (oldWidget.sessionId != widget.sessionId) {
      _submissionRevision += 1;
      _isSubmittingAttachments = false;
      _resetRecorderForSessionChange();
    }
    final draftChanged = oldWidget.draft.text != widget.draft.text ||
        oldWidget.draft.codexRunOptions.toJson().toString() !=
            widget.draft.codexRunOptions.toJson().toString() ||
        !_sameDraftAttachments(
          oldWidget.draft.attachments,
          widget.draft.attachments,
        );
    if (oldWidget.sessionId != widget.sessionId || draftChanged) {
      _applyDraft(widget.draft, notifyParent: false);
    }
  }

  @override
  void dispose() {
    _clipboardImagePasteListener.dispose();
    _composerFocusNode.dispose();
    widget.controller.removeListener(_handleTextChanged);
    _recordingTicker?.cancel();
    if (_isRecording) {
      _audioRecorder.cancel();
    }
    _audioRecorder.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final hasPendingAttachment = _pendingAttachments.isNotEmpty;
    final showMicAction = !_hasText && !_isRecording && !hasPendingAttachment;
    final showAddVoiceAction =
        !_isRecording && !showMicAction && widget.voiceEnabled;
    final isDisabled = widget.isBusy || _isSubmittingAttachments;

    return SafeArea(
      top: false,
      child: Container(
        padding: const EdgeInsets.fromLTRB(10, 8, 10, 10),
        decoration: const BoxDecoration(
          color: Color(0xFF0B141A),
          border: Border(top: BorderSide(color: Color(0xFF17232B))),
        ),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final useCompactRecordingLayout =
                _isRecording && constraints.maxWidth < 380;
            final useCompactAttachmentLayout = !_isRecording &&
                hasPendingAttachment &&
                constraints.maxWidth < 430;

            if (useCompactRecordingLayout) {
              return Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  _buildComposerBody(),
                  const SizedBox(height: 10),
                  Row(
                    children: <Widget>[
                      Expanded(
                        child: FilledButton.icon(
                          onPressed: _confirmCancelRecording,
                          style: _actionButtonStyle(
                            backgroundColor: const Color(0xFF1F2C34),
                            foregroundColor: const Color(0xFFE9EDEF),
                          ),
                          icon: const Icon(Icons.close_rounded),
                          label: const Text('Cancelar'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: FilledButton.icon(
                          onPressed: isDisabled ? null : _stopRecordingAndSend,
                          style: _actionButtonStyle(
                            backgroundColor: AppPalette.accent,
                            foregroundColor: const Color(0xFF0B141A),
                          ),
                          icon: const Icon(Icons.send_rounded),
                          label: const Text('Send'),
                        ),
                      ),
                    ],
                  ),
                ],
              );
            }

            if (useCompactAttachmentLayout) {
              return Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  _buildComposerBody(),
                  const SizedBox(height: 10),
                  Row(
                    children: <Widget>[
                      if (showAddVoiceAction) ...<Widget>[
                        FilledButton(
                          onPressed: isDisabled ? null : _toggleRecording,
                          style: _actionButtonStyle(
                            backgroundColor: const Color(0xFF1F2C34),
                            foregroundColor: const Color(0xFF8696A0),
                          ),
                          child: const Icon(Icons.mic_rounded),
                        ),
                        const SizedBox(width: 10),
                      ],
                      Expanded(
                        child: _buildPrimaryActionButton(
                          isDisabled: isDisabled,
                          includeLabel: true,
                        ),
                      ),
                    ],
                  ),
                ],
              );
            }

            return Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: <Widget>[
                Expanded(child: _buildComposerBody()),
                const SizedBox(width: 8),
                if (_isRecording)
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      FilledButton(
                        onPressed: _confirmCancelRecording,
                        style: _actionButtonStyle(
                          backgroundColor: const Color(0xFF1F2C34),
                          foregroundColor: const Color(0xFFE9EDEF),
                          minimumSize: const Size(52, 52),
                        ),
                        child: const Icon(Icons.close_rounded),
                      ),
                      const SizedBox(width: 6),
                      FilledButton(
                        onPressed: isDisabled ? null : _stopRecordingAndSend,
                        style: _actionButtonStyle(
                          backgroundColor: AppPalette.accent,
                          foregroundColor: const Color(0xFF0B141A),
                          minimumSize: const Size(52, 52),
                        ),
                        child: const Icon(Icons.send_rounded),
                      ),
                    ],
                  )
                else if (showMicAction && !widget.voiceEnabled)
                  FilledButton(
                    onPressed: _showVoiceUnavailableMessage,
                    style: _actionButtonStyle(
                      backgroundColor: AppPalette.accent,
                      foregroundColor: const Color(0xFF0B141A),
                    ),
                    child: const Icon(Icons.mic_off_rounded),
                  )
                else if (showMicAction)
                  FilledButton(
                    onPressed: isDisabled ? null : _toggleRecording,
                    style: _actionButtonStyle(
                      backgroundColor: AppPalette.accent,
                      foregroundColor: const Color(0xFF0B141A),
                    ),
                    child: const Icon(Icons.mic_rounded),
                  )
                else
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      if (showAddVoiceAction) ...<Widget>[
                        FilledButton(
                          onPressed: isDisabled ? null : _toggleRecording,
                          style: _actionButtonStyle(
                            backgroundColor: const Color(0xFF1F2C34),
                            foregroundColor: const Color(0xFF8696A0),
                            minimumSize: const Size(52, 52),
                          ),
                          child: const Icon(Icons.mic_rounded),
                        ),
                        const SizedBox(width: 6),
                      ],
                      _buildPrimaryActionButton(
                        isDisabled: isDisabled,
                        minimumSize: const Size(52, 52),
                      ),
                    ],
                  ),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget _buildComposerBody() {
    if (_isRecording) {
      return VoiceStatusCard(
        icon: Icons.mic_rounded,
        title: 'Recording',
        subtitle: 'Send now or cancel to discard',
        color: AppPalette.accent,
        trailing: StatusPill(
          label: _formatDuration(),
          backgroundColor: const Color(0xFF0B3D25),
          foregroundColor: const Color(0xFFB7F5CF),
        ),
        titleMaxLines: 1,
        subtitleMaxLines: 1,
      );
    }

    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        if (!widget.draft.codexRunOptions.isEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: _CodexOptionTray(options: widget.draft.codexRunOptions),
          ),
        if (_pendingAttachments.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: _PendingAttachmentTray(
              attachments: _pendingAttachments,
              busy: widget.isBusy,
              isProjectFactoryIntake: widget.isProjectFactoryIntake,
              onRemove: _removePendingAttachment,
              onRoleChanged: _setPendingAttachmentRole,
              onClearAll: _clearPendingAttachments,
              expanded: _attachmentsExpanded,
              onToggleExpanded: _toggleAttachmentsExpanded,
            ),
          ),
        if (_slashQuery != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: _SlashCommandPalette(
              commands: _filteredSlashCommands(_slashQuery!),
              selectedIndex: _selectedSlashCommandIndex,
              errorText: _slashCommandErrorText,
              onSelected: _selectSlashCommand,
              onHighlightChanged: (index) {
                setState(() {
                  _selectedSlashCommandIndex = index;
                  _slashCommandErrorText = null;
                });
              },
            ),
          ),
        if (widget.activeJobCount > 0)
          Padding(
            padding: const EdgeInsets.only(left: 12, bottom: 4),
            child: Wrap(
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 8,
              children: <Widget>[
                Text(
                  widget.activeJobLabel ??
                      '${widget.activeJobCount - widget.queuedJobCount} en curso · ${widget.queuedJobCount} en cola · Enter le escribe al agente sin detenerlo · Esc detiene',
                  style: const TextStyle(color: Color(0xFFC5C9D3), fontSize: 12),
                ),
              ],
            ),
          ),
        TextField(
          key: widget.inputKey,
          controller: widget.controller,
          focusNode: _composerFocusNode,
          minLines: 1,
          maxLines: 6,
          enabled: !widget.isBusy && !_isSubmittingAttachments,
          textInputAction: TextInputAction.send,
          // Keep the cursor in the composer after sending (the default for
          // "send" actions drops focus, forcing a click before every message).
          onEditingComplete: () {},
          onSubmitted: (_) async {
            await _handlePrimaryAction();
          },
          decoration: InputDecoration(
            filled: true,
            fillColor: const Color(0xFF1F2C34),
            hintText: _composerHintText(),
            hintStyle: const TextStyle(color: Color(0xFF8696A0)),
            contentPadding: const EdgeInsets.symmetric(
              horizontal: 14,
              vertical: 13,
            ),
            prefixIcon: IconButton(
              onPressed: _isSubmittingAttachments
                  ? null
                  : (widget.isBusy ? null : _openAttachmentPicker),
              tooltip: 'Add attachment',
              icon: const Icon(Icons.attach_file_rounded),
              color: const Color(0xFF8696A0),
            ),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(28),
              borderSide: BorderSide.none,
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(28),
              borderSide: BorderSide.none,
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(28),
              borderSide: BorderSide.none,
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildPrimaryActionButton({
    required bool isDisabled,
    bool includeLabel = false,
    Size minimumSize = const Size(56, 56),
  }) {
    final canStartVoiceFromSwipe =
        !isDisabled && widget.voiceEnabled && !_isRecording;
    final button = includeLabel
        ? FilledButton.icon(
            key: widget.sendButtonKey,
            onPressed: isDisabled ? null : _handlePrimaryAction,
            style: _actionButtonStyle(
              backgroundColor: AppPalette.accent,
              foregroundColor: const Color(0xFF0B141A),
              minimumSize: minimumSize,
            ),
            icon: const Icon(Icons.arrow_upward_rounded),
            label: const Text('Send'),
          )
        : FilledButton(
            key: widget.sendButtonKey,
            onPressed: isDisabled ? null : _handlePrimaryAction,
            style: _actionButtonStyle(
              backgroundColor: AppPalette.accent,
              foregroundColor: const Color(0xFF0B141A),
              minimumSize: minimumSize,
            ),
            child: const Icon(Icons.arrow_upward_rounded),
          );

    if (!canStartVoiceFromSwipe) {
      return button;
    }

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onVerticalDragStart: (_) {
        _didStartRecordingFromPrimaryDrag = false;
        _primaryActionDragDy = 0;
      },
      onVerticalDragUpdate: (details) {
        _primaryActionDragDy += details.delta.dy;
        if (!_didStartRecordingFromPrimaryDrag && _primaryActionDragDy <= -44) {
          _didStartRecordingFromPrimaryDrag = true;
          unawaited(_startRecording());
        }
      },
      onVerticalDragCancel: _resetPrimaryActionDrag,
      onVerticalDragEnd: (_) {
        _resetPrimaryActionDrag();
      },
      child: button,
    );
  }

  void _resetPrimaryActionDrag() {
    _didStartRecordingFromPrimaryDrag = false;
    _primaryActionDragDy = 0;
  }

  ButtonStyle _actionButtonStyle({
    required Color backgroundColor,
    required Color foregroundColor,
    Size minimumSize = const Size(56, 56),
  }) {
    return FilledButton.styleFrom(
      backgroundColor: backgroundColor,
      foregroundColor: foregroundColor,
      minimumSize: minimumSize,
      padding: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(minimumSize.height / 2),
      ),
    );
  }

  void _handleTextChanged() {
    if (_isApplyingDraft) {
      return;
    }
    final hasText = widget.controller.text.trim().isNotEmpty;
    final slashQuery = _slashQuery;
    if (_hasText != hasText ||
        slashQuery != null ||
        _slashCommandErrorText != null) {
      setState(() {
        _hasText = hasText;
        if (slashQuery != null) {
          final commands = _filteredSlashCommands(slashQuery);
          if (_selectedSlashCommandIndex >= commands.length) {
            _selectedSlashCommandIndex = 0;
          }
        } else {
          _selectedSlashCommandIndex = 0;
          _slashCommandErrorText = null;
        }
      });
    }
    _emitDraftChanged();
  }

  String? get _slashQuery {
    if (!widget.slashCommandsEnabled) {
      return null;
    }
    final text = widget.controller.text;
    final selection = widget.controller.selection;
    if (!selection.isValid || !selection.isCollapsed) {
      return null;
    }
    if (!text.startsWith('/')) {
      return null;
    }
    if (text.contains(RegExp(r'\s'))) {
      return null;
    }
    return slashQueryForComposerText(text, selectionValid: true);
  }

  List<SlashCommand> get _slashCommands {
    return buildSlashCommands(widget.slashCommandContext);
  }

  List<SlashCommand> _filteredSlashCommands(String query) {
    return filterSlashCommands(_slashCommands, query);
  }

  KeyEventResult _handleComposerKeyEvent(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
      return KeyEventResult.ignored;
    }
    final query = _slashQuery;
    if (query == null) {
      return KeyEventResult.ignored;
    }
    final commands = _filteredSlashCommands(query);
    final key = event.logicalKey;
    if (key == LogicalKeyboardKey.arrowDown || key == LogicalKeyboardKey.arrowUp) {
      if (commands.isEmpty) return KeyEventResult.handled;
      final delta = key == LogicalKeyboardKey.arrowDown ? 1 : -1;
      setState(() {
        _selectedSlashCommandIndex =
            (_selectedSlashCommandIndex + delta) % commands.length;
        if (_selectedSlashCommandIndex < 0) {
          _selectedSlashCommandIndex += commands.length;
        }
        _slashCommandErrorText = null;
      });
      return KeyEventResult.handled;
    }
    if (key == LogicalKeyboardKey.escape) {
      widget.controller.clear();
      setState(() {
        _selectedSlashCommandIndex = 0;
        _slashCommandErrorText = null;
      });
      return KeyEventResult.handled;
    }
    if (key == LogicalKeyboardKey.tab && commands.isNotEmpty) {
      final command =
          commands[_selectedSlashCommandIndex.clamp(0, commands.length - 1)];
      final completed = '${command.slash} ';
      widget.controller.value = TextEditingValue(
        text: completed,
        selection: TextSelection.collapsed(offset: completed.length),
      );
      return KeyEventResult.handled;
    }
    return KeyEventResult.ignored;
  }

  Future<void> _selectHighlightedSlashCommand() async {
    final query = _slashQuery;
    if (query == null) {
      return;
    }
    final commands = _filteredSlashCommands(query);
    if (commands.isEmpty) {
      setState(() {
        _slashCommandErrorText = 'Unknown slash command.';
      });
      return;
    }
    final index = _selectedSlashCommandIndex.clamp(0, commands.length - 1);
    await _selectSlashCommand(commands[index]);
  }

  Future<void> _selectSlashCommand(SlashCommand command) async {
    if (!command.isEnabled) {
      setState(() {
        _slashCommandErrorText = command.disabledReason ??
            'This command is unavailable in the current context.';
      });
      return;
    }
    setState(() {
      _slashCommandErrorText = null;
      _selectedSlashCommandIndex = 0;
    });
    switch (command.actionKind) {
      case SlashCommandActionKind.insertText:
        widget.controller.text = command.payload;
        widget.controller.selection = TextSelection.collapsed(
          offset: widget.controller.text.length,
        );
        _composerFocusNode.requestFocus();
        break;
      case SlashCommandActionKind.sendMessage:
      case SlashCommandActionKind.openPanel:
      case SlashCommandActionKind.route:
      case SlashCommandActionKind.backend:
      case SlashCommandActionKind.callback:
        widget.controller.clear();
        await widget.onSlashCommand(command.id, command.payload);
        break;
      case SlashCommandActionKind.disabled:
        break;
    }
  }

  Future<void> _toggleRecording() async {
    if (_isRecording) {
      await _stopRecordingAndSend();
      return;
    }
    await _startRecording();
  }

  Future<void> _openAttachmentPicker() async {
    final supportsImages = widget.imageAttachmentsEnabled;
    final supportsFiles = widget.fileAttachmentsEnabled;
    if (!supportsImages && !supportsFiles) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(widget.attachmentsUnavailableText)),
      );
      return;
    }

    final choice = await showModalBottomSheet<_AttachmentSourceAction>(
      context: context,
      backgroundColor: const Color(0xFF191B1F),
      builder: (context) {
        return SafeArea(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              const ListTile(
                title: Text('Add attachment'),
                subtitle: Text('Stage it in the composer before sending'),
              ),
              if (supportsImages)
                ListTile(
                  leading: const Icon(Icons.photo_library_outlined),
                  title: const Text('Photo library'),
                  subtitle: const Text('Preview an image and add instructions'),
                  onTap: () =>
                      Navigator.of(context).pop(_AttachmentSourceAction.image),
                ),
              if (supportsFiles)
                ListTile(
                  leading: const Icon(Icons.insert_drive_file_outlined),
                  title: const Text('Browse files'),
                  subtitle: const Text(
                    'Attach documents, CAD (.dxf/.dwg), archives, code, or images',
                  ),
                  onTap: () =>
                      Navigator.of(context).pop(_AttachmentSourceAction.file),
                ),
            ],
          ),
        );
      },
    );

    if (!mounted || choice == null) {
      return;
    }

    switch (choice) {
      case _AttachmentSourceAction.image:
        await _pickImage();
        break;
      case _AttachmentSourceAction.file:
        await _pickDocument();
        break;
    }
  }

  Future<void> _pickImage() async {
    if (!widget.imageAttachmentsEnabled) {
      _showImageAttachmentsDisabledSnackBar();
      return;
    }
    try {
      final pickedImages = await _imagePicker.pickMultiImage(imageQuality: 90);
      if (pickedImages.isEmpty || !mounted) {
        return;
      }
      final attachments = <PendingAttachmentDraft>[];
      for (final picked in pickedImages) {
        final attachment = await _prepareImageAttachmentDraft(
          file: picked,
          name: picked.name,
        );
        if (attachment != null) {
          attachments.add(attachment);
        }
      }
      if (attachments.isEmpty) {
        return;
      }
      _appendPendingAttachments(attachments);
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$error')));
    }
  }

  Future<void> _pickDocument() async {
    try {
      final result = await FilePicker.platform.pickFiles(
        type: FileType.any,
        allowMultiple: true,
        withData: kIsWeb,
      );
      if (result == null || !mounted) {
        return;
      }
      final attachments = <PendingAttachmentDraft>[];
      var skippedImageCount = 0;
      for (final file in result.files) {
        final xFile = file.xFile;
        final kind = _resolveAttachmentKind(
          fileName: file.name,
          mimeType: xFile.mimeType,
        );
        if (kind == AttachmentDraftKind.image &&
            !widget.imageAttachmentsEnabled) {
          skippedImageCount += 1;
          continue;
        }
        if (kind == AttachmentDraftKind.image) {
          final attachment = await _prepareImageAttachmentDraft(
            file: xFile,
            name: file.name,
            initialBytes: file.bytes,
          );
          if (attachment != null) {
            attachments.add(attachment);
          }
          continue;
        }
        attachments.add(
          PendingAttachmentDraft(
            file: xFile,
            name: file.name,
            kind: kind,
            sizeBytes: await _resolvePickedFileSize(file: file, xFile: xFile),
          ),
        );
      }
      if (attachments.isEmpty) {
        if (skippedImageCount > 0) {
          _showImageAttachmentsDisabledSnackBar();
          return;
        }
        throw Exception(
          'The selected files are not accessible on this device.',
        );
      }
      _appendPendingAttachments(attachments);
      if (skippedImageCount > 0) {
        _showImageAttachmentsDisabledSnackBar();
      }
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$error')));
    }
  }

  Future<void> _confirmCancelRecording() async {
    if (!_isRecording) {
      return;
    }

    final shouldDiscard = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          title: const Text('Discard voice note?'),
          content: const Text(
            'This recording will be deleted and will not be sent to Codex.',
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('Keep recording'),
            ),
            FilledButton(
              onPressed: () => Navigator.of(context).pop(true),
              child: const Text('Discard'),
            ),
          ],
        );
      },
    );

    if (shouldDiscard == true) {
      await _discardRecording();
    }
  }

  Future<void> _startRecording() async {
    if (_isRecording || widget.isBusy || _isSubmittingAttachments) {
      return;
    }

    try {
      await widget.onBeginRecording();
      await _audioRecorder.start();
      _recordingStopwatch = Stopwatch()..start();
      _recordingTicker?.cancel();
      _recordingTicker = Timer.periodic(const Duration(seconds: 1), (_) {
        if (mounted) {
          setState(() {});
        }
      });
      setState(() {
        _isRecording = true;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$error')));
    }
  }

  Future<void> _stopRecordingAndSend() async {
    if (!_isRecording) {
      return;
    }

    final revision = ++_submissionRevision;
    final prompt = widget.controller.text.trim();
    final sendAudio = widget.onSendAudio;
    final sendAttachments = widget.onSendAttachments;
    final updateOriginDraft = widget.onBackgroundDraftChanged;
    final originOptions = widget.draft.codexRunOptions;
    final stagedAttachments = List<PendingAttachmentDraft>.from(
      _pendingAttachments,
    );
    final recorder = _audioRecorder;
    _audioRecorder = widget.audioRecorderFactory();
    _recordingTicker?.cancel();
    _recordingStopwatch?.stop();
    _recordingStopwatch = null;
    setState(() { _isRecording = false; _isSubmittingAttachments = true; });
    XFile? stoppedFile;
    try {
      stoppedFile = await recorder.stop();
    } catch (error) {
      if (mounted && revision == _submissionRevision) {
        setState(() { _isSubmittingAttachments = false; });
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('No se pudo finalizar el audio: $error')));
      }
      return;
    } finally {
      // Release this recorder before saving can overlap a new recording.
      try { await recorder.dispose(); } catch (_) { /* Keep a successfully stopped audio available for saving. */ }
    }

    final audioFile = stoppedFile;
    if (mounted && revision == _submissionRevision) {
      setState(() { _isRecording = false; });
    }

    if (audioFile == null) {
      if (mounted && revision == _submissionRevision) {
        setState(() { _isSubmittingAttachments = false; });
      }
      return;
    }

    if (mounted && revision == _submissionRevision) {
      setState(() {
        _isSubmittingAttachments = true;
      });
    }

    var didSend = false;
    var usedAttachmentsFlow = false;
    try {
      if (stagedAttachments.isNotEmpty) {
        usedAttachmentsFlow = true;
        var audioName = 'voice-note.m4a';
        try {
          final resolvedName = audioFile.name.trim();
          if (resolvedName.isNotEmpty) {
            audioName = resolvedName;
          }
        } catch (_) {
          audioName = 'voice-note.m4a';
        }
        final audioAttachment = PendingAttachmentDraft(
          file: audioFile,
          name: audioName,
          kind: AttachmentDraftKind.audio,
          isVoiceNote: true,
        );
        final attachments = <PendingAttachmentDraft>[
          ...stagedAttachments,
          audioAttachment,
        ];
        didSend = await sendAttachments(
          attachments,
          prompt: prompt.isEmpty ? null : prompt,
        );
      } else {
        didSend = await sendAudio(
          audioFile,
          message: prompt.isEmpty ? null : prompt,
        );
      }
    } catch (_) {
      didSend = false;
    } finally {
      if (didSend) await recorder.cleanup(audioFile);
    }
    if (!mounted || revision != _submissionRevision) {
      updateOriginDraft?.call(ComposerDraft(
        text: didSend ? '' : prompt, codexRunOptions: originOptions,
        attachments: didSend ? const [] : [
          ...stagedAttachments,
          PendingAttachmentDraft(file: audioFile, name: audioFile.name, kind: AttachmentDraftKind.audio, isVoiceNote: true),
        ],
      ));
      return;
    }
    setState(() {
      _isSubmittingAttachments = false;
    });
    if (didSend) {
      setState(() {
        _pendingAttachments.clear();
        _attachmentsExpanded = true;
      });
      if (widget.controller.text.trim() == prompt) widget.controller.clear();
      _emitDraftChanged();
      return;
    }
    setState(() {
      _pendingAttachments.add(PendingAttachmentDraft(
        file: audioFile, name: audioFile.name, kind: AttachmentDraftKind.audio, isVoiceNote: true));
    });
    _emitDraftChanged();
    if (usedAttachmentsFlow) { return; }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Voice note send failed.'),
        duration: Duration(seconds: 2),
      ),
    );
  }

  Future<void> _handlePrimaryAction() async {
    if (_isSubmittingAttachments) {
      return;
    }
    if (_slashQuery != null) {
      await _selectHighlightedSlashCommand();
      return;
    }
    if (_pendingAttachments.isNotEmpty) {
      final attachments = List<PendingAttachmentDraft>.from(
        _pendingAttachments,
      );
      final prompt = widget.controller.text.trim();
      final revision = ++_submissionRevision;
      final updateOriginDraft = widget.onBackgroundDraftChanged;
      final originOptions = widget.draft.codexRunOptions;
      if (mounted) {
        setState(() {
          _isSubmittingAttachments = true;
        });
      }
      final didSend = await _sendPendingAttachments(
        attachments,
        prompt: prompt.isEmpty ? null : prompt,
      );
      if (!mounted || revision != _submissionRevision) {
        // Already sent from another chat: it must not wait there to go twice.
        if (didSend) {
          updateOriginDraft?.call(ComposerDraft(codexRunOptions: originOptions));
        }
        return;
      }
      if (didSend) {
        setState(() {
          _pendingAttachments.clear();
          _isSubmittingAttachments = false;
        });
        if (widget.controller.text.trim() == prompt) widget.controller.clear();
        _emitDraftChanged();
      } else {
        setState(() {
          _isSubmittingAttachments = false;
        });
      }
      return;
    }

    await widget.onSend();
  }

  Future<void> _discardRecording() async {
    if (!_isRecording) {
      return;
    }

    final recorder = _audioRecorder;
    _audioRecorder = widget.audioRecorderFactory();
    _recordingTicker?.cancel();
    _recordingStopwatch?.stop();
    await recorder.cancel();
    await recorder.dispose();

    _recordingStopwatch = null;
    if (mounted) {
      setState(() {
        _isRecording = false;
      });
    }
  }

  void _removePendingAttachment(PendingAttachmentDraft attachment) {
    setState(() {
      _pendingAttachments.removeWhere(
        (item) => item.identityKey == attachment.identityKey,
      );
    });
    _emitDraftChanged();
  }

  void _setPendingAttachmentRole(
    PendingAttachmentDraft attachment,
    ProjectAssetRole? role,
  ) {
    final index = _pendingAttachments.indexWhere(
      (item) => item.identityKey == attachment.identityKey,
    );
    if (index < 0) {
      return;
    }
    setState(() {
      _pendingAttachments[index] = _pendingAttachments[index].copyWith(
        projectAssetRole: role,
      );
    });
    _emitDraftChanged();
  }

  void _clearPendingAttachments() {
    if (_pendingAttachments.isEmpty) {
      return;
    }
    setState(() {
      _pendingAttachments.clear();
      _attachmentsExpanded = true;
    });
    _emitDraftChanged();
  }

  void _toggleAttachmentsExpanded() {
    if (_pendingAttachments.isEmpty) {
      return;
    }
    setState(() {
      _attachmentsExpanded = !_attachmentsExpanded;
    });
  }

  bool _appendPendingAttachments(List<PendingAttachmentDraft> attachments) {
    if (attachments.isEmpty || !mounted) {
      return false;
    }

    final existingPaths =
        _pendingAttachments.map((item) => item.identityKey).toSet();
    final uniqueAttachments = attachments
        .where((attachment) => !existingPaths.contains(attachment.identityKey))
        .toList();
    if (uniqueAttachments.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Those attachments are already in the tray.'),
          duration: Duration(seconds: 1),
        ),
      );
      return false;
    }

    setState(() {
      _pendingAttachments.addAll(uniqueAttachments);
      _attachmentsExpanded = true;
    });
    _emitDraftChanged();
    return true;
  }

  Future<PendingAttachmentDraft?> _prepareImageAttachmentDraft({
    required XFile file,
    required String name,
    Uint8List? initialBytes,
  }) async {
    final originalBytes = initialBytes ?? await file.readAsBytes();
    if (!mounted) {
      return null;
    }
    final result = await Navigator.of(context).push<ImageEditorResult>(
      MaterialPageRoute<ImageEditorResult>(
        fullscreenDialog: true,
        builder: (context) {
          return ImageEditorScreen(imageBytes: originalBytes, fileName: name);
        },
      ),
    );
    if (!mounted) {
      return null;
    }
    if (result == null) {
      return null;
    }

    final selectedBytes = result.bytes ?? originalBytes;
    final selectedName = result.fileName ?? name;
    final selectedFile = result.bytes == null
        ? file
        : XFile.fromData(
            selectedBytes,
            name: selectedName,
            mimeType: 'image/png',
            path: selectedName,
          );
    return PendingAttachmentDraft(
      file: selectedFile,
      name: selectedName,
      kind: AttachmentDraftKind.image,
      sizeBytes: selectedBytes.length,
      previewBytes: selectedBytes,
    );
  }

  Future<int?> _resolvePickedFileSize({
    required PlatformFile file,
    required XFile xFile,
  }) async {
    if (file.size > 0) {
      return file.size;
    }
    try {
      final length = await xFile.length();
      return length > 0 ? length : null;
    } catch (_) {
      return null;
    }
  }

  bool _canAcceptPastedImages() {
    return mounted &&
        _composerFocusNode.hasFocus &&
        widget.imageAttachmentsEnabled &&
        !widget.isBusy &&
        !_isSubmittingAttachments &&
        !_isRecording;
  }

  Future<bool> _sendPendingAttachments(
    List<PendingAttachmentDraft> attachments, {
    String? prompt,
  }) async {
    final sanitizedAttachments = _filterDisallowedImageAttachments(attachments);
    if (sanitizedAttachments.isEmpty) {
      if (mounted) {
        _showImageAttachmentsDisabledSnackBar();
      }
      return false;
    }

    try {
      final didSend = await widget.onSendAttachments(
        sanitizedAttachments,
        prompt: prompt,
      );
      if (!mounted) {
        return didSend;
      }
      if (!didSend) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Attachment send failed. Draft kept for retry.'),
            duration: Duration(seconds: 2),
          ),
        );
        return false;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Attachment job accepted.'),
          duration: Duration(seconds: 1),
        ),
      );
      return true;
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Attachment send failed. Draft kept for retry. $error',
            ),
            duration: const Duration(seconds: 2),
          ),
        );
      }
      return false;
    }
  }

  void _resetRecorderForSessionChange() {
    if (_isRecording) {
      unawaited(_audioRecorder.cancel());
    }
    _recordingTicker?.cancel();
    _recordingTicker = null;
    _recordingStopwatch = null;
    _audioRecorder.dispose();
    _audioRecorder = widget.audioRecorderFactory();
    if (mounted) {
      setState(() {
        _isRecording = false;
      });
    } else {
      _isRecording = false;
    }
  }

  void _applyDraft(ComposerDraft draft, {required bool notifyParent}) {
    final nextText = draft.text;
    if (widget.controller.text != nextText) {
      _isApplyingDraft = true;
      try {
        widget.controller.value = TextEditingValue(
          text: nextText,
          selection: TextSelection.collapsed(offset: nextText.length),
        );
      } finally {
        _isApplyingDraft = false;
      }
    }

    final nextAttachments = _filterDisallowedImageAttachments(
      draft.attachments,
    );
    if (mounted) {
      setState(() {
        _hasText = nextText.trim().isNotEmpty;
        _pendingAttachments
          ..clear()
          ..addAll(nextAttachments);
        if (_pendingAttachments.isEmpty) {
          _attachmentsExpanded = true;
        }
      });
    } else {
      _hasText = nextText.trim().isNotEmpty;
      _pendingAttachments
        ..clear()
        ..addAll(nextAttachments);
    }

    if (notifyParent) {
      _emitDraftChanged();
    }
  }

  void _emitDraftChanged() {
    widget.onDraftChanged(
      ComposerDraft(
        text: widget.controller.text,
        attachments: List<PendingAttachmentDraft>.from(_pendingAttachments),
        codexRunOptions: widget.draft.codexRunOptions,
      ),
    );
  }

  bool _sameDraftAttachments(
    List<PendingAttachmentDraft> left,
    List<PendingAttachmentDraft> right,
  ) {
    if (identical(left, right)) {
      return true;
    }
    if (left.length != right.length) {
      return false;
    }
    for (var index = 0; index < left.length; index += 1) {
      if (left[index].identityKey != right[index].identityKey) {
        return false;
      }
    }
    return true;
  }

  Future<void> _handlePastedImages(
    List<ClipboardImagePastePayload> images,
  ) async {
    if (images.isEmpty || !mounted) {
      return;
    }
    if (!widget.imageAttachmentsEnabled) {
      _showImageAttachmentsDisabledSnackBar();
      return;
    }

    final attachments = <PendingAttachmentDraft>[];
    for (final image in images) {
      final attachment = await _prepareImageAttachmentDraft(
        file: XFile.fromData(
          image.bytes,
          name: image.fileName,
          mimeType: image.mimeType,
          path: image.fileName,
        ),
        name: image.fileName,
        initialBytes: image.bytes,
      );
      if (attachment != null) {
        attachments.add(attachment);
      }
    }

    if (attachments.isEmpty) {
      return;
    }

    _appendPendingAttachments(attachments);
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          attachments.length == 1
              ? 'Image pasted into the attachment tray.'
              : '${attachments.length} images pasted into the attachment tray.',
        ),
        duration: const Duration(seconds: 1),
      ),
    );
  }

  List<PendingAttachmentDraft> _filterDisallowedImageAttachments(
    List<PendingAttachmentDraft> attachments,
  ) {
    if (widget.imageAttachmentsEnabled) {
      return List<PendingAttachmentDraft>.from(attachments);
    }
    return attachments.where((attachment) => !attachment.isImage).toList();
  }

  void _showImageAttachmentsDisabledSnackBar() {
    if (!mounted) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Image attachments are disabled on this server.'),
        duration: Duration(seconds: 2),
      ),
    );
  }

  String _composerHintText() {
    if (_pendingAttachments.isEmpty) {
      return widget.hintText;
    }
    if (_pendingAttachments.length == 1 && _pendingAttachments.first.isAudio) {
      return 'Add text for this voice note';
    }
    if (_pendingAttachments.length == 1 && _pendingAttachments.first.isVideo) {
      return 'Add text for this video';
    }
    if (_pendingAttachments.length == 1 && _pendingAttachments.first.isImage) {
      return 'Add text for this image';
    }
    if (_pendingAttachments.length == 1 && _pendingAttachments.first.isCad) {
      return 'Add instructions for this CAD file';
    }
    return 'Add text for these attachments';
  }

  AttachmentDraftKind _resolveAttachmentKind({
    required String fileName,
    String? mimeType,
  }) {
    final normalizedMimeType = mimeType?.trim().toLowerCase();
    if (isCadAttachmentDraftInput(fileName: fileName, mimeType: mimeType)) {
      return AttachmentDraftKind.cad;
    }
    if (normalizedMimeType != null && normalizedMimeType.startsWith('image/')) {
      return AttachmentDraftKind.image;
    }
    if (isVideoAttachmentDraftInput(fileName: fileName, mimeType: mimeType)) {
      return AttachmentDraftKind.video;
    }
    if (isAudioAttachmentDraftInput(fileName: fileName, mimeType: mimeType)) {
      return AttachmentDraftKind.audio;
    }
    final normalizedName = fileName.toLowerCase();
    if (_looksLikeImagePath(normalizedName)) {
      return AttachmentDraftKind.image;
    }
    return AttachmentDraftKind.file;
  }

  bool _looksLikeImagePath(String value) {
    return value.endsWith('.bmp') ||
        value.endsWith('.gif') ||
        value.endsWith('.jpeg') ||
        value.endsWith('.jpg') ||
        value.endsWith('.png') ||
        value.endsWith('.tif') ||
        value.endsWith('.tiff') ||
        value.endsWith('.webp');
  }

  String _formatDuration() {
    final elapsed = _recordingStopwatch?.elapsed ?? Duration.zero;
    final minutes = elapsed.inMinutes.toString().padLeft(2, '0');
    final seconds = (elapsed.inSeconds % 60).toString().padLeft(2, '0');
    return '$minutes:$seconds';
  }

  void _showVoiceUnavailableMessage() {
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(SnackBar(content: Text(widget.voiceStatusText)));
  }
}

enum AttachmentDraftKind { image, audio, video, cad, file }

enum _AttachmentSourceAction { image, file }

class PendingAttachmentDraft {
  const PendingAttachmentDraft({
    required this.file,
    required this.name,
    required this.kind,
    this.sizeBytes,
    this.previewBytes,
    this.projectAssetRole,
    this.isVoiceNote = false,
  });

  final XFile file;
  final String name;
  final AttachmentDraftKind kind;
  final int? sizeBytes;
  final Uint8List? previewBytes;
  final ProjectAssetRole? projectAssetRole;

  /// Grabada en el composer (no es un archivo de audio elegido).
  final bool isVoiceNote;

  bool get isImage => kind == AttachmentDraftKind.image;

  bool get isAudio => kind == AttachmentDraftKind.audio;

  bool get isVideo => kind == AttachmentDraftKind.video;

  bool get isCad => kind == AttachmentDraftKind.cad;

  String get badgeLabel {
    if (isImage) {
      return 'Image';
    }
    if (isAudio) {
      return 'Audio';
    }
    if (isVideo) {
      return 'Video';
    }
    if (isCad) {
      return 'CAD';
    }
    return 'File';
  }

  String get identityKey => '${kind.name}:$name:${sizeBytes ?? 0}';

  PendingAttachmentDraft copyWith({ProjectAssetRole? projectAssetRole}) {
    return PendingAttachmentDraft(
      file: file,
      name: name,
      kind: kind,
      sizeBytes: sizeBytes,
      previewBytes: previewBytes,
      projectAssetRole: projectAssetRole,
      isVoiceNote: isVoiceNote,
    );
  }
}

@visibleForTesting
bool isAudioAttachmentDraftInput({required String fileName, String? mimeType}) {
  final normalizedMimeType = (mimeType ?? '').trim().toLowerCase();
  if (normalizedMimeType.startsWith('audio/')) {
    return true;
  }
  final normalizedName = fileName.trim().toLowerCase();
  return normalizedName.endsWith('.aac') ||
      normalizedName.endsWith('.aif') ||
      normalizedName.endsWith('.aiff') ||
      normalizedName.endsWith('.amr') ||
      normalizedName.endsWith('.flac') ||
      normalizedName.endsWith('.m4a') ||
      normalizedName.endsWith('.mp3') ||
      normalizedName.endsWith('.oga') ||
      normalizedName.endsWith('.ogg') ||
      normalizedName.endsWith('.opus') ||
      normalizedName.endsWith('.wav') ||
      normalizedName.endsWith('.webm');
}

@visibleForTesting
bool isVideoAttachmentDraftInput({required String fileName, String? mimeType}) {
  final normalizedMimeType = (mimeType ?? '').trim().toLowerCase();
  if (normalizedMimeType.startsWith('video/')) {
    return true;
  }
  final normalizedName = fileName.trim().toLowerCase();
  return normalizedName.endsWith('.avi') ||
      normalizedName.endsWith('.m4v') ||
      normalizedName.endsWith('.mkv') ||
      normalizedName.endsWith('.mov') ||
      normalizedName.endsWith('.mp4') ||
      normalizedName.endsWith('.mpeg') ||
      normalizedName.endsWith('.mpg');
}

@visibleForTesting
bool isCadAttachmentDraftInput({required String fileName, String? mimeType}) {
  return isCadAttachment(fileName: fileName, mimeType: mimeType);
}

@visibleForTesting
Widget buildComposerVoiceRecordingHarnessForTest({
  String sessionId = 'test-session',
  required TextEditingController controller,
  required AudioNoteRecorder Function() audioRecorderFactory,
  required Future<bool> Function(XFile audioFile, {String? message})
      onSendAudio,
  required Future<bool> Function(List<XFile> attachments, {String? prompt})
      onSendAttachments,
  Future<bool> Function()? onSend,
  String stagedText = '',
  bool stageAttachment = false,
  bool isProjectFactoryIntake = false,
  SlashCommandContext slashCommandContext = const SlashCommandContext(),
  Future<bool> Function(String commandId, String payload)? onSlashCommand,
  ValueChanged<ComposerDraft>? onBackgroundDraftChanged,
}) {
  return ChatComposer(
    onBackgroundDraftChanged: onBackgroundDraftChanged,
    sessionId: sessionId,
    controller: controller,
    draft: ComposerDraft(
      text: stagedText,
      attachments: stageAttachment
          ? <PendingAttachmentDraft>[
              PendingAttachmentDraft(
                file: XFile.fromData(
                  Uint8List.fromList(const <int>[1, 2, 3]),
                  name: 'staged-note.txt',
                  mimeType: 'text/plain',
                  path: 'staged-note.txt',
                ),
                name: 'staged-note.txt',
                kind: AttachmentDraftKind.file,
                sizeBytes: 3,
              ),
            ]
          : const <PendingAttachmentDraft>[],
    ),
    onDraftChanged: (_) {},
    onSend: onSend ?? () async => false,
    onSendAudio: onSendAudio,
    onSendAttachments: (attachments, {prompt}) {
      return onSendAttachments(
        attachments.map((attachment) => attachment.file).toList(),
        prompt: prompt,
      );
    },
    onBeginRecording: () async {},
    onSlashCommand: onSlashCommand ?? (_, __) async => false,
    slashCommandContext: slashCommandContext,
    audioRecorderFactory: audioRecorderFactory,
    isBusy: false,
    voiceEnabled: true,
    imageAttachmentsEnabled: true,
    fileAttachmentsEnabled: true,
    voiceStatusText: 'Audio transcription ready.',
    isProjectFactoryIntake: isProjectFactoryIntake,
  );
}

class ComposerDraft {
  const ComposerDraft({
    this.text = '',
    this.attachments = const <PendingAttachmentDraft>[],
    this.codexRunOptions = const CodexRunOptions(),
  });

  final String text;
  final List<PendingAttachmentDraft> attachments;
  final CodexRunOptions codexRunOptions;

  bool get isEmpty =>
      text.trim().isEmpty && attachments.isEmpty && codexRunOptions.isEmpty;
}

class VoiceStatusCard extends StatelessWidget {
  const VoiceStatusCard({
    super.key,
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.color,
    this.trailing,
    this.titleMaxLines = 1,
    this.subtitleMaxLines = 2,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final Color color;
  final Widget? trailing;
  final int titleMaxLines;
  final int subtitleMaxLines;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: const Color(0xFF1F2126),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        children: <Widget>[
          Icon(icon, color: color),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Text(
                  title,
                  maxLines: titleMaxLines,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 2),
                Text(
                  subtitle,
                  maxLines: subtitleMaxLines,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: Color(0xFF939BAD)),
                ),
              ],
            ),
          ),
          if (trailing != null) ...<Widget>[
            const SizedBox(width: 12),
            trailing!,
          ],
        ],
      ),
    );
  }
}

class _PendingAttachmentTray extends StatelessWidget {
  const _PendingAttachmentTray({
    required this.attachments,
    required this.busy,
    required this.isProjectFactoryIntake,
    required this.onRemove,
    required this.onRoleChanged,
    required this.onClearAll,
    required this.expanded,
    required this.onToggleExpanded,
  });

  final List<PendingAttachmentDraft> attachments;
  final bool busy;
  final bool isProjectFactoryIntake;
  final ValueChanged<PendingAttachmentDraft> onRemove;
  final void Function(
    PendingAttachmentDraft attachment,
    ProjectAssetRole? role,
  ) onRoleChanged;
  final VoidCallback onClearAll;
  final bool expanded;
  final VoidCallback onToggleExpanded;

  @override
  Widget build(BuildContext context) {
    final imageCount =
        attachments.where((attachment) => attachment.isImage).length;
    final audioCount =
        attachments.where((attachment) => attachment.isAudio).length;
    final videoCount =
        attachments.where((attachment) => attachment.isVideo).length;
    final fileCount = attachments.length - imageCount - audioCount - videoCount;

    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: const Color(0xFF1F2126),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: const Color(0xFF353840)),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          LayoutBuilder(
            builder: (context, constraints) {
              final useStackedHeader = constraints.maxWidth < 320;
              final statusPill = StatusPill(
                label: '${attachments.length} selected',
                backgroundColor: const Color(0xFF26282E),
                foregroundColor: const Color(0xFFCBCED7),
              );

              if (useStackedHeader) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(
                      children: <Widget>[
                        const Expanded(
                          child: Text(
                            'Attachments ready',
                            style: TextStyle(fontWeight: FontWeight.w700),
                          ),
                        ),
                        const SizedBox(width: 8),
                        statusPill,
                        IconButton(
                          onPressed: onToggleExpanded,
                          tooltip: expanded
                              ? 'Collapse attachments'
                              : 'Expand attachments',
                          icon: Icon(
                            expanded
                                ? Icons.expand_less_rounded
                                : Icons.expand_more_rounded,
                          ),
                        ),
                      ],
                    ),
                    Align(
                      alignment: Alignment.centerRight,
                      child: TextButton(
                        onPressed: busy ? null : onClearAll,
                        child: const Text('Clear all'),
                      ),
                    ),
                  ],
                );
              }

              return Row(
                children: <Widget>[
                  const Expanded(
                    child: Text(
                      'Attachments ready',
                      style: TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  statusPill,
                  const SizedBox(width: 8),
                  IconButton(
                    onPressed: onToggleExpanded,
                    tooltip: expanded
                        ? 'Collapse attachments'
                        : 'Expand attachments',
                    icon: Icon(
                      expanded
                          ? Icons.expand_less_rounded
                          : Icons.expand_more_rounded,
                    ),
                  ),
                  const SizedBox(width: 4),
                  TextButton(
                    onPressed: busy ? null : onClearAll,
                    child: const Text('Clear all'),
                  ),
                ],
              );
            },
          ),
          const SizedBox(height: 4),
          Align(
            alignment: Alignment.centerLeft,
            child: Text(
              _buildAttachmentTraySummary(
                totalCount: attachments.length,
                imageCount: imageCount,
                audioCount: audioCount,
                videoCount: videoCount,
                fileCount: fileCount,
              ),
              style: const TextStyle(color: Color(0xFF939BAD), height: 1.4),
            ),
          ),
          if (expanded) ...<Widget>[
            const SizedBox(height: 10),
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 220),
              child: ListView.separated(
                shrinkWrap: true,
                itemCount: attachments.length,
                separatorBuilder: (context, index) => const SizedBox(height: 8),
                itemBuilder: (context, index) {
                  final attachment = attachments[index];
                  return _PendingAttachmentRow(
                    attachment: attachment,
                    busy: busy,
                    showProjectAssetRole: isProjectFactoryIntake,
                    onRemove: () => onRemove(attachment),
                    onRoleChanged: (role) => onRoleChanged(attachment, role),
                  );
                },
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _PendingAttachmentRow extends StatelessWidget {
  const _PendingAttachmentRow({
    required this.attachment,
    required this.busy,
    required this.showProjectAssetRole,
    required this.onRemove,
    required this.onRoleChanged,
  });

  final PendingAttachmentDraft attachment;
  final bool busy;
  final bool showProjectAssetRole;
  final VoidCallback onRemove;
  final ValueChanged<ProjectAssetRole?> onRoleChanged;

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        _AttachmentPreview(attachment: attachment),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: <Widget>[
                  StatusPill(
                    label: attachment.badgeLabel,
                    backgroundColor: attachment.isImage
                        ? const Color(0xFF11352E)
                        : attachment.isAudio
                            ? const Color(0xFF3B1521)
                            : attachment.isVideo
                                ? const Color(0xFF2E245F)
                                : const Color(0xFF26282E),
                    foregroundColor: attachment.isImage
                        ? const Color(0xFF9FF0DC)
                        : attachment.isAudio
                            ? const Color(0xFFFFB3B3)
                            : attachment.isVideo
                                ? const Color(0xFFC9C0FF)
                                : const Color(0xFFCBCED7),
                  ),
                  if (attachment.sizeBytes != null) ...<Widget>[
                    Text(
                      _formatAttachmentSize(attachment.sizeBytes!),
                      style: const TextStyle(
                        color: Color(0xFF939BAD),
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ],
              ),
              const SizedBox(height: 8),
              Text(
                attachment.name,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
              if (showProjectAssetRole) ...<Widget>[
                const SizedBox(height: 8),
                _ProjectAssetRoleSelector(
                  value: attachment.projectAssetRole,
                  enabled: !busy,
                  onChanged: onRoleChanged,
                ),
              ],
            ],
          ),
        ),
        IconButton(
          onPressed: busy ? null : onRemove,
          tooltip: 'Remove attachment',
          icon: const Icon(Icons.close_rounded),
        ),
      ],
    );
  }
}

class _ProjectAssetRoleSelector extends StatelessWidget {
  const _ProjectAssetRoleSelector({
    required this.value,
    required this.enabled,
    required this.onChanged,
  });

  final ProjectAssetRole? value;
  final bool enabled;
  final ValueChanged<ProjectAssetRole?> onChanged;

  @override
  Widget build(BuildContext context) {
    return DropdownButtonFormField<ProjectAssetRole?>(
      initialValue: value,
      isDense: true,
      decoration: const InputDecoration(
        labelText: 'New Project asset',
        contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      ),
      items: <DropdownMenuItem<ProjectAssetRole?>>[
        const DropdownMenuItem<ProjectAssetRole?>(
          value: null,
          child: Text('Chat context only'),
        ),
        for (final role in ProjectAssetRole.values)
          DropdownMenuItem<ProjectAssetRole?>(
            value: role,
            child: Text(role.label),
          ),
      ],
      onChanged: enabled ? onChanged : null,
    );
  }
}

class _AttachmentPreview extends StatelessWidget {
  const _AttachmentPreview({required this.attachment});

  final PendingAttachmentDraft attachment;

  @override
  Widget build(BuildContext context) {
    final previewBytes = attachment.previewBytes;
    if (attachment.isImage && previewBytes != null) {
      return ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: Image.memory(
          previewBytes,
          width: 60,
          height: 60,
          fit: BoxFit.cover,
          errorBuilder: (context, error, stackTrace) {
            return const _AttachmentFallbackIcon(
              icon: Icons.broken_image_outlined,
            );
          },
        ),
      );
    }

    return _AttachmentFallbackIcon(
      icon: attachment.isAudio
          ? Icons.graphic_eq_rounded
          : attachment.isVideo
              ? Icons.movie_outlined
              : Icons.insert_drive_file_outlined,
    );
  }
}

class _AttachmentFallbackIcon extends StatelessWidget {
  const _AttachmentFallbackIcon({required this.icon});

  final IconData icon;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 60,
      height: 60,
      decoration: BoxDecoration(
        color: const Color(0xFF31405F),
        borderRadius: BorderRadius.circular(12),
      ),
      alignment: Alignment.center,
      child: Icon(icon, color: const Color(0xFFE8ECF8)),
    );
  }
}

String _formatAttachmentSize(int sizeBytes) {
  if (sizeBytes < 1024) {
    return '$sizeBytes B';
  }
  if (sizeBytes < 1024 * 1024) {
    return '${(sizeBytes / 1024).toStringAsFixed(1)} KB';
  }
  return '${(sizeBytes / (1024 * 1024)).toStringAsFixed(1)} MB';
}

String _buildAttachmentTraySummary({
  required int totalCount,
  required int imageCount,
  required int audioCount,
  required int videoCount,
  required int fileCount,
}) {
  if (totalCount == 1 && imageCount == 1) {
    return 'One image is ready. Add optional instructions or send it as-is.';
  }
  if (totalCount == 1 && audioCount == 1) {
    return 'One voice note is ready. Add optional instructions or send it as-is.';
  }
  if (totalCount == 1 && videoCount == 1) {
    return 'One video is ready. Tell Codex what to inspect.';
  }
  if (totalCount == 1 && fileCount == 1) {
    return 'One file is ready. Tell Codex what you want from it.';
  }

  final parts = <String>[];
  if (imageCount > 0) {
    parts.add('$imageCount image${imageCount == 1 ? '' : 's'}');
  }
  if (audioCount > 0) {
    parts.add('$audioCount voice note${audioCount == 1 ? '' : 's'}');
  }
  if (videoCount > 0) {
    parts.add('$videoCount video${videoCount == 1 ? '' : 's'}');
  }
  if (fileCount > 0) {
    parts.add('$fileCount file${fileCount == 1 ? '' : 's'}');
  }
  return '${parts.join(' and ')} queued. They will be sent together in one Codex turn.';
}

class _CodexOptionTray extends StatelessWidget {
  const _CodexOptionTray({required this.options});

  final CodexRunOptions options;

  @override
  Widget build(BuildContext context) {
    final pills = <Widget>[
      if (options.profile?.trim().isNotEmpty ?? false)
        StatusPill(
          label: 'profile:${options.profile!.trim()}',
          backgroundColor: const Color(0xFF2D3037),
          foregroundColor: const Color(0xFFB7C8F8),
        ),
      if (options.searchEnabled)
        const StatusPill(
          label: 'search',
          backgroundColor: Color(0xFF1F4D45),
          foregroundColor: Color(0xFFB6F4E4),
        ),
      ...options.skillIds.map(
        (skillId) => StatusPill(
          label: skillId,
          backgroundColor: const Color(0xFF3A2714),
          foregroundColor: const Color(0xFFFFD9A3),
        ),
      ),
      ...options.mcpServerIds.map(
        (serverId) => StatusPill(
          label: 'mcp:$serverId',
          backgroundColor: const Color(0xFF2F2146),
          foregroundColor: const Color(0xFFD9C2FF),
        ),
      ),
      if (options.configOverrides.isNotEmpty)
        const StatusPill(
          label: 'config',
          backgroundColor: Color(0xFF2E3239),
          foregroundColor: Color(0xFFC1C6D1),
        ),
    ];

    return Align(
      alignment: Alignment.centerLeft,
      child: Wrap(spacing: 8, runSpacing: 8, children: pills),
    );
  }
}

class StatusPill extends StatelessWidget {
  const StatusPill({
    super.key,
    required this.label,
    required this.backgroundColor,
    required this.foregroundColor,
  });

  final String label;
  final Color backgroundColor;
  final Color foregroundColor;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: backgroundColor,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: foregroundColor,
          fontSize: 12,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}
