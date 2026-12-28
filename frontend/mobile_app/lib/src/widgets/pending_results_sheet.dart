import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';

import '../models/saved_reel.dart';
import '../models/voice_mode.dart';
import '../services/voice_mode_controller.dart';
import 'pending_permissions.dart';
import 'pending_reels.dart';
import 'rich_message_content.dart';

const Color _sheetColor = Color(0xFF141A2A);
final Color _cardColor = Color.alphaBlend(Colors.white10, _sheetColor);

/// «Pendientes»: one card per result. The cross on top closes it (also while
/// reading it, the header stays); opening it shows it whole and lets Bruno tell
/// its role what to do. Everything moves in one single scroll.
class PendingResultsSheet extends StatefulWidget {
  const PendingResultsSheet(
      {super.key,
      required this.controller,
      this.initialRoleId,
      this.permissionId,
      this.onLinkTap});

  final VoiceModeController controller;

  /// Opened from the notice of this permission.
  final String? permissionId;

  /// The role whose pending results show first (the one on screen).
  final String? initialRoleId;

  /// A link inside a result, with the chat session it belongs to.
  final Future<void> Function(String target, String? sessionId)? onLinkTap;

  @override
  State<PendingResultsSheet> createState() => _PendingResultsSheetState();
}

class _PendingResultsSheetState extends State<PendingResultsSheet> {
  String? _expanded;
  String? _roleId;
  final ScrollController _scroll = ScrollController();
  final Map<String, GlobalKey> _cards = <String, GlobalKey>{};

  /// What Bruno is writing in each card.
  final Map<String, TextEditingController> _texts =
      <String, TextEditingController>{};

  /// A double tap must not close the next card too: it lands under the finger.
  Timer? _justClosed;

  @override
  void initState() {
    super.initState();
    final c = widget.controller;
    _roleId = widget.initialRoleId ?? c.currentRoleId;
    // Nothing for this role but something for another: show that one.
    if (c.resultsFor(_roleId).isEmpty &&
        c.reelsFor(_roleId) == 0 &&
        c.results.isNotEmpty) {
      _roleId = c.results.first.roleId;
    }
  }

  @override
  void dispose() {
    _justClosed?.cancel();
    widget.controller.archiveNote = null; // Read.
    _scroll.dispose();
    for (final text in _texts.values) {
      text.dispose();
    }
    super.dispose();
  }

  Future<void> _open(VoiceResult result) async {
    final text = _texts[result.id]?.text;
    Navigator.of(context).maybePop();
    await widget.controller.openResult(result, text: text);
  }

  Future<void> _analyse(SavedReel reel) async {
    Navigator.of(context).maybePop();
    await widget.controller.openReel(reel);
  }

  /// This card is about to shrink or leave while its beginning is above the
  /// screen: go back to where it starts, so what follows shows from its top.
  void _backToStart(String id) {
    final card = _cards[id]?.currentContext?.findRenderObject();
    if (card is! RenderSliver || !_scroll.hasClients) return;
    final above = card.constraints.scrollOffset;
    if (above > 0) _scroll.jumpTo(_scroll.offset - above);
  }

  void _toggle(VoiceResult r) {
    if (_expanded == r.id) {
      _backToStart(r.id);
      setState(() => _expanded = null);
    } else {
      setState(() => _expanded = r.id);
    }
  }

  void _close(VoiceResult r) {
    if (_justClosed?.isActive ?? false) return;
    _justClosed = Timer(const Duration(milliseconds: 300), () {});
    _backToStart(r.id);
    if (_expanded == r.id) _expanded = null;
    widget.controller.archiveResult(r);
  }

