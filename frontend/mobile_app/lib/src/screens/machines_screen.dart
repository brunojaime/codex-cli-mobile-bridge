import 'package:flutter/material.dart';

import '../models/machine_state.dart';
import '../state/machines_monitor.dart';
import '../widgets/runs_dashboard.dart' show timeAgo;

const _surface = Color(0xFF1B1D21);
const _border = Color(0xFF2B2E35);
const _text = Color(0xFFDCE5FF);
const _muted = Color(0xFF939BAD);
const _teal = Color(0xFF55D6BE);
const _amber = Color(0xFFFFC857);

/// The computers of the fleet: how each one is doing, what is taking it up,
/// and a button to free space.
class MachinesScreen extends StatefulWidget {
  const MachinesScreen({super.key, required this.monitor, this.initial});

  final MachinesMonitor monitor;

  /// The computer to show first; the first critical one if null.
  final String? initial;

  @override
  State<MachinesScreen> createState() => _MachinesScreenState();
}

class _MachinesScreenState extends State<MachinesScreen> {
  String? _selected;

  @override
  void initState() {
    super.initState();
    final views = widget.monitor.views;
    _selected = widget.initial ??
        widget.monitor.critical.firstOrNull?.host.key ??
        views.firstOrNull?.host.key;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      if (_selected != null) widget.monitor.open(_selected!);
      widget.monitor.refresh();
    });
  }

  @override
  void dispose() {
    widget.monitor.close();
    super.dispose();
  }

  void _select(String key) {
    setState(() => _selected = key);
    widget.monitor.open(key);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
          title: const Text('Computadoras',
              style: TextStyle(fontWeight: FontWeight.w700))),
      body: SafeArea(
        child: AnimatedBuilder(
          animation: widget.monitor,
          builder: (context, _) {
            final views = widget.monitor.views;
            final view =
                views.where((v) => v.host.key == _selected).firstOrNull ??
                    views.firstOrNull;
            if (view == null) {
              return const Center(
                child: Padding(
                  padding: EdgeInsets.all(32),
                  child: Text('Todavía no sé qué computadoras hay.',
                      style: TextStyle(color: _muted, fontSize: 15)),
                ),
              );
            }
            return ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
              children: <Widget>[
                Center(
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 640),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: <Widget>[
                        if (views.length > 1)
                          _Selector(
                              views: views,
                              selected: view.host.key,
                              onSelect: _select),
                        const SizedBox(height: 20),
                        _Detail(
                          key: ValueKey('machine-${view.host.key}'),
                          view: view,
                          onClean: () => widget.monitor.clean(view),
                          onRetry: () => widget.monitor.open(view.host.key),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            );
          },
        ),
      ),
    );
  }
}

class _Selector extends StatelessWidget {
  const _Selector(
      {required this.views, required this.selected, required this.onSelect});
  final List<MachineView> views;
  final String selected;
  final ValueChanged<String> onSelect;

  String _short(MachineView view) => switch (view.reading) {
        MachineReading.loading => '…',
        MachineReading.ready => view.state?.diskFreeGb == null
            ? 'sin dato'
            : '${view.state!.diskFreeGb!.round()} GB libres',
        _ => 'sin datos',
      };

  @override
  Widget build(BuildContext context) {
    return Row(
      children: <Widget>[
        for (final (index, view) in views.indexed) ...<Widget>[
          if (index > 0) const SizedBox(width: 8),
          Expanded(
            child: Semantics(
              selected: view.host.key == selected,
              button: true,
              child: Material(
                color: view.host.key == selected
                    ? _teal.withValues(alpha: .12)
                    : _surface,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                  side: BorderSide(
                      color: view.host.key == selected ? _teal : _border),
                ),
                clipBehavior: Clip.antiAlias,
                child: InkWell(
                  key: ValueKey('machine-tab-${view.host.key}'),
                  onTap: () => onSelect(view.host.key),
                  child: Padding(
                    padding:
                        const EdgeInsets.symmetric(vertical: 10, horizontal: 6),
                    child: Column(children: <Widget>[
                      Text(view.host.label,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                              color: _text,
                              fontSize: 15,
                              fontWeight: FontWeight.w600)),
                      const SizedBox(height: 2),
                      Text(_short(view),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                              color: view.state?.isCritical('disk') ?? false
                                  ? _amber
                                  : _muted,
                              fontSize: 12.5)),
                    ]),
                  ),
                ),
              ),
            ),
          ),
        ],
      ],
    );
  }
}

