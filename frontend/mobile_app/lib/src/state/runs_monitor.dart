import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/fleet.dart';
import '../models/run_overview.dart';
import '../services/api_client.dart';
import '../services/panel_hosts_store.dart';
import '../services/run_alerts.dart';
import 'machines_monitor.dart' show MachineHost;

typedef WebSocketConnector = WebSocketChannel Function(Uri uri);

String _cleanUrl(String url) => url.trim().replaceAll(RegExp(r'/+$'), '');

/// Live list of every run of every machine for the dashboard.
///
/// The app talks to each Bridge directly (`WS /ws/runs`), whatever server it
/// is connected to: a machine that is off never delays the others, and
/// Bridges without anything new keep working. The connected Bridge only says
/// which machines exist (`GET /fleet/overview`).
///
/// It also raises alerts when a run starts waiting for the user or finishes,
/// so nobody has to keep the dashboard open to notice.
class RunsMonitor extends ChangeNotifier {
  RunsMonitor({
    required RunAlerts alerts,
    WebSocketConnector? connector,
    ApiClient Function(String baseUrl)? clientFor,
    PanelHostsStore? store,
    this.onOpenRun,
    this.readTimeout = const Duration(seconds: 8),
    this.silenceTimeout = const Duration(seconds: 75),
  })  : _alerts = alerts,
        _connector = connector ?? WebSocketChannel.connect,
        _clientFor = clientFor ?? ((url) => ApiClient(baseUrl: url)),
        _store = store;

  final RunAlerts _alerts;
  final WebSocketConnector _connector;
  final ApiClient Function(String baseUrl) _clientFor;
  final PanelHostsStore? _store;

  /// How long a machine has to answer before saying it could not be read.
  final Duration readTimeout;

  /// The server speaks at least every ~25 s. A longer silence means the
  /// machine went off without closing the connection.
  final Duration silenceTimeout;

  /// Called when the user clicks a system notification.
  void Function(RunCard run)? onOpenRun;

  final Map<String, _HostLink> _links = <String, _HostLink>{};
  final Map<String, String> _aliases = <String, String>{};
  List<PanelHost> _hosts = const <PanelHost>[];
  String? _connectedKey;
  bool _standalone = false;
  bool _fleetUnknown = false;
  bool _paused = false;
  bool _disposed = false;

  RunsOverview _overview = RunsOverview.empty;
  String? _errorText;
  final Set<String> _answering = <String>{};

  /// Runs of every machine that could be read.
  RunsOverview get overview => _overview;
  bool get loaded => _visible.any((link) => link.loaded);
  bool get connected => _visible.any((link) => link.connected);
  String? get errorText => _errorText;
  RunAlerts get alerts => _alerts;

  /// Machines on the dashboard, in fleet order.
  List<String> get hostLabels =>
      [for (final link in _visible) if (link.label.isNotEmpty) link.label];

  /// The same machines, with the way to reach each one.
  List<MachineHost> get machines => [
        for (final link in _visible)
          MachineHost(
              key: link.key,
              label: link.label.isEmpty ? 'Este equipo' : link.label,
              client: link.client),
      ];

  /// Machines that do not answer: what they run is unknown, not «nothing».
  List<String> get unreadableHosts => [
        for (final link in _visible)
          if (link.unreadable) link.label.isEmpty ? 'el servidor' : link.label,
      ];

  /// Machines still being read for the first time.
  List<String> get readingHosts => [
        for (final link in _visible)
          if (!link.loaded && !link.unreadable && link.label.isNotEmpty)
            link.label,
      ];

  /// True when the connected Bridge could not say which other machines exist.
  bool get fleetUnknown => _fleetUnknown;

  /// Something is missing from the list, so it cannot be called complete.
  bool get incomplete =>
      unreadableHosts.isNotEmpty || readingHosts.isNotEmpty || _fleetUnknown;

  /// Runs of the server the app is connected to (the open chat lives there).
  List<RunCard> get connectedRuns =>
      _links[_connectedKey]?.overview.runs ?? const <RunCard>[];

  bool isConnectedHost(RunCard run) => run.hostKey == _connectedKey;

