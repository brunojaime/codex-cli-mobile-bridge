/// State of one computer, as its own Bridge reports it (docs/estado-equipos.md).
/// A figure the computer could not read stays null: it is «sin dato», not zero.
library;

double? _double(Object? value) => value is num ? value.toDouble() : null;
int? _int(Object? value) => value is num ? value.round() : null;
Map<String, dynamic> _map(Object? value) =>
    value is Map<String, dynamic> ? value : const <String, dynamic>{};
List<Map<String, dynamic>> _maps(Object? value) => value is List
    ? value.whereType<Map<String, dynamic>>().toList()
    : const <Map<String, dynamic>>[];

/// «14,5».
String formatGb(double value) {
  final text = value.toStringAsFixed(1).replaceAll('.', ',');
  return text.endsWith(',0') ? text.substring(0, text.length - 2) : text;
}

class MachineAlert {
  const MachineAlert({required this.kind, required this.text});

  /// disk, memory, cpu or heat.
  final String kind;

  /// Goes after the name: «quedan 14,5 GB libres».
  final String text;
}

/// Something that is taking up the computer, in plain words.
class MachineOccupant {
  const MachineOccupant({
    required this.name,
    required this.detail,
    required this.kind,
    this.ramGb,
    this.cpuPct,
  });

  final String name;
  final String detail;
  final String kind;
  final double? ramGb;
  final int? cpuPct;
}

/// A group of what was deleted, or of what was kept and why.
class CleanGroup {
  const CleanGroup(
      {required this.label, required this.count, required this.names, this.gb});

  final String label;
  final int count;
  final List<String> names;
  final double? gb;
}

class MachineClean {
  const MachineClean({
    required this.state,
    this.phase = '',
    this.message = '',
    this.done = 0,
    this.total = 0,
    this.before,
    this.free,
    this.finishedAt,
    this.removed = const <CleanGroup>[],
    this.kept = const <CleanGroup>[],
  });

  /// running, done or failed.
  final String state;
  final String phase;
  final String message;
  final int done;
  final int total;
  final double? before;
  final double? free;
  final DateTime? finishedAt;
  final List<CleanGroup> removed;
  final List<CleanGroup> kept;

  bool get running => state == 'running';
  bool get failed => state == 'failed';
  int get keptCount => kept.fold(0, (sum, group) => sum + group.count);

  static MachineClean? fromJson(Object? json) {
    final data = _map(json);
    final state = data['state'];
    if (state is! String || state == 'none') return null;
    final finished = _double(data['finished_at']);
    List<CleanGroup> groups(String key, String label) => [
          for (final row in _maps(data[key]))
            CleanGroup(
              label: '${row[label] ?? ''}',
              count: _int(row['count']) ?? 0,
              gb: _double(row['gb']),
              names: [
                if (row['names'] is List)
                  for (final name in row['names'] as List) '$name',
              ],
            ),
        ];
    return MachineClean(
      state: state,
      phase: '${data['phase'] ?? ''}',
      message: '${data['message'] ?? ''}',
      done: _int(data['done']) ?? 0,
      total: _int(data['total']) ?? 0,
      before: _double(data['free_before_gb']),
      free: _double(data['free_gb']),
      finishedAt: finished == null
          ? null
          : DateTime.fromMillisecondsSinceEpoch((finished * 1000).round()),
      removed: groups('removed', 'label'),
      kept: groups('kept', 'reason'),
    );
  }
}

class MachineState {
  const MachineState({
    this.diskTotalGb,
    this.diskFreeGb,
    this.ramTotalGb,
    this.ramFreeGb,
    this.ramFreePct,
    this.pressure,
    this.cpuPct,
    this.celsius,
    this.thermal,
    this.alerts = const <MachineAlert>[],
    this.occupants,
    this.detailed = false,
    this.clean,
    this.cleaning = false,
  });

  final double? diskTotalGb;
  final double? diskFreeGb;
  final double? ramTotalGb;
  final double? ramFreeGb;
  final int? ramFreePct;

  /// What macOS says about its memory: normal, warning or critical.
  final String? pressure;
  final int? cpuPct;
  final int? celsius;

  /// Heat notice of macOS: normal, moderate, heavy or critical.
  final String? thermal;
  final List<MachineAlert> alerts;

  /// The list of [occupants] was asked for.
  final bool detailed;

  /// Null when the list was not asked for or could not be read.
  final List<MachineOccupant>? occupants;
  final MachineClean? clean;
  final bool cleaning;

  bool isCritical(String kind) => alerts.any((alert) => alert.kind == kind);

  factory MachineState.fromJson(Map<String, dynamic> json) {
    final disk = _map(json['disk']);
    final memory = _map(json['memory']);
    final heat = _map(json['temperature']);
    return MachineState(
      diskTotalGb: _double(disk['total_gb']),
      diskFreeGb: _double(disk['free_gb']),
      ramTotalGb: _double(memory['total_gb']),
      ramFreeGb: _double(memory['available_gb']),
      ramFreePct: _int(memory['available_pct']),
      pressure: memory['pressure'] as String?,
      cpuPct: _int(_map(json['cpu'])['busy_pct']),
      celsius: _int(heat['celsius']),
      thermal: heat['thermal'] as String?,
      alerts: [
        for (final row in _maps(json['alerts']))
          MachineAlert(kind: '${row['kind']}', text: '${row['text']}'),
      ],
      detailed: json.containsKey('occupants'),
      occupants: json['occupants'] is List
          ? [
              for (final row in _maps(json['occupants']))
                MachineOccupant(
                  name: '${row['name']}',
                  detail: '${row['detail'] ?? ''}',
                  kind: '${row['kind'] ?? ''}',
                  ramGb: _double(row['ram_gb']),
                  cpuPct: _int(row['cpu_pct']),
                ),
            ]
          : null,
      clean: MachineClean.fromJson(json['clean']),
      cleaning: json['cleaning'] == true,
    );
  }
}