  void _undo() {
    final result = widget.controller.undoClose()?.result;
    if (result != null && _roleId != null && _roleId != result.roleId) {
      setState(() => _roleId = result.roleId);
    }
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
        final reels =
            _roleId == VoiceModeController.reelsRoleId && !c.reels.isEmpty;
        final roleName =
            c.roles.where((r) => r.id == _roleId).firstOrNull?.name ?? '';
        return Padding(
          padding:
              EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
          child: SizedBox(
            height: MediaQuery.sizeOf(context).height * 0.75,
            child: Column(
              children: <Widget>[
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 4),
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
                                if (_scroll.hasClients) _scroll.jumpTo(0);
                              }),
                            ),
                          ),
                      ],
                    ),
                  ),
                Expanded(
                  child: CustomScrollView(
                    key: const ValueKey('voice-pending-list'),
                    controller: _scroll,
                    slivers: <Widget>[
                      SliverToBoxAdapter(
                          child: PendingPermissions(
                              controller: c, openId: widget.permissionId)),
                      if (reels)
                        SliverToBoxAdapter(
                          child: PendingReels(
                              controller: c,
                              accent: c.roles
                                      .where((r) => r.id == _roleId)
                                      .firstOrNull
                                      ?.color ??
                                  const Color(0xFF4F8DFD),
                              startOpen: items.isEmpty,
                              onAnalyse: (reel) => unawaited(_analyse(reel)),
                              onLinkTap: widget.onLinkTap),
                        ),
                      if (items.isEmpty && told.isEmpty && !reels)
                        SliverFillRemaining(
                          hasScrollBody: false,
                          child: Center(
                              child: Text(
                                  roleName.isEmpty
                                      ? 'No hay resultados pendientes'
                                      : 'Sin pendientes de $roleName',
                                  key: const ValueKey('voice-pending-empty'),
                                  style:
                                      const TextStyle(color: Colors.white54))),
                        ),
                      for (final r in items) _card(c, r),
                      if (told.isNotEmpty)
                        const SliverToBoxAdapter(
                          child: Padding(
                              key: ValueKey('voice-told-title'),
                              padding: EdgeInsets.fromLTRB(16, 14, 16, 4),
                              child: Text('Ya te lo conté',
                                  style: TextStyle(
                                      color: Colors.white54, fontSize: 13))),
                        ),
                      for (final r in told) _card(c, r),
                      const SliverToBoxAdapter(child: SizedBox(height: 12)),
                    ],
                  ),
                ),
                _bottomBar(c),
              ],
            ),
          ),
        );
      },
    );
  }

  /// «Deshacer», and what could not reach the Bridge yet.
  Widget _bottomBar(VoiceModeController c) {
    final last = c.lastClosed;
    final more = c.undoableCount - 1;
    final note = c.archiveNote ??
        switch (c.unsentArchives) {
          0 => null,
          1 => 'Todavía no pude archivar 1. Sigo probando.',
          final n => 'Todavía no pude archivar $n. Sigo probando.',
        };
    if (last == null && note == null) return const SizedBox.shrink();
    return SafeArea(
      top: false,
      child: Container(
        key: const ValueKey('voice-closed-bar'),
        width: double.infinity,
        color: const Color(0xFF263049),
        padding: const EdgeInsets.fromLTRB(16, 4, 8, 4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            if (note != null)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Text(note,
                    key: const ValueKey('voice-archive-note'),
                    style: const TextStyle(color: Color(0xFFFFD48A))),
              ),
            if (last != null)
              Row(children: <Widget>[
                Expanded(
                  child: Semantics(
                    liveRegion: true,
                    child: Text(
                        'Cerraste «${last.label}»'
                        '${more > 0 ? ' y $more más' : ''}',
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(color: Colors.white)),
                  ),
                ),
                TextButton(
                  key: const ValueKey('voice-closed-undo'),
                  style: TextButton.styleFrom(
                      foregroundColor: const Color(0xFF9CC2FF),
                      minimumSize: const Size(48, 48)),
                  onPressed: _undo,
                  child: const Text('Deshacer'),
                ),
              ]),
          ],
        ),
      ),
    );
  }

  Widget _card(VoiceModeController c, VoiceResult r) {
    final role = c.roles.where((x) => x.id == r.roleId).firstOrNull;
    final accent = role?.color ?? const Color(0xFF4F8DFD);
    final open = _expanded == r.id;
    final side = BorderSide(color: accent.withValues(alpha: 0.5));
    const corner = Radius.circular(14);
    return SliverMainAxisGroup(
      key: _cards.putIfAbsent(r.id, GlobalKey.new),
      slivers: <Widget>[
        PinnedHeaderSliver(
          // Same colour as the sheet around it: what goes under does not show.
          child: Container(
            key: ValueKey('voice-result-${r.id}'),
            color: _sheetColor,
            padding: const EdgeInsets.fromLTRB(12, 5, 12, 0),
            child: _face(
              BoxDecoration(
                color: _cardColor,
                border: Border(top: side, left: side, right: side),
                borderRadius: const BorderRadius.vertical(top: corner),
              ),
              _header(c, r, accent, open),
            ),
          ),
        ),
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 12, 5),
            child: _face(
              BoxDecoration(
                color: _cardColor,
                border: Border(bottom: side, left: side, right: side),
                borderRadius: const BorderRadius.vertical(bottom: corner),
              ),
              _body(c, r, role, accent, open),
            ),
          ),
        ),
      ],
    );
  }

  Widget _face(BoxDecoration decoration, Widget child) => DecoratedBox(
      decoration: decoration,
      child: Material(type: MaterialType.transparency, child: child));

  Widget _header(
      VoiceModeController c, VoiceResult r, Color accent, bool open) {
    final icon = switch (r.kind) {
      'decision' || 'question' => Icons.help_outline,
      'stopped' => Icons.pause_circle_outline,
      'failed' => Icons.error_outline,
      'novedad' => Icons.notifications_none,
      _ => Icons.check_circle_outline,
    };
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Expanded(
          child: Semantics(
            button: true,
            expanded: open,
            child: InkWell(
              key: ValueKey('voice-result-toggle-${r.id}'),
              onTap: () => _toggle(r),
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 48),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(12, 10, 4, 6),
                  child: Row(children: <Widget>[
                    Icon(icon, color: accent, size: 20),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                          r.originLabel == null
                              ? r.heading
                              : '${r.heading} · ${r.originLabel}',
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                              color: Colors.white,
                              fontSize: 16,
                              fontWeight: FontWeight.w600)),
                    ),
                  ]),
                ),
              ),
            ),
          ),
        ),
        // Already told and archived by the Bridge: nothing left to close.
        if (!r.seen)
          IconButton(
            key: ValueKey('voice-result-close-${r.id}'),
            tooltip: 'Archivar ${r.heading}',
            constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
            color: Colors.white70,
            icon: const Icon(Icons.close),
            onPressed: () => _close(r),
          ),
      ],
    );
  }

  Widget _body(VoiceModeController c, VoiceResult r, VoiceRole? role,
      Color accent, bool open) {
    final status = Text('${role?.name ?? ''} · ${r.statusLabel}',
        style: TextStyle(color: accent, fontSize: 12));
    if (!open) {
      return InkWell(
        // The header says it already to screen readers.
        excludeFromSemantics: true,
        borderRadius: const BorderRadius.vertical(bottom: Radius.circular(14)),
        onTap: () => _toggle(r),
        child: Container(
          width: double.infinity,
          padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              status,
              if (r.summary.isNotEmpty) ...<Widget>[
                const SizedBox(height: 6),
                Text(plainMessagePreview(r.summary),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: Colors.white70)),
              ],
            ],
          ),
        ),
      );
    }
    final text = _texts.putIfAbsent(r.id, TextEditingController.new);
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          status,
          if (r.summary.isNotEmpty) ...<Widget>[
            const SizedBox(height: 6),
            _rich(r, r.summary, text, Colors.white70),
          ],
          if (r.request.isNotEmpty) ...<Widget>[
            _label(r.kind == 'question' ? 'Lo que dijiste' : 'Lo que se mandó'),
            _rich(r, r.request, text, Colors.white70),
          ],
          if (r.content.isNotEmpty) ...<Widget>[
            _label(r.kind == 'novedad' ? 'Detalle' : 'Lo que respondió'),
            _rich(r, r.content, text, Colors.white),
          ],
          if (r.originLabel != null) ...<Widget>[
            const SizedBox(height: 10),
            Text(
                r.kind == 'question'
                    ? 'Quedó sin contestar en la ${r.originLabel}. Seguilo acá.'
                    : 'Corre en la ${r.originLabel}: lo que decidas le llega allá.',
                key: const ValueKey('voice-result-origin'),
                style: const TextStyle(color: Colors.white54, fontSize: 12.5)),
          ],
          const SizedBox(height: 10),
          TextField(
            key: const ValueKey('voice-result-text'),
            controller: text,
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
          Align(
            alignment: Alignment.centerRight,
            child: FilledButton.icon(
              key: const ValueKey('voice-result-open'),
              style: FilledButton.styleFrom(
                  backgroundColor: accent, minimumSize: const Size(48, 48)),
              onPressed: () => unawaited(_open(r)),
              icon: const Icon(Icons.forum_outlined, size: 18),
              label: Text('Verlo con ${role?.name ?? 'el equipo'}'),
            ),
          ),
        ],
      ),
    );
  }

  Widget _label(String text) => Padding(
        padding: const EdgeInsets.only(top: 10, bottom: 4),
        child: Text(text,
            style: const TextStyle(color: Colors.white54, fontSize: 12)),
      );

  /// The same viewer of the agents' chat: tables, bold text, links.
  Widget _rich(VoiceResult r, String source, TextEditingController answer,
      Color color) {
    final onLinkTap = widget.onLinkTap;
    return RichMessageContent(
      text: source,
      textColor: color,
      onOptionSelected: (option) => answer.text = option,
      onLinkTap: onLinkTap == null
          ? null
          : (target) => onLinkTap(target, r.sessionId),
    );
  }
}