  /// Client of the machine that owns [run]; null if it is no longer listed.
  /// Never falls back to the connected server.
  ApiClient? clientOf(RunCard run) => _links[run.hostKey]?.client;

  bool isAnswering(RunCard run, String requestId) =>
      _answering.contains('${run.hostKey}|$requestId');

  _HostLink? get _connected => _links[_connectedKey];

  static bool _provisional(String key) => key.startsWith('url:');

  /// The machines whose runs may be on screen. While the connected server has
  /// not said which machine it is, it could be one of the others under another
  /// address: showing both would list everything twice.
  List<_HostLink> get _visible {
    final current = _connected;
    if (current != null && _provisional(current.key) && !current.unreadable) {
      return [current];
    }
    return [
      if (current != null && _provisional(current.key)) current,
      for (final host in _hosts)
        if (_links[host.key] != null) _links[host.key]!,
    ];
  }

  /// Reads the machines remembered from last time.
  Future<void> restore() async {
    final saved = await _store?.load();
    if (saved == null || _disposed || _hosts.isNotEmpty || _standalone) return;
    _hosts = saved.hosts;
    _aliases.addAll(saved.aliases);
    final current = _connected;
    if (current?.client != null && _provisional(current!.key)) {
      final key = _keyOf(current.client!.baseUrl);
      if (key != null) _identify(current, key);
    }
    _linkHosts();
    _changed();
  }

  String? _keyOf(String baseUrl) {
    final url = _cleanUrl(baseUrl);
    final alias = _aliases[url];
    if (alias != null && _hosts.any((host) => host.key == alias)) return alias;
    for (final host in _hosts) {
      if (host.url != null && _cleanUrl(host.url!) == url) return host.key;
    }
    return null;
  }

  /// The app connected to [client]'s server. The other machines stay as they
  /// were: changing server does not change what the dashboard shows.
  void attach(ApiClient client) {
    final key = _keyOf(client.baseUrl) ?? 'url:${_cleanUrl(client.baseUrl)}';
    final previous = _connectedKey;
    if (previous != null && previous != key && _provisional(previous)) {
      _links.remove(previous)?.close();
    }
    if (previous != key) {
      _standalone = false;
      _fleetUnknown = false;
    }
    _connectedKey = key;
    final link = _links.putIfAbsent(
        key, () => _HostLink(this, key, _labelOf(key)));
    link.use(client);
    _changed();
  }

  String _labelOf(String key) =>
      _hosts.where((host) => host.key == key).firstOrNull?.label ?? '';

  /// What the connected server said about the fleet. Null: it works alone.
  void setFleet(FleetOverview? fleet, {required String from}) {
    final current = _connected;
    if (_disposed ||
        current?.client == null ||
        _cleanUrl(current!.client!.baseUrl) != _cleanUrl(from)) {
      return; // Answer of a server the app already left.
    }
    _fleetUnknown = false;
    if (fleet == null || !fleet.hosts.any((host) => host.name == fleet.self)) {
      _standalone = true;
      for (final key in _links.keys.toList()) {
        if (key != _connectedKey) _links.remove(key)!.close();
      }
      if (!_provisional(current.key)) {
        _hosts = [for (final h in _hosts) if (h.key == current.key) h];
      } else {
        _hosts = const <PanelHost>[];
      }
      _changed();
      return;
    }
    _standalone = false;
    _hosts = [
      for (final host in fleet.hosts)
        PanelHost(key: host.name, label: host.label, url: host.appUrl),
    ];
    if (current.key != fleet.self) _identify(current, fleet.self!);
    _aliases
      ..removeWhere((_, key) => !_hosts.any((host) => host.key == key))
      ..[_cleanUrl(from)] = fleet.self!;
    _linkHosts();
    unawaited(_store?.save(
        PanelHosts(hosts: _hosts, aliases: Map<String, String>.of(_aliases))));
    _changed();
  }

  /// The connected server did not say which machines exist.
  void fleetFailed({required String from}) {
    final current = _connected;
    if (current?.client == null ||
        _cleanUrl(current!.client!.baseUrl) != _cleanUrl(from) ||
        !_provisional(current.key) ||
        _standalone) {
      return;
    }
    _fleetUnknown = true;
    _changed();
  }