class _Detail extends StatelessWidget {
  const _Detail(
      {super.key,
      required this.view,
      required this.onClean,
      required this.onRetry});
  final MachineView view;
  final VoidCallback onClean;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final state = view.state;
    if (state == null) {
      if (view.reading == MachineReading.loading) {
        return const Padding(
          padding: EdgeInsets.all(40),
          child: Center(child: CircularProgressIndicator()),
        );
      }
      final outdated = view.reading == MachineReading.outdated;
      return Column(children: <Widget>[
        const SizedBox(height: 24),
        Text('Sin datos de ${view.host.label}',
            style: const TextStyle(
                color: _text, fontSize: 17, fontWeight: FontWeight.w600)),
        const SizedBox(height: 6),
        Text(
          outdated
              ? 'Su Bridge es anterior y todavía no informa su estado.'
              : 'Está apagada o no responde.',
          textAlign: TextAlign.center,
          style: const TextStyle(color: _muted, fontSize: 14),
        ),
        if (!outdated)
          TextButton(onPressed: onRetry, child: const Text('Probar de nuevo')),
      ]);
    }
    final occupants = state.occupants;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        _disk(state),
        _memory(state),
        _cpu(state),
        _heat(state),
        const SizedBox(height: 4),
        _CleanBox(view: view, onClean: onClean),
        const Padding(
          padding: EdgeInsets.fromLTRB(2, 28, 2, 10),
          child: Text('Qué la está ocupando',
              style: TextStyle(
                  color: _muted, fontSize: 15, fontWeight: FontWeight.w700)),
        ),
        if (occupants == null)
          Text(state.detailed ? 'No pude ver qué está corriendo.' : 'Mirando…',
              style: const TextStyle(color: _muted, fontSize: 14))
        else if (occupants.isEmpty)
          const Text('Nada que pese.',
              style: TextStyle(color: _muted, fontSize: 14))
        else
          Container(
            decoration: BoxDecoration(
              color: _surface,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: _border),
            ),
            child: Column(children: <Widget>[
              for (final (index, item) in occupants.indexed)
                _OccupantRow(item: item, divider: index > 0),
            ]),
          ),
      ],
    );
  }

  Widget _disk(MachineState state) {
    final free = state.diskFreeGb, total = state.diskTotalGb;
    return _Metric(
      icon: Icons.storage_rounded,
      label: 'Disco',
      value: free == null ? 'sin dato' : '${formatGb(free)} GB libres',
      extra: total == null ? '' : 'de ${total.round()}',
      used: free == null || total == null || total == 0 ? null : 1 - free / total,
      critical: state.isCritical('disk'),
    );
  }

  Widget _memory(MachineState state) {
    final free = state.ramFreeGb, total = state.ramTotalGb;
    final pressure = switch (state.pressure) {
      'normal' => 'con margen',
      'warning' => 'justa',
      'critical' => 'al límite',
      _ => null,
    };
    return _Metric(
      icon: Icons.memory_rounded,
      label: 'Memoria',
      value: free == null ? 'sin dato' : '${formatGb(free)} GB libres',
      extra: [
        if (total != null) 'de ${total.round()}',
        if (pressure != null) pressure,
      ].join(' · '),
      used: state.ramFreePct == null ? null : 1 - state.ramFreePct! / 100,
      critical: state.isCritical('memory'),
    );
  }

  Widget _cpu(MachineState state) => _Metric(
        icon: Icons.speed_rounded,
        label: 'Procesador',
        value: state.cpuPct == null ? 'sin dato' : '${state.cpuPct} % en uso',
        used: state.cpuPct == null ? null : state.cpuPct! / 100,
        critical: state.isCritical('cpu'),
      );

  Widget _heat(MachineState state) {
    final notice = switch (state.thermal) {
      'moderate' => 'se frena un poco por calor',
      'heavy' || 'critical' => 'se frena por calor',
      _ => '',
    };
    return _Metric(
      icon: Icons.thermostat_rounded,
      label: 'Temperatura',
      value: state.celsius == null ? 'no disponible' : '${state.celsius} °C',
      extra: notice,
      used: state.celsius == null ? null : (state.celsius! - 20) / 85,
      critical: state.isCritical('heat'),
    );
  }
}

class _Metric extends StatelessWidget {
  const _Metric({
    required this.icon,
    required this.label,
    required this.value,
    required this.critical,
    this.extra = '',
    this.used,
  });
  final IconData icon;
  final String label;
  final String value;
  final String extra;
  final double? used;
  final bool critical;

