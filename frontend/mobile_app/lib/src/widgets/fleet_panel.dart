import 'dart:async';

import 'package:flutter/material.dart';

import '../models/fleet.dart';
import '../services/api_client.dart';

const _okColor = Color(0xFF55D6BE);
const _warnColor = Color(0xFFF2B84B);
const _offColor = Color(0xFF6B7280);
const _cardColor = Color(0xFF22252B);

Color fleetHostColor(FleetHost host) {
  if (!host.reachable) return _offColor;
  if (host.overloaded) return _warnColor;
  return _okColor;
}

/// Chip con el equipo donde corre un chat («Mac», «Lenovo», «Batata»).
class FleetHostBadge extends StatelessWidget {
  const FleetHostBadge({super.key, required this.label, this.color = _okColor});

  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: color.withValues(alpha: 0.5)),
      ),
      child: Text(label,
          style: TextStyle(fontSize: 11, color: color, fontWeight: FontWeight.w600)),
    );
  }
}

/// Dato chico de en qué equipos corre un proyecto: «Corre en Batata».
class FleetProjectHosts extends StatelessWidget {
  const FleetProjectHosts({super.key, required this.overview, required this.labels});

  final FleetOverview overview;
  final List<String> labels;

  Color _colorFor(String label) {
    for (final h in overview.hosts) {
      if (h.label == label) return fleetHostColor(h);
    }
    return _okColor;
  }

  @override
  Widget build(BuildContext context) {
    if (labels.isEmpty) return const SizedBox.shrink();
    return Wrap(
      spacing: 4,
      runSpacing: 2,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: <Widget>[
        const Icon(Icons.dns_outlined, size: 12, color: Color(0xFF939BAD)),
        const Text('Corre en',
            style: TextStyle(fontSize: 11, color: Color(0xFF939BAD))),
        for (final label in labels)
          FleetHostBadge(label: label, color: _colorFor(label)),
      ],
    );
  }
}

/// Chat de otro equipo dentro de la lista de su proyecto; tocarlo lo abre en ese equipo.
class FleetSessionTile extends StatelessWidget {
  const FleetSessionTile({
    super.key,
    required this.session,
    required this.onTap,
    this.selected = false,
    this.hostColor = _okColor,
  });

  final FleetSession session;
  final VoidCallback onTap;
  final bool selected;
  final Color hostColor;

  @override
  Widget build(BuildContext context) {
    final preview = (session.lastMessagePreview ?? '').trim();
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 2),
      decoration: BoxDecoration(
        color: selected ? const Color(0xFF26282E) : Colors.transparent,
        borderRadius: BorderRadius.circular(16),
      ),
      child: ListTile(
        key: ValueKey('fleet-project-session-${session.host}-${session.id}'),
        selected: selected,
        selectedTileColor: Colors.transparent,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        title: Row(
          children: <Widget>[
            Flexible(
              child: Text(session.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
            ),
            const SizedBox(width: 6),
            FleetHostBadge(label: session.hostLabel, color: hostColor),
          ],
        ),
        subtitle: Text(
          session.placementReason != null
              ? session.placementReason!
              : preview.isNotEmpty
                  ? preview
                  : 'Corre en ${session.hostLabel}',
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 12, color: Color(0xFF939BAD)),
        ),
        trailing: session.running
            ? const SizedBox(
                width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
            : const Icon(Icons.open_in_new_rounded, size: 16, color: Color(0xFF939BAD)),
        onTap: onTap,
      ),
    );
  }
}

/// Panel del costado: estado de los equipos, preguntas «¿Lo corro en la Lenovo?»
/// y los chats que corren en los otros equipos, en la misma lista.
class FleetPanel extends StatelessWidget {
  const FleetPanel({
    super.key,
    required this.overview,
    required this.onOpenSession,
    required this.onAnswer,
    this.busyQuestionIds = const <String>{},
    this.selectedSessionId,
    this.showSessionsElsewhere = true,
  });

