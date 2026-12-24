import 'dart:async';

import 'package:flutter/foundation.dart';

import '../models/machine_state.dart';
import '../services/api_client.dart';

/// One computer of the fleet and how to reach its Bridge.
class MachineHost {
  const MachineHost({required this.key, required this.label, this.client});
  final String key;
  final String label;
  final ApiClient? client;
}

enum MachineReading {
  /// Asked for the first time and still waiting.
  loading,
  ready,

  /// Off, or it does not answer.
  unreachable,

  /// Its Bridge is from before this existed.
  outdated,
}

class MachineView {
  MachineView(this.host);
  MachineHost host;
  MachineReading reading = MachineReading.loading;
  MachineState? state;
  MachineClean? clean;
  bool starting = false;
  String? error;
  int _asked = 0;
  int _failures = 0;

  bool get cleaning => starting || (clean?.running ?? false);
}

/// Reads the state of every computer straight from its own Bridge.
///
/// Each one is asked on its own: one that is off never delays the others, and
/// what it said before is dropped instead of being shown as current.
class MachinesMonitor extends ChangeNotifier {
  MachinesMonitor({
    required this.hosts,
    this.every = const Duration(seconds: 60),
    this.detailEvery = const Duration(seconds: 5),
    this.cleanEvery = const Duration(seconds: 2),
    this.timeout = const Duration(seconds: 8),
  });

  final List<MachineHost> Function() hosts;
  final Duration every;
  final Duration detailEvery;
  final Duration cleanEvery;
  final Duration timeout;

  final Map<String, MachineView> _views = <String, MachineView>{};
  Timer? _timer;
  Timer? _detailTimer;
  String? _open;
  bool _paused = false;
  bool _disposed = false;

  List<MachineView> get views {
    sync();
    return _views.values.toList();
  }

  MachineView? view(String key) => _views[key];

  /// Computers in a critical state, in fleet order.
  List<MachineView> get critical => [
        for (final view in _views.values)
          if (view.state?.alerts.isNotEmpty ?? false) view,
      ];

  /// Follows the list of computers. True when it changed.
  bool sync() {
    final listed = hosts();
    final before = _signature;
    final old = Map<String, MachineView>.of(_views);
    _views.clear();
    for (final host in listed) {
      final view = old[host.key] ?? MachineView(host);
      if (view.host.client?.baseUrl != host.client?.baseUrl) {
        view
          ..reading = MachineReading.loading
          ..state = null
          .._failures = 0;
      }
      view.host = host;
      _views[host.key] = view;
    }
    return before != _signature;
  }

  String get _signature => [
        for (final view in _views.values)
          '${view.host.key} ${view.host.client?.baseUrl}',
      ].join('|');

  void start() {
    _timer?.cancel();
    if (_paused || _disposed) return;
    _timer = Timer.periodic(every, (_) => unawaited(refresh()));
    unawaited(refresh());
  }

  /// Nobody is looking (app in background).
  void pause() {
    _paused = true;
    _timer?.cancel();
    _detailTimer?.cancel();
  }

  void resume() {
    if (!_paused) return;
    _paused = false;
    start();
    if (_open != null) open(_open!);
  }

  Future<void> refresh() {
    sync();
    return Future.wait([
      for (final view in _views.values.toList())
        if (view.host.key != _open) _read(view, detail: false),
    ]);
  }

  /// The screen shows this computer: it is read in detail and often.
  void open(String key) {
    _open = key;
    _detailTimer?.cancel();
    if (_paused) return;
    unawaited(_loop(key));
  }

  void close() {
    _open = null;
    _detailTimer?.cancel();
  }

  Future<void> _loop(String key) async {
    final view = _views[key];
    if (view == null) return;
    if (view.cleaning && view.reading == MachineReading.ready) {
      await _readClean(view);
    } else {
      await _read(view, detail: true);
    }
    if (_disposed || _paused || _open != key) return;
    _detailTimer?.cancel();
    _detailTimer = Timer(view.cleaning ? cleanEvery : detailEvery,
        () => unawaited(_loop(key)));
  }

  Future<void> _read(MachineView view, {required bool detail}) async {
    final client = view.host.client;
    final asked = ++view._asked;
    if (client == null) {
      view
        ..reading = MachineReading.unreachable
        ..state = null;
      _changed();
      return;
    }
    try {
      final state =
          await client.getMachineState(detail: detail).timeout(timeout);
      if (_disposed || asked != view._asked) return;
      view._failures = 0;
      view.reading = state == null ? MachineReading.outdated : MachineReading.ready;
      if (state != null && detail) view.clean = state.clean;
      view.state = state;
    } catch (_) {
      if (_disposed || asked != view._asked) return;
      // One missed answer is a short cut: the line on the dashboard must not blink.
      if (view.state != null && ++view._failures < 2) return;
      view
        ..reading = MachineReading.unreachable
        ..state = null;
    }
    _changed();
  }

  Future<void> _readClean(MachineView view) async {
    try {
      final clean = await view.host.client!.getMachineClean().timeout(timeout);
      if (_disposed || view.starting) return;
      view.clean = clean;
      _changed();
      // Finished: the free space and the alert have to say how it is now.
      if (!view.cleaning) await _read(view, detail: true);
    } catch (_) {/* A short cut: it is asked again, the cleaning goes on. */}
  }

  /// Starts cleaning [view]'s computer. What to delete is up to its Bridge.
  Future<void> clean(MachineView view) async {
    final client = view.host.client;
    if (client == null || view.cleaning) return;
    view
      ..starting = true
      ..error = null;
    _changed();
    try {
      view.clean = await client.startMachineClean().timeout(timeout);
    } catch (_) {
      view.error = 'No pude empezar a limpiar. Probá de nuevo.';
    }
    view.starting = false;
    _changed();
    if (_open == view.host.key && !_disposed) open(view.host.key);
  }

  void _changed() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _timer?.cancel();
    _detailTimer?.cancel();
    super.dispose();
  }
}
