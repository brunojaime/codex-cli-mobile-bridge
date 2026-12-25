import 'dart:async';

import 'package:flutter/material.dart';

import '../models/pending_permission.dart';
import '../models/run_overview.dart';
import '../services/voice_mode_controller.dart';
import 'interaction_card.dart';

/// «Necesita permiso»: on top of Pendientes, answered right there.
class PendingPermissions extends StatefulWidget {
  const PendingPermissions(
      {super.key, required this.controller, this.openId});

  final VoiceModeController controller;

  /// The one a notification points to: shown whole.
  final String? openId;

  @override
  State<PendingPermissions> createState() => _PendingPermissionsState();
}

class _PendingPermissionsState extends State<PendingPermissions> {
  late final Set<String> _whole = <String>{
    if (widget.openId != null) widget.openId!
  };

  bool _informedOpen = false;

  void _answer(PendingPermission item, InteractionDecision decision) =>
      unawaited(widget.controller.answerPermission(item, decision));

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    final board = c.permissions;
    final informed = c.informed;
    final opened = widget.openId;
    final missing = opened != null &&
        board.waiting.every((p) => p.id != opened) &&
        c.permissionsNote == null;
    if (board.waiting.isEmpty &&
        informed.isEmpty &&
        c.permissionsNote == null &&
        !missing) {
      return const SizedBox.shrink();
    }
    return Padding(
      key: const ValueKey('pending-permissions'),
      padding: const EdgeInsets.fromLTRB(12, 6, 12, 2),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          if (board.waiting.isNotEmpty) _title('Necesita permiso'),
          for (final item in board.waiting) _tile(c, item),
          if (c.permissionsNote != null || missing)
            _title(c.permissionsNote ??
                switch (c.permissionsKnown) {
                  true => 'Ese pedido ya se resolvió.',
                  false => 'No pude consultar el pedido. Sigo probando.',
                  null => 'Buscando el pedido…',
                }),
          if (informed.isNotEmpty) _informedTile(c, informed),
        ],
      ),
    );
  }

  /// Nothing to answer: one line that opens, with its own cross.
  Widget _informedTile(
      VoiceModeController c, List<PendingPermission> informed) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Row(children: <Widget>[
          Expanded(
            child: Semantics(
              button: true,
              expanded: _informedOpen,
              child: InkWell(
                key: const ValueKey('informed-toggle'),
                borderRadius: BorderRadius.circular(10),
                onTap: () => setState(() => _informedOpen = !_informedOpen),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 48),
                  child: Row(children: <Widget>[
                    Icon(_informedOpen ? Icons.expand_less : Icons.expand_more,
                        color: Colors.white54, size: 20),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text(
                          'Siguió sin tu respuesta · ${informed.length}',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                              color: Colors.white70,
                              fontWeight: FontWeight.w600)),
                    ),
                  ]),
                ),
              ),
            ),
          ),
          IconButton(
            key: const ValueKey('informed-close'),
            tooltip: 'Descartar estos avisos',
            constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
            color: Colors.white70,
            icon: const Icon(Icons.close),
            onPressed: c.dismissInformed,
          ),
        ]),
        if (_informedOpen)
          for (final item in informed)
            Padding(
              padding: const EdgeInsets.fromLTRB(26, 3, 12, 3),
              child: Text('${_where(c, item)}: ${item.description}',
                  maxLines: 4,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: Colors.white60, fontSize: 13)),
            ),
      ],
    );
  }

  Widget _title(String text) => Padding(
        padding: const EdgeInsets.only(top: 8, bottom: 4),
        child: Text(text,
            style: const TextStyle(
                color: Colors.white70, fontWeight: FontWeight.w600)),
      );

  String _where(VoiceModeController c, PendingPermission item) => <String>[
        item.project,
        c.roles.where((r) => r.id == item.roleId).firstOrNull?.name ?? '',
        if (item.originLabel != null) item.originLabel!,
      ].where((s) => s.isNotEmpty).join(' · ');

  Widget _tile(VoiceModeController c, PendingPermission item) {
    final busy = c.isAnsweringPermission(item.id);
    final whole = _whole.contains(item.id) || !item.isPermission;
    return Card(
      key: ValueKey('permission-${item.id}'),
      color: Colors.white10,
      margin: const EdgeInsets.symmetric(vertical: 5),
      shape:
          RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(children: <Widget>[
              Expanded(
                child: Text(_where(c, item),
                    style: const TextStyle(
                        color: Colors.white,
                        fontSize: 16,
                        fontWeight: FontWeight.w600)),
              ),
              Text(item.waitedText,
                  style: const TextStyle(color: Colors.white54, fontSize: 12)),
            ]),
            if (item.isPermission) ...<Widget>[
              const SizedBox(height: 6),
              Text(
                  <String>[item.description, ...item.marks]
                      .where((s) => s.isNotEmpty)
                      .join(' · '),
                  style: const TextStyle(color: Colors.white70)),
            ],
            const SizedBox(height: 10),
            if (whole)
              InteractionCard(
                key: ValueKey('permission-card-${item.id}'),
                interaction: item.interaction,
                busy: busy,
                dense: true,
                onDecide: (decision) => c.answerPermission(item, decision),
              )
            else
              Wrap(spacing: 8, runSpacing: 8, children: <Widget>[
                FilledButton(
                  key: ValueKey('permission-allow-${item.id}'),
                  onPressed: busy
                      ? null
                      : () => _answer(item, const InteractionDecision.allow()),
                  child: const Text('Permitir'),
                ),
                OutlinedButton(
                  key: ValueKey('permission-deny-${item.id}'),
                  onPressed: busy
                      ? null
                      : () => _answer(item, const InteractionDecision.deny()),
                  child: const Text('Rechazar'),
                ),
                TextButton(
                  key: ValueKey('permission-whole-${item.id}'),
                  onPressed: () => setState(() => _whole.add(item.id)),
                  child: const Text('Ver todo'),
                ),
              ]),
          ],
        ),
      ),
    );
  }
}
