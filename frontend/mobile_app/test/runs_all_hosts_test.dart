import 'dart:async';
import 'dart:convert';

import 'package:codex_mobile_frontend/src/models/fleet.dart';
import 'package:codex_mobile_frontend/src/models/run_overview.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/panel_hosts_store.dart';
import 'package:codex_mobile_frontend/src/services/run_alerts.dart';
import 'package:codex_mobile_frontend/src/state/runs_monitor.dart';
import 'package:codex_mobile_frontend/src/widgets/runs_dashboard.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
// ignore: depend_on_referenced_packages
import 'package:stream_channel/stream_channel.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

const macUrl = 'https://mac.test:8444';
const lenovoUrl = 'https://lenovo.test';
const batataUrl = 'http://batata.test:8000';
const _names = {macUrl: 'mac', lenovoUrl: 'lenovo', batataUrl: 'batata'};

Map<String, dynamic> run(String id, String state,
        {String? title, String? session, bool asks = false}) =>
    {
      'job_id': id,
      'session_id': session ?? 's-$id',
      'session_title': title ?? 'Chat $id',
      'workspace_name': 'app',
      'engine': 'claude',
      'state': state,
      'request': 'Arreglá el login',
      'headline': 'Paso de $id',
      'pending': [
        if (asks)
          {'request_id': 'r1', 'kind': 'permission', 'title': 'Usar Bash', 'detail': 'ls'},
      ],
      'elapsed_seconds': 5,
      'created_at': '2026-12-23T20:00:00Z',
      'updated_at': '2026-12-23T20:56:00Z',
    };

class _Sink implements WebSocketSink {
  _Sink(this.onClose);
  final void Function() onClose;
  @override
  Future<void> close([int? closeCode, String? closeReason]) async => onClose();
  @override
  void add(dynamic data) {}
  @override
  void addError(Object error, [StackTrace? stackTrace]) {}
  @override
  Future<void> addStream(Stream<dynamic> stream) async {}
  @override
  Future<void> get done async {}
}

class _Socket extends StreamChannelMixin<dynamic> implements WebSocketChannel {
  final incoming = StreamController<dynamic>();
  bool closed = false;
  @override
  Stream<dynamic> get stream => incoming.stream;
  @override
  late final WebSocketSink sink = _Sink(() => closed = true);
  @override
  Future<void> get ready async {}
  @override
  int? get closeCode => null;
  @override
  String? get closeReason => null;
  @override
  String? get protocol => null;

  void send(List<Map<String, dynamic>> runs) =>
      incoming.add(jsonEncode({'type': 'runs.overview', 'runs': runs}));
}

/// Three Bridges: what each one runs, whether it answers and what it was told.
class _World {
  final runs = <String, List<Map<String, dynamic>>>{
    'mac': [], 'lenovo': [], 'batata': [],
  };
  final down = <String>{};

  /// Off without closing anything: requests never come back.
  final hanging = <String>{};
  final posts = <String>[];
  final sockets = <String, List<_Socket>>{};

  static String nameOf(Uri uri) => uri.host.split('.').first;

  ApiClient client(String url) => ApiClient(
        baseUrl: url,
        client: MockClient((request) async {
          final host = nameOf(request.url);
          if (hanging.contains(host)) await Completer<void>().future;
          if (down.contains(host)) throw http.ClientException('refused');
          if (request.method == 'POST') {
            posts.add('$host ${request.url.path}');
            if (request.url.path.endsWith('/cancel')) {
              return http.Response(
                  jsonEncode({'job_id': 'x', 'session_id': 's', 'status': 'cancelled'}), 200);
            }
            return http.Response('{}', 200);
          }
          return http.Response(jsonEncode({'runs': runs[host]}), 200,
              headers: {'content-type': 'application/json; charset=utf-8'});
        }),
      );

  WebSocketChannel connect(Uri uri) {
    final host = nameOf(uri);
    if (down.contains(host)) throw StateError('refused');
    final socket = _Socket();
    sockets.putIfAbsent(host, () => []).add(socket);
    if (!hanging.contains(host)) socket.send(runs[host]!);
    return socket;
  }

  RunsMonitor monitor({RunAlerts? alerts, PanelHostsStore? store}) => RunsMonitor(
        alerts: alerts ?? createRunAlerts(),
        connector: connect,
        clientFor: client,
        store: store,
      );
}