  /// The connected link turned out to be the machine [key].
  void _identify(_HostLink link, String key) {
    _links.remove(link.key);
    final double = _links.remove(key);
    double?.close();
    link.rename(key, _labelOf(key));
    if (double != null) link.inherit(double);
    _links[key] = link;
    _connectedKey = key;
  }

  void _linkHosts() {
    for (final key in _links.keys.toList()) {
      if (key != _connectedKey && !_hosts.any((host) => host.key == key)) {
        _links.remove(key)!.close();
      }
    }
    for (final host in _hosts) {
      final link = _links.putIfAbsent(
          host.key, () => _HostLink(this, host.key, host.label));
      link.rename(host.key, host.label);
      final url = host.url;
      if (url == null || url.isEmpty) {
        if (link.client == null) link.unreadable = true;
        continue;
      }
      // An address that works is kept; a new one is tried when it does not.
      final client = link.client;
      if (client == null ||
          (link.unreadable &&
              host.key != _connectedKey &&
              _cleanUrl(client.baseUrl) != _cleanUrl(url))) {
        link.use(_clientFor(_cleanUrl(url)));
      }
    }
  }

  /// Stops reading while nobody can see the dashboard (app in background).
  void pause() {
    if (_paused) return;
    _paused = true;
    for (final link in _links.values) {
      link.stop();
    }
  }

  void resume() {
    if (!_paused) return;
    _paused = false;
    for (final link in _links.values) {
      link.open();
    }
  }

  @visibleForTesting
  void debugApply(RunsOverview overview, {String key = 'url:', String label = ''}) {
    if (_provisional(key)) {
      _connectedKey ??= key;
    } else {
      _connectedKey ??= key;
      if (!_hosts.any((host) => host.key == key)) {
        _hosts = [..._hosts, PanelHost(key: key, label: label)];
      }
    }
    _links.putIfAbsent(key, () => _HostLink(this, key, label)).apply(overview);
  }

  /// Fetches every machine now (pull to refresh).
  Future<void> refresh() =>
      Future.wait([for (final link in _links.values.toList()) link.read()]);

  void _changed() {
    if (_disposed) return;
    final links = _visible;
    // What a machine that stopped answering was doing is not known any more.
    // With nobody answering (phone offline) the last picture is kept.
    final someoneAnswers = links.any((link) => link.loaded && !link.unreadable);
    _overview = RunsOverview(runs: [
      for (final link in links)
        if (link.loaded && (!link.unreadable || !someoneAnswers))
          ...link.overview.runs,
    ]);
    _alerts.setAttentionCount(_overview.count(RunState.needsYou));
    notifyListeners();
  }

  void _alert(RunCard run,
      {required String title, required String body, required String tag}) {
    if (!_alerts.userAway) return;
    _alerts.notify(
      title: title,
      body: run.hostLabel.isEmpty ? body : '${run.hostLabel} · $body',
      tag: '$tag-${run.hostKey}',
      onClick: () => onOpenRun?.call(run),
    );
  }

  /// Sends the user's decision to the machine that asked; removes the request
  /// from view right away.
  Future<bool> respond(
    RunCard run,
    PendingInteraction pending,
    InteractionDecision decision,
  ) async {
    final link = _links[run.hostKey];
    final client = link?.client;
    final key = '${run.hostKey}|${pending.requestId}';
    if (client == null || _answering.contains(key)) return false;
    _answering.add(key);
    notifyListeners();
    try {
      final answered = await client.respondInteraction(
          run.jobId, pending.requestId, decision);
      link!.resolved(run.jobId, pending.requestId);
      if (!answered) {
        _errorText = 'Ese pedido ya no estaba esperando respuesta.';
      }
      return answered;
    } catch (error) {
      _errorText = 'No pude enviar tu respuesta'
          '${run.hostLabel.isEmpty ? '' : ' a ${run.hostLabel}'}: $error';
      return false;
    } finally {
      _answering.remove(key);
      _changed();
    }
  }

