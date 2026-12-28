import 'dart:async';

import 'package:flutter/material.dart';

import '../models/saved_reel.dart';
import '../services/voice_mode_controller.dart';
import 'runs_dashboard.dart' show timeAgo;

/// «Reels sin analizar», inside the Pendientes of the Ingeniera.
class PendingReels extends StatefulWidget {
  const PendingReels(
      {super.key,
      required this.controller,
      required this.accent,
      required this.startOpen,
      required this.onAnalyse,
      this.onLinkTap});

  final VoiceModeController controller;
  final Color accent;
  final bool startOpen;
  final void Function(SavedReel reel) onAnalyse;
  final Future<void> Function(String target, String? sessionId)? onLinkTap;

  @override
  State<PendingReels> createState() => _PendingReelsState();
}

class _PendingReelsState extends State<PendingReels> {
  late bool _open = widget.startOpen;

  @override
  Widget build(BuildContext context) {
    final board = widget.controller.reels;
    if (board.isEmpty) return const SizedBox.shrink();
    final note = widget.controller.reelsNote;
    final rows = <SavedReel>[...board.waiting, ...board.told];
    return Padding(
      key: const ValueKey('pending-reels'),
      padding: const EdgeInsets.fromLTRB(12, 6, 12, 4),
      child: Material(
        color: Colors.white10,
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(14),
            side: BorderSide(color: widget.accent.withValues(alpha: 0.5))),
        clipBehavior: Clip.antiAlias,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Semantics(
              button: true,
              expanded: _open,
              child: InkWell(
                key: const ValueKey('pending-reels-toggle'),
                onTap: () => setState(() => _open = !_open),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 48),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    child: Row(children: <Widget>[
                      Icon(Icons.movie_outlined,
                          color: widget.accent, size: 20),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                            board.waiting.isEmpty
                                ? 'Reels analizados · ${board.told.length}'
                                : 'Reels sin analizar · ${board.waiting.length}',
                            style: const TextStyle(
                                color: Colors.white,
                                fontSize: 16,
                                fontWeight: FontWeight.w600)),
                      ),
                      Icon(_open ? Icons.expand_less : Icons.expand_more,
                          color: Colors.white70),
                    ]),
                  ),
                ),
              ),
            ),
            if (_open) ...<Widget>[
              for (final reel in rows) ...<Widget>[
                const Divider(height: 1, color: Colors.white12),
                _row(reel),
              ],
              if (note != null)
                Padding(
                  padding: const EdgeInsets.fromLTRB(12, 4, 12, 10),
                  child: Text(note,
                      key: const ValueKey('pending-reels-note'),
                      style: const TextStyle(color: Color(0xFFFFD48A))),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _row(SavedReel r) {
    final told = r.state == SavedReel.told;
    final failed = r.state == SavedReel.failed;
    final state = r.busy
        ? 'Analizándolo'
        : switch (r.state) {
            SavedReel.preparing => 'Preparándose',
            SavedReel.failed =>
              r.note.isEmpty ? 'No se pudo preparar' : 'No se pudo: ${r.note}',
            SavedReel.told => 'Analizado',
            _ => null,
          };
    final when = timeAgo(r.since, DateTime.now());
    final onLinkTap = widget.onLinkTap;
    return Row(
      children: <Widget>[
        Expanded(
          child: InkWell(
            key: ValueKey('reel-${r.code}'),
            onTap: told || r.busy ? null : () => widget.onAnalyse(r),
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 56),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(12, 8, 4, 8),
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(r.heading,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                            color: told ? Colors.white70 : Colors.white,
                            fontWeight: FontWeight.w600)),
                    const SizedBox(height: 2),
                    Text(
                        <String>[
                          if (when.isNotEmpty) when,
                          if (state != null) state,
                        ].join(' · '),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                            color: failed
                                ? const Color(0xFFFFB4A9)
                                : Colors.white60,
                            fontSize: 13)),
                    if (told && r.idea.isNotEmpty)
                      Text(r.idea,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                              color: Colors.white70, fontSize: 13)),
                  ],
                ),
              ),
            ),
          ),
        ),
        if (failed && !r.busy)
          TextButton(
            key: ValueKey('reel-retry-${r.code}'),
            style: TextButton.styleFrom(
                foregroundColor: const Color(0xFF9CC2FF),
                minimumSize: const Size(48, 48)),
            onPressed: () => unawaited(widget.controller.retryReel(r)),
            child: const Text('Reintentar'),
          ),
        if (onLinkTap != null && r.url.isNotEmpty)
          IconButton(
            key: ValueKey('reel-link-${r.code}'),
            tooltip: 'Ver ${r.heading} en Instagram',
            constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
            color: Colors.white70,
            icon: const Icon(Icons.open_in_new, size: 20),
            onPressed: () => unawaited(onLinkTap(r.url, null)),
          ),
      ],
    );
  }
}