  /// Con los chats ya repartidos dentro de cada proyecto no hace falta la
  /// lista aparte «En otros equipos».
  final bool showSessionsElsewhere;
  final FleetOverview overview;
  final ValueChanged<FleetSession> onOpenSession;
  final void Function(FleetPlacement question, String choice) onAnswer;
  final Set<String> busyQuestionIds;
  final String? selectedSessionId;

  @override
  Widget build(BuildContext context) {
    final elsewhere = overview.sessionsElsewhere();
    final running = elsewhere.where((s) => s.running).length;
    return Padding(
      padding: const EdgeInsets.fromLTRB(10, 6, 10, 4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Wrap(
            key: const ValueKey('fleet-hosts'),
            spacing: 6,
            runSpacing: 4,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: <Widget>[
              const Text('Equipos',
                  style: TextStyle(fontSize: 12, color: Color(0xFF939BAD))),
              for (final host in overview.hosts)
                Tooltip(
                  message: host.overloadedReasons.isNotEmpty
                      ? host.overloadedReasons.join(' · ')
                      : '${host.label}: ${host.stateLabel}'
                          '${host.availablePct != null ? ' · ${host.availablePct!.round()}% memoria libre' : ''}',
                  child: FleetHostBadge(
                    label: '${host.label}${host.isSelf ? ' (acá)' : ''}'
                        '${host.stateLabel == 'ok' ? '' : ' · ${host.stateLabel}'}',
                    color: fleetHostColor(host),
                  ),
                ),
            ],
          ),
          for (final q in overview.questions)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: FleetQuestionCard(
                key: ValueKey('fleet-question-${q.id}'),
                question: q,
                busy: busyQuestionIds.contains(q.id),
                onAnswer: (choice) => onAnswer(q, choice),
              ),
            ),
          if (showSessionsElsewhere && elsewhere.isNotEmpty)
            Theme(
              data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
              child: ExpansionTile(
                key: const ValueKey('fleet-elsewhere'),
                tilePadding: const EdgeInsets.symmetric(horizontal: 4),
                childrenPadding: EdgeInsets.zero,
                initiallyExpanded: running > 0,
                dense: true,
                title: Text(
                  'En otros equipos (${elsewhere.length}'
                  '${running > 0 ? ' · $running trabajando' : ''})',
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                ),
                children: <Widget>[
                  for (final s in elsewhere)
                    ListTile(
                      key: ValueKey('fleet-session-${s.host}-${s.id}'),
                      dense: true,
                      selected: s.id == selectedSessionId,
                      contentPadding: const EdgeInsets.symmetric(horizontal: 6),
                      leading: Icon(
                        s.running ? Icons.sync_rounded : Icons.chat_bubble_outline,
                        size: 18,
                        color: s.running ? _okColor : const Color(0xFF939BAD),
                      ),
                      title: Text(s.title, maxLines: 1, overflow: TextOverflow.ellipsis),
                      subtitle: Text(
                        s.placementReason == null
                            ? s.workspaceName
                            : '${s.workspaceName} · ${s.placementReason}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontSize: 11),
                      ),
                      trailing: FleetHostBadge(label: s.hostLabel),
                      onTap: () => onOpenSession(s),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

/// Tarjeta con la pregunta y su cuenta regresiva.
class FleetQuestionCard extends StatefulWidget {
  const FleetQuestionCard({
    super.key,
    required this.question,
    required this.onAnswer,
    this.busy = false,
  });

  final FleetPlacement question;
  final ValueChanged<String> onAnswer;
  final bool busy;

  @override
  State<FleetQuestionCard> createState() => _FleetQuestionCardState();
}

class _FleetQuestionCardState extends State<FleetQuestionCard> {
  Timer? _ticker;
  late DateTime _deadline;

  @override
  void initState() {
    super.initState();
    _deadline = DateTime.now().add(Duration(seconds: widget.question.secondsLeft ?? 0));
    _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void didUpdateWidget(covariant FleetQuestionCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.question.secondsLeft != widget.question.secondsLeft) {
      _deadline = DateTime.now().add(Duration(seconds: widget.question.secondsLeft ?? 0));
    }
  }

  @override
  void dispose() {
    _ticker?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final q = widget.question;
    final left = _deadline.difference(DateTime.now());
    final seconds = left.isNegative ? 0 : left.inSeconds;
    final clock = '${seconds ~/ 60}:${(seconds % 60).toString().padLeft(2, '0')}';
    final host = q.questionHostLabel ?? 'Lenovo';
    final fallback = q.fallbackLabel ?? 'Batata';
    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: _cardColor,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: _warnColor.withValues(alpha: 0.6)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(q.questionText ?? '¿Lo corro en la $host?',
              style: const TextStyle(fontWeight: FontWeight.w600)),
          if ((q.title ?? '').isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text(q.title!,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 12, color: Color(0xFF939BAD))),
            ),
          const SizedBox(height: 4),
          Text('Sin respuesta va a $fallback en $clock',
              style: const TextStyle(fontSize: 12, color: Color(0xFF939BAD))),
          const SizedBox(height: 8),
          if (widget.busy)
            const LinearProgressIndicator()
          else
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: <Widget>[
                FilledButton(
                  key: const ValueKey('fleet-answer-yes'),
                  onPressed: () => widget.onAnswer('yes'),
                  child: Text('Sí, $host'),
                ),
                OutlinedButton(
                  key: const ValueKey('fleet-answer-yes-4h'),
                  onPressed: () => widget.onAnswer('yes_4h'),
                  child: const Text('Sí, por 4 horas'),
                ),
                TextButton(
                  key: const ValueKey('fleet-answer-no'),
                  onPressed: () => widget.onAnswer('no'),
                  child: Text('No, a $fallback'),
                ),
              ],
            ),
        ],
      ),
    );
  }
}

/// Diálogo al crear un chat cuando hace falta confirmar la Lenovo. Devuelve la ubicación
/// final (colocada o fallida). Consulta el estado cada pocos segundos: si la pregunta se
/// responde desde otro lado o vence, el diálogo se cierra solo.
class FleetPlacementDialog extends StatefulWidget {
  const FleetPlacementDialog({super.key, required this.client, required this.initial});

  final ApiClient client;
  final FleetPlacement initial;

  @override
  State<FleetPlacementDialog> createState() => _FleetPlacementDialogState();
}

class _FleetPlacementDialogState extends State<FleetPlacementDialog> {
  late FleetPlacement _placement = widget.initial;
  Timer? _poll;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _poll = Timer.periodic(const Duration(seconds: 3), (_) => _refresh());
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  void _finishIfDone() {
    if (!_placement.isQuestion && mounted) {
      _poll?.cancel();
      Navigator.of(context).pop(_placement);
    }
  }

  Future<void> _refresh() async {
    try {
      final next = await widget.client.getPlacement(_placement.id);
      if (!mounted) return;
      setState(() => _placement = next);
      _finishIfDone();
    } catch (_) {
      // reintenta en el próximo ciclo
    }
  }

  Future<void> _answer(String choice) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final next = await widget.client.answerPlacement(_placement.id, choice);
      if (!mounted) return;
      setState(() => _placement = next);
      _finishIfDone();
    } catch (error) {
      if (mounted) setState(() => _error = '$error');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      backgroundColor: const Color(0xFF191B1F),
      title: const Text('¿Dónde corre este chat?'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          FleetQuestionCard(
            question: _placement,
            busy: _busy,
            onAnswer: _answer,
          ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(_error!, style: const TextStyle(color: Color(0xFFFF8A80))),
            ),
        ],
      ),
    );
  }
}