  /// Stops [run] on the machine that owns it. [connected] is used when that is
  /// the server the app is on, so the open chat follows the change too.
  Future<bool> stop(
    RunCard run, {
    required Future<bool> Function(String jobId) connected,
  }) async {
    final link = _links[run.hostKey];
    var stopped = false;
    if (link != null && isConnectedHost(run)) {
      stopped = await connected(run.jobId);
    } else {
      try {
        final client = link?.client;
        if (client != null) {
          await client.cancelJob(run.jobId);
          stopped = true;
        }
      } catch (_) {/* The caller says it could not be stopped. */}
    }
    await link?.read();
    return stopped;
  }

  void clearError() {
    if (_errorText == null) return;
    _errorText = null;
    notifyListeners();
  }

  void _invalid(Object error) {
    // Never leave the dashboard stuck on "loading" silently.
    _errorText = 'El panel recibió datos que no pudo mostrar: $error';
  }

  @override
  void dispose() {
    _disposed = true;
    for (final link in _links.values) {
      link.close();
    }
    _alerts.setAttentionCount(0);
    super.dispose();
  }
}

/// The live connection with one machine.
class _HostLink {
  _HostLink(this._monitor, this.key, this.label);

  final RunsMonitor _monitor;
  String key;
  String label;
  ApiClient? client;

  RunsOverview overview = RunsOverview.empty;
  bool loaded = false;
  bool connected = false;
  bool unreadable = false;

  WebSocketChannel? _channel;
  StreamSubscription<dynamic>? _subscription;
  Timer? _reconnect;
  Timer? _silence;
  int _attempt = 0;
  int _failures = 0;
  // Grows with every overview received: a slow HTTP read never overwrites
  // something newer that came through the socket.
  int _version = 0;
  bool _closed = false;

  // What was already announced, so each alert fires once.
  final Set<String> _announced = <String>{};
  final Map<String, RunState> _lastStates = <String, RunState>{};
  bool _primed = false;

  void rename(String newKey, String newLabel) {
    if (newKey == key && newLabel == label) return;
    key = newKey;
    label = newLabel;
    overview = _tag(overview);
  }

  /// Keeps what the other link of the same machine already announced/read.
  void inherit(_HostLink other) {
    _announced.addAll(other._announced);
    for (final entry in other._lastStates.entries) {
      _lastStates.putIfAbsent(entry.key, () => entry.value);
    }
    _primed = _primed || other._primed;
    if (!loaded && other.loaded) {
      overview = _tag(other.overview);
      loaded = true;
    }
  }

  RunsOverview _tag(RunsOverview value) => RunsOverview(runs: [
        for (final run in value.runs)
          run.copyWith(hostKey: key, hostLabel: label),
      ]);

  void use(ApiClient next) {
    final same = client != null &&
        _cleanUrl(client!.baseUrl) == _cleanUrl(next.baseUrl);
    client = next;
    if (same && (_channel != null || _reconnect != null)) return;
    _attempt = 0;
    _failures = 0;
    unreadable = false;
    open();
  }

  void open() {
    stop();
    final target = client;
    if (target == null || _closed || _monitor._paused) return;
    // The HTTP read tells quickly whether the machine is there, and keeps the
    // dashboard useful if sockets are blocked.
    unawaited(read());
    final WebSocketChannel channel;
    try {
      channel = _monitor._connector(target.runsStreamUri());
    } catch (_) {
      _retry();
      return;
    }
    _channel = channel;
    _listenSilence(_monitor.readTimeout * 2);
    _subscription = channel.stream.listen(
      (dynamic raw) {
        if (!identical(channel, _channel)) return;
        Map<String, dynamic> data;
        try {
          data = jsonDecode(raw as String) as Map<String, dynamic>;
        } catch (_) {
          return;
        }
        final news = !connected || unreadable;
        _attempt = 0;
        _failures = 0;
        connected = true;
        unreadable = false;
        _listenSilence(_monitor.silenceTimeout);
        if (data['type'] == 'runs.overview') {
          try {
            apply(RunsOverview.fromJson(data));
          } catch (error, stack) {
            debugPrint('RunsMonitor: invalid overview: $error\n$stack');
            _monitor._invalid(error);
            _monitor._changed();
          }
        } else if (news) {
          _monitor._changed();
        }
      },
      onError: (Object _) {
        if (identical(channel, _channel)) _retry();
      },
      onDone: () {
        if (identical(channel, _channel)) _retry();
      },
    );
  }