  @override
  Widget build(BuildContext context) {
    final color = critical ? _amber : _teal;
    return MergeSemantics(
      child: Padding(
        padding: const EdgeInsets.only(bottom: 16),
        child: Column(children: <Widget>[
          Row(children: <Widget>[
            Icon(critical ? Icons.warning_amber_rounded : icon,
                size: 18, color: critical ? _amber : _muted),
            const SizedBox(width: 8),
            Expanded(
                flex: 3,
                child: Text(label,
                    style: const TextStyle(color: _muted, fontSize: 14.5))),
            const SizedBox(width: 8),
            Expanded(
              flex: 7,
              child: Text.rich(
                TextSpan(children: <InlineSpan>[
                  TextSpan(
                      text: value,
                      style: TextStyle(
                          color: critical ? _amber : _text,
                          fontWeight: FontWeight.w600)),
                  if (extra.isNotEmpty)
                    TextSpan(
                        text: ' $extra', style: const TextStyle(color: _muted)),
                ]),
                textAlign: TextAlign.end,
                style: const TextStyle(fontSize: 14.5),
              ),
            ),
          ]),
          const SizedBox(height: 7),
          ExcludeSemantics(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(3),
              child: LinearProgressIndicator(
                value: (used ?? 0).clamp(0, 1).toDouble(),
                minHeight: 5,
                backgroundColor: _border,
                color: color,
              ),
            ),
          ),
        ]),
      ),
    );
  }
}

class _OccupantRow extends StatelessWidget {
  const _OccupantRow({required this.item, required this.divider});
  final MachineOccupant item;
  final bool divider;

  @override
  Widget build(BuildContext context) {
    final icon = switch (item.kind) {
      'device' => Icons.smartphone_rounded,
      'job' || 'agent' => Icons.smart_toy_outlined,
      'work' => Icons.science_outlined,
      'bridge' => Icons.hub_outlined,
      'service' => Icons.settings_outlined,
      _ => Icons.apps_rounded,
    };
    return MergeSemantics(
      child: Container(
        decoration: BoxDecoration(
          border: divider ? const Border(top: BorderSide(color: _border)) : null,
        ),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
        child: Row(children: <Widget>[
          Icon(icon, size: 20, color: _muted),
          const SizedBox(width: 12),
          Expanded(
            flex: 3,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(item.name,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                        color: _text,
                        fontSize: 14.5,
                        fontWeight: FontWeight.w600)),
                if (item.detail.isNotEmpty)
                  Text(item.detail,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: _muted, fontSize: 13)),
              ],
            ),
          ),
          const SizedBox(width: 12),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.end, children: <Widget>[
            if (item.ramGb != null)
              Text('${formatGb(item.ramGb!)} GB',
                  semanticsLabel: '${formatGb(item.ramGb!)} GB de memoria',
                  style: const TextStyle(color: _text, fontSize: 13.5)),
            if (item.cpuPct != null)
              Text('${item.cpuPct} % proc.',
                  semanticsLabel: '${item.cpuPct} % del procesador',
                  textAlign: TextAlign.end,
                  style: const TextStyle(color: _muted, fontSize: 12.5)),
          ])),
        ]),
      ),
    );
  }
}

class _CleanBox extends StatelessWidget {
  const _CleanBox({required this.view, required this.onClean});
  final MachineView view;
  final VoidCallback onClean;

  @override
  Widget build(BuildContext context) {
    final clean = view.clean;
    if (view.cleaning) {
      final counting = clean != null && clean.total > 0 && clean.running;
      return Semantics(
        liveRegion: true,
        child: Column(
          key: const ValueKey('machine-cleaning'),
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            ClipRRect(
              borderRadius: BorderRadius.circular(3),
              child: LinearProgressIndicator(
                value: counting ? clean.done / clean.total : null,
                minHeight: 5,
                backgroundColor: _border,
                color: _teal,
              ),
            ),
            const SizedBox(height: 10),
            Text(
              counting
                  ? '${clean.phase} · ${clean.done} de ${clean.total}'
                  : '${clean?.phase.isNotEmpty ?? false ? clean!.phase : 'Empezando'}…',
              style: const TextStyle(color: _text, fontSize: 14.5),
            ),
            if (clean?.free != null)
              Text('Ahora hay ${formatGb(clean!.free!)} GB libres',
                  style: const TextStyle(color: _muted, fontSize: 13.5)),
          ],
        ),
      );
    }
    final finished = clean?.finishedAt;
    final recent = clean != null &&
        (finished == null ||
            DateTime.now().difference(finished) < const Duration(hours: 24));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        FilledButton.icon(
          key: const ValueKey('machine-clean'),
          onPressed: onClean,
          icon: const Icon(Icons.cleaning_services_outlined, size: 18),
          label: Text(view.host.key.startsWith('url:')
              ? 'Limpiar'
              : 'Limpiar ${view.host.label}'),
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(48)),
        ),
        const SizedBox(height: 8),
        if (view.error != null)
          Text(view.error!, style: const TextStyle(color: _amber, fontSize: 13.5))
        else if (recent)
          _Result(clean: clean)
        else
          const Text(
            'Borra cachés, temporales y copias de trabajo ya subidas y sin uso.',
            textAlign: TextAlign.center,
            style: TextStyle(color: _muted, fontSize: 13),
          ),
      ],
    );
  }
}