FleetOverview fleet(String self) => FleetOverview.fromJson({
      'self': self,
      'self_label': self,
      'hosts': [
        for (final (name, label, url) in [
          ('mac', 'Mac', macUrl), ('lenovo', 'Lenovo', lenovoUrl), ('batata', 'Batata', batataUrl),
        ])
          {'name': name, 'label': label, 'app_url': url, 'reachable': true, 'is_self': name == self},
      ],
    });

Set<String> ids(RunsMonitor monitor) =>
    {for (final r in monitor.overview.runs) '${r.hostLabel}/${r.jobId}'};

Widget app(RunsMonitor monitor) => MaterialApp(
      home: Scaffold(
        body: RunsDashboard(
          monitor: monitor,
          onOpenRun: (_) {},
          onStopRun: (r) => monitor.stop(r, connected: (_) async => true),
          onNewTask: () {},
        ),
      ),
    );

Future<void> show(WidgetTester tester, RunsMonitor monitor) async {
  tester.view.physicalSize = const Size(420, 3200);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(app(monitor));
  await tester.pump(const Duration(milliseconds: 50));
}

Future<void> end(WidgetTester tester, RunsMonitor monitor) async {
  await tester.pumpWidget(const SizedBox());
  monitor.dispose();
  // Reads that will never come back run out on their own.
  await tester.pump(const Duration(seconds: 10));
}