  void _listenSilence(Duration limit) {
    _silence?.cancel();
    _silence = Timer(limit, _retry);
  }

  void _retry() {
    stop();
    if (_closed || _monitor._paused) return;
    final seconds = const [1, 2, 4, 8, 15][_attempt.clamp(0, 4)];
    _attempt += 1;
    _reconnect = Timer(Duration(seconds: seconds), () {
      _reconnect = null;
      open();
    });
    _monitor._changed();
  }

  Future<void> read() async {
    final target = client;
    if (target == null || _closed) return;
    final version = _version;
    try {
      final value = await target.getRunsOverview().timeout(_monitor.readTimeout);
      if (_closed || !identical(target, client)) return;
      _failures = 0;
      unreadable = false;
      if (version == _version) {
        apply(value);
      } else {
        _monitor._changed();
      }
    } catch (_) {
      if (_closed ||
          connected ||
          !identical(target, client) ||
          version != _version) {
        return;
      }
      _failures += 1;
      // One failed read of a machine that was fine can be a short cut.
      if (!loaded || _failures > 1) unreadable = true;
      _monitor._changed();
    }
  }

  void apply(RunsOverview value) {
    _version += 1;
    overview = _tag(value);
    loaded = true;
    _raiseAlerts();
    _monitor._changed();
  }

  /// The request was answered: it stops asking before the server says so.
  void resolved(String jobId, String requestId) {
    overview = RunsOverview(runs: [
      for (final run in overview.runs)
        if (run.jobId != jobId) run else _without(run, requestId),
    ]);
  }

  static RunCard _without(RunCard run, String requestId) {
    final rest = run.pending.where((p) => p.requestId != requestId).toList();
    return run.copyWith(
      pending: rest,
      state: rest.isEmpty && run.state == RunState.needsYou
          ? RunState.working
          : null,
      headline: rest.isEmpty ? 'Siguiendo con lo que le indicaste' : null,
    );
  }

  void _raiseAlerts() {
    final firstLoad = !_primed;
    _primed = true;
    for (final run in overview.runs) {
      final previous = _lastStates[run.jobId];
      _lastStates[run.jobId] = run.state;
      for (final pending in run.pending) {
        if (!_announced.add(pending.requestId) || firstLoad) continue;
        _monitor._alert(
          run,
          title: pending.isQuestion
              ? '${run.engineLabel} te pregunta'
              : pending.isPlan
                  ? '${run.engineLabel} propone un plan'
                  : '${run.engineLabel} necesita permiso',
          body: '${run.sessionTitle}: ${pending.title}',
          tag: 'need-${pending.requestId}',
        );
      }
      final wasActive = previous == RunState.working ||
          previous == RunState.needsYou ||
          previous == RunState.queued;
      if (firstLoad || !wasActive) continue;
      if (run.state == RunState.done) {
        _monitor._alert(run,
            title: 'Terminó: ${run.sessionTitle}',
            body: run.headline,
            tag: 'end-${run.jobId}');
      } else if (run.state == RunState.failed) {
        _monitor._alert(run,
            title: 'Falló: ${run.sessionTitle}',
            body: run.headline,
            tag: 'end-${run.jobId}');
      }
    }
  }

  /// Drops the connection, keeping what was read.
  void stop() {
    _reconnect?.cancel();
    _reconnect = null;
    _silence?.cancel();
    _silence = null;
    connected = false;
    unawaited(_subscription?.cancel());
    _subscription = null;
    final channel = _channel;
    _channel = null;
    if (channel == null) return;
    // A socket that never opened reports its error through `ready`/`close`.
    channel.ready.ignore();
    try {
      channel.sink.close().ignore();
    } catch (_) {}
  }

  void close() {
    _closed = true;
    stop();
  }
}