class _Result extends StatelessWidget {
  const _Result({required this.clean});
  final MachineClean clean;

  @override
  Widget build(BuildContext context) {
    final before = clean.before, after = clean.free;
    final gained = before != null && after != null ? after - before : 0;
    final when = timeAgo(clean.finishedAt, DateTime.now());
    return Container(
      key: const ValueKey('machine-clean-result'),
      margin: const EdgeInsets.only(top: 4),
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 6),
      decoration: BoxDecoration(
        color: _surface,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: _border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          if (before != null && after != null)
            Text('Había ${formatGb(before)} GB · quedaron ${formatGb(after)} GB',
                style: const TextStyle(
                    color: _text, fontSize: 16, fontWeight: FontWeight.w700)),
          if (when.isNotEmpty)
            Text('Limpieza de $when'.replaceFirst('de recién', 'recién hecha'),
                style: const TextStyle(color: _muted, fontSize: 13)),
          if (clean.message.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text(clean.message,
                  style: TextStyle(
                      color: clean.failed ? _amber : _text, fontSize: 14)),
            )
          else if (clean.removed.isNotEmpty && gained < .1)
            const Padding(
              padding: EdgeInsets.only(top: 6),
              child: Text('Lo borrado era poco, o lo que está corriendo siguió escribiendo.',
                  style: TextStyle(color: _muted, fontSize: 13.5)),
            ),
          if (clean.removed.isNotEmpty) const SizedBox(height: 8),
          for (final group in clean.removed)
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Row(children: <Widget>[
                Expanded(
                  child: Text('${group.label} (${group.count})',
                      style: const TextStyle(color: _text, fontSize: 14)),
                ),
                if ((group.gb ?? 0) >= .1)
                  Text('${formatGb(group.gb!)} GB',
                      style: const TextStyle(color: _muted, fontSize: 14)),
              ]),
            ),
          if (clean.removed.isNotEmpty || clean.kept.isNotEmpty)
            TextButton(
              key: const ValueKey('machine-clean-list'),
              style: TextButton.styleFrom(padding: EdgeInsets.zero),
              onPressed: () => _showList(context),
              child: Text(clean.kept.isEmpty
                  ? 'Ver qué borré'
                  : 'Ver la lista (${clean.keptCount} sin tocar)'),
            )
          else
            const SizedBox(height: 6),
        ],
      ),
    );
  }

  Future<void> _showList(BuildContext context) => showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        useSafeArea: true,
        showDragHandle: true,
        builder: (context) => DraggableScrollableSheet(
          expand: false,
          initialChildSize: .7,
          maxChildSize: .95,
          builder: (context, controller) => ListView(
            controller: controller,
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 32),
            children: <Widget>[
              if (clean.removed.isNotEmpty)
                const _ListTitle('Borrado', _teal),
              for (final group in clean.removed) _ListGroup(group),
              if (clean.kept.isNotEmpty)
                const _ListTitle('Sin tocar, y por qué', _muted),
              for (final group in clean.kept) _ListGroup(group),
            ],
          ),
        ),
      );
}

class _ListTitle extends StatelessWidget {
  const _ListTitle(this.text, this.color);
  final String text;
  final Color color;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 8, bottom: 10),
        child: Semantics(
          header: true,
          child: Text(text,
              style: TextStyle(
                  color: color, fontSize: 16, fontWeight: FontWeight.w700)),
        ),
      );
}

class _ListGroup extends StatelessWidget {
  const _ListGroup(this.group);
  final CleanGroup group;

  @override
  Widget build(BuildContext context) {
    final label = group.label.isEmpty
        ? ''
        : '${group.label[0].toUpperCase()}${group.label.substring(1)}';
    final names = group.names.take(20).join(', ');
    final rest = group.count - group.names.take(20).length;
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text('$label (${group.count})',
              style: const TextStyle(
                  color: _text, fontSize: 14.5, fontWeight: FontWeight.w600)),
          const SizedBox(height: 2),
          Text(rest > 0 ? '$names y $rest más' : names,
              style: const TextStyle(color: _muted, fontSize: 13, height: 1.35)),
        ],
      ),
    );
  }
}