void main() {
  for (final url in [macUrl, lenovoUrl]) {
    testWidgets('joins the three machines when connected to ${_names[url]}', (tester) async {
      final world = _World();
      world.runs['mac'] = [run('m1', 'working'), run('m2', 'working'), run('m3', 'done')];
      world.runs['lenovo'] = [run('l1', 'working')];
      world.runs['batata'] = [run('b1', 'queued'), run('b2', 'needs_you', asks: true)];
      final monitor = world.monitor()..attach(world.client(url));
      monitor.setFleet(fleet(_names[url]!), from: url);
      await show(tester, monitor);

      expect(ids(monitor), {
        'Mac/m1', 'Mac/m2', 'Mac/m3', 'Lenovo/l1', 'Batata/b1', 'Batata/b2',
      });
      expect(find.text('Un agente espera tu respuesta'), findsOneWidget);
      expect(find.text('y 4 siguen trabajando'), findsOneWidget);
      expect(find.text('Mac 2 · Lenovo 1 · Batata 1'), findsOneWidget);
      expect(find.text('Mac'), findsNWidgets(2));
      expect(find.text('Lenovo'), findsOneWidget);
      expect(find.text('Batata'), findsNWidgets(2));
      expect(find.text('Mac · Paso de m3', findRichText: true), findsOneWidget);
      expect(find.byKey(const ValueKey('panel-unreadable-hosts')), findsNothing);
      await end(tester, monitor);
    });
  }

  testWidgets('a machine that never answers does not delay the others and is named', (tester) async {
    final world = _World()..hanging.add('batata');
    world.runs['mac'] = [run('m1', 'working')];
    final monitor = world.monitor()..attach(world.client(macUrl));
    monitor.setFleet(fleet('mac'), from: macUrl);
    await show(tester, monitor);
    expect(find.text('Un agente trabajando'), findsOneWidget);
    expect(find.text('Leyendo Batata…'), findsOneWidget);

    await tester.pump(const Duration(seconds: 9));
    expect(monitor.unreadableHosts, ['Batata']);
    expect(find.textContaining('No pude leer Batata.'), findsOneWidget);
    expect(find.text('Un agente trabajando'), findsOneWidget);

    // It comes back on its own.
    world.hanging.clear();
    world.runs['batata'] = [run('b1', 'working')];
    await tester.pump(const Duration(seconds: 20));
    await tester.pump(const Duration(milliseconds: 50));
    expect(monitor.unreadableHosts, isEmpty);
    expect(find.text('2 agentes trabajando'), findsOneWidget);
    await end(tester, monitor);
  });

  testWidgets('with a machine missing, an idle rest is not «nothing running»', (tester) async {
    final world = _World()..down.add('lenovo');
    final monitor = world.monitor()..attach(world.client(macUrl));
    monitor.setFleet(fleet('mac'), from: macUrl);
    await show(tester, monitor);
    expect(find.text('Todo tranquilo'), findsNothing);
    expect(find.text('No hay nada corriendo ahora.'), findsNothing);
    expect(find.text('Nada corriendo en lo que pude leer'), findsOneWidget);
    expect(find.textContaining('No pude leer Lenovo.'), findsOneWidget);
    await end(tester, monitor);
  });

  testWidgets('a machine that goes off in silence stops being shown as working', (tester) async {
    final world = _World();
    world.runs['mac'] = [run('m1', 'working')];
    world.runs['lenovo'] = [run('l1', 'working')];
    final monitor = world.monitor()..attach(world.client(macUrl));
    monitor.setFleet(fleet('mac'), from: macUrl);
    await show(tester, monitor);
    expect(find.text('2 agentes trabajando'), findsOneWidget);
    world.hanging.add('lenovo');
    for (var i = 0; i < 24; i++) {
      await tester.pump(const Duration(seconds: 5));
      for (final host in ['mac', 'batata']) {
        world.sockets[host]!.last.incoming.add('{"type":"ping"}');
      }
    }
    await tester.pump();
    expect(ids(monitor), {'Mac/m1'});
    expect(monitor.unreadableHosts, ['Lenovo']);
    await end(tester, monitor);
  });

  testWidgets('the connected server off: the remembered others are still shown', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final world = _World();
    world.runs['mac'] = [run('m1', 'working')];
    final store = PanelHostsStore();
    final first = world.monitor(store: store)..attach(world.client(lenovoUrl));
    first.setFleet(fleet('lenovo'), from: lenovoUrl);
    await tester.pump();
    first.dispose();

    world.down.add('lenovo');
    final monitor = world.monitor(store: store)..attach(world.client(lenovoUrl));
    await monitor.restore();
    monitor.fleetFailed(from: lenovoUrl);
    await show(tester, monitor);
    expect(ids(monitor), {'Mac/m1'});
    expect(monitor.unreadableHosts, ['Lenovo']);
    await end(tester, monitor);
  });

  testWidgets('repeated ids: two machines, two runs, each action to its owner', (tester) async {
    final world = _World();
    for (final host in ['mac', 'lenovo']) {
      world.runs[host] = [run('same', 'needs_you', session: 's', asks: true)];
    }
    world.runs['batata'] = [run('same', 'working', session: 's')];
    final monitor = world.monitor()..attach(world.client(lenovoUrl));
    monitor.setFleet(fleet('lenovo'), from: lenovoUrl);
    await show(tester, monitor);
    expect(ids(monitor), {'Mac/same', 'Lenovo/same', 'Batata/same'});
    RunCard of(String host) => monitor.overview.runs.firstWhere((r) => r.hostKey == host);

    final mac = of('mac');
    expect(await monitor.respond(mac, mac.pending.single, const InteractionDecision.allow()), isTrue);
    expect(world.posts, ['mac /jobs/same/interactions/r1']);
    expect(of('mac').pending, isEmpty);
    expect(of('lenovo').pending, hasLength(1));

    final local = <String>[];
    Future<bool> cancelHere(String id) async {
      local.add(id);
      return true;
    }

    expect(await monitor.stop(of('batata'), connected: cancelHere), isTrue);
    expect(world.posts.last, 'batata /jobs/same/cancel');
    expect(local, isEmpty);
    expect(await monitor.stop(of('lenovo'), connected: cancelHere), isTrue);
    expect(local, ['same']);
    expect(world.posts, hasLength(2));

    expect(monitor.isConnectedHost(of('lenovo')), isTrue);
    expect(monitor.isConnectedHost(of('mac')), isFalse);
    expect(monitor.clientOf(of('mac'))!.baseUrl, macUrl);
    expect(monitor.connectedRuns.map((r) => r.hostKey), ['lenovo']);
    await end(tester, monitor);
  });

  testWidgets('a machine that left the list never falls back to the connected one', (tester) async {
    final world = _World();
    world.runs['batata'] = [run('b1', 'needs_you', asks: true)];
    final monitor = world.monitor()..attach(world.client(macUrl));
    monitor.setFleet(fleet('mac'), from: macUrl);
    await tester.pump();
    final gone = monitor.overview.runs.single;
    monitor.setFleet(null, from: macUrl);
    expect(monitor.clientOf(gone), isNull);
    expect(await monitor.stop(gone, connected: (_) async => true), isFalse);
    expect(await monitor.respond(gone, gone.pending.single, const InteractionDecision.allow()), isFalse);
    expect(world.posts, isEmpty);
    monitor.dispose();
  });

  testWidgets('stop button on a card of another machine goes to that machine', (tester) async {
    final world = _World();
    world.runs['batata'] = [run('b1', 'working')];
    final monitor = world.monitor()..attach(world.client(macUrl));
    monitor.setFleet(fleet('mac'), from: macUrl);
    await show(tester, monitor);
    await tester.tap(find.byTooltip('Detener'));
    await tester.pump(const Duration(milliseconds: 50));
    expect(world.posts, ['batata /jobs/b1/cancel']);
    await end(tester, monitor);
  });

  testWidgets('changing server or address neither duplicates nor reloads', (tester) async {
    final world = _World();
    world.runs['mac'] = [run('m1', 'working')];
    world.runs['lenovo'] = [run('l1', 'working')];
    final monitor = world.monitor()..attach(world.client(lenovoUrl));
    monitor.setFleet(fleet('lenovo'), from: lenovoUrl);
    await tester.pump();
    monitor.attach(world.client(macUrl));
    expect(ids(monitor), {'Mac/m1', 'Lenovo/l1'});
    // Same machine through an address nobody knew.
    monitor.attach(world.client('http://mac.lan:8000'));
    await tester.pump();
    expect(monitor.overview.runs.map((r) => r.jobId), ['m1']);
    monitor.setFleet(fleet('mac'), from: 'http://mac.lan:8000');
    await tester.pump();
    expect(ids(monitor), {'Mac/m1', 'Lenovo/l1'});
    expect(monitor.overview.runs, hasLength(2));
    // A late answer of the previous server is ignored.
    monitor.setFleet(fleet('lenovo'), from: lenovoUrl);
    expect(monitor.connectedRuns.single.jobId, 'm1');
    monitor.dispose();
  });

  testWidgets('a Bridge without fleet works alone, as before', (tester) async {
    final world = _World();
    world.runs['mac'] = [run('m1', 'working')];
    final monitor = world.monitor()..attach(world.client(macUrl));
    monitor.setFleet(null, from: macUrl);
    await show(tester, monitor);
    expect(find.text('Un agente trabajando'), findsOneWidget);
    expect(monitor.incomplete, isFalse);
    expect(monitor.overview.runs.single.hostLabel, '');
    await end(tester, monitor);
  });

  testWidgets('live updates of any machine arrive; paused in background', (tester) async {
    final world = _World();
    final monitor = world.monitor()..attach(world.client(macUrl));
    monitor.setFleet(fleet('mac'), from: macUrl);
    await tester.pump();
    world.sockets['batata']!.last.send([run('b1', 'working')]);
    await tester.pump();
    expect(ids(monitor), {'Batata/b1'});
    monitor.pause();
    expect(world.sockets.values.expand((s) => s).every((s) => s.closed), isTrue);
    final before = world.sockets['batata']!.length;
    await tester.pump(const Duration(minutes: 5));
    expect(world.sockets['batata'], hasLength(before));
    world.runs['batata'] = [run('b2', 'working')];
    monitor.resume();
    await tester.pump();
    expect(ids(monitor), {'Batata/b2'});
    monitor.dispose();
  });

  testWidgets('the chat with Equipo is shown apart and never counted', (tester) async {
    final world = _World();
    world.runs['mac'] = [
      run('v1', 'working', title: 'Voz · Ingeniera'),
      run('v2', 'done', title: 'Voz · Tesorero'),
      run('m1', 'working'),
    ];
    final monitor = world.monitor()..attach(world.client(macUrl));
    monitor.setFleet(fleet('mac'), from: macUrl);
    await show(tester, monitor);
    expect(find.text('Un agente trabajando'), findsOneWidget);
    expect(find.text('En charla con vos: Ingeniera · Mac'), findsOneWidget);
    expect(find.text('Terminado'), findsNothing);
    // Waiting for Bruno it does count.
    world.sockets['mac']!.last.send([
      run('v1', 'needs_you', title: 'Voz · Ingeniera', asks: true),
    ]);
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Un agente espera tu respuesta'), findsOneWidget);
    await end(tester, monitor);
  });
}
