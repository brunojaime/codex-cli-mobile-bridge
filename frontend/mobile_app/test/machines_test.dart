import 'dart:async';
import 'dart:convert';

import 'package:codex_mobile_frontend/src/models/machine_state.dart';
import 'package:codex_mobile_frontend/src/screens/machines_screen.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/run_alerts.dart';
import 'package:codex_mobile_frontend/src/state/machines_monitor.dart';
import 'package:codex_mobile_frontend/src/state/runs_monitor.dart';
import 'package:codex_mobile_frontend/src/widgets/runs_dashboard.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

Map<String, dynamic> machine({
  double free = 90,
  List<Map<String, dynamic>> alerts = const [],
  String? pressure,
  int? celsius = 60,
}) =>
    {
      'disk': {'total_gb': 228.2, 'free_gb': free},
      'memory': {'total_gb': 16.0, 'available_gb': 6.2, 'available_pct': 39, 'pressure': pressure},
      'cpu': {'busy_pct': 34},
      'temperature': {'celsius': celsius, 'thermal': null},
      'alerts': alerts,
      'cleaning': false,
    };

const diskAlert = {'kind': 'disk', 'text': 'quedan 14,5 GB libres'};

class World {
  final states = <String, Map<String, dynamic>>{
    'mac': machine(), 'lenovo': machine(), 'batata': machine(),
  };
  final occupants = <String, Object?>{};
  final cleans = <String, Map<String, dynamic>>{};
  final down = <String>{}, hanging = <String>{}, old = <String>{};
  final posts = <http.Request>[];
  bool refuse = false;

  ApiClient client(String host) => ApiClient(
        baseUrl: 'https://$host.test',
        client: MockClient((request) async {
          if (hanging.contains(host)) await Completer<void>().future;
          if (down.contains(host)) throw http.ClientException('refused');
          if (old.contains(host)) return http.Response('{}', 404);
          http.Response ok(Object body, [int status = 200]) =>
              http.Response(jsonEncode(body), status, headers: {
                'content-type': 'application/json; charset=utf-8',
              });
          if (request.method == 'POST') {
            posts.add(request);
            if (refuse) return http.Response('{}', 503);
            cleans[host] = {
              'state': 'running', 'phase': 'Revisando las copias de trabajo',
              'done': 12, 'total': 72, 'free_before_gb': 14.5, 'free_gb': 15.1,
            };
            return ok(cleans[host]!, 202);
          }
          if (request.url.path == '/machine/clean') {
            return ok(cleans[host] ?? {'state': 'none'});
          }
          return ok({
            ...states[host]!,
            if (request.url.path == '/machine/detail') ...{
              'occupants': occupants.containsKey(host) ? occupants[host] : [],
              'clean': cleans[host],
            },
          });
        }),
      );

  late final hosts = [
    for (final (key, label) in [('mac', 'Mac'), ('lenovo', 'Lenovo'), ('batata', 'Batata')])
      MachineHost(key: key, label: label, client: client(key)),
  ];
  late final monitor = MachinesMonitor(hosts: () => hosts);
}

class _Alerts implements RunAlerts {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;
  @override
  bool get supported => false;
  @override
  bool get userAway => false;
}

void main() {
  late World world;
  setUp(() => world = World());

  Future<void> panel(WidgetTester tester, {void Function(String)? onOpen}) async {
    final runs = RunsMonitor(alerts: _Alerts());
    await tester.pumpWidget(MaterialApp(
      theme: ThemeData.dark(),
      home: Scaffold(
        body: RunsDashboard(
          monitor: runs,
          onOpenRun: (_) {},
          onStopRun: (_) async {},
          onNewTask: () {},
          machines: world.monitor,
          onOpenMachine: onOpen,
        ),
      ),
    ));
    world.monitor.start();
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump();
  }

  Future<void> screen(WidgetTester tester, {String? initial, Size size = const Size(400, 1400), double text = 1}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      theme: ThemeData.dark(),
      builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(text)),
          child: child!),
      home: MachinesScreen(monitor: world.monitor, initial: initial),
    ));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump();
  }

  Future<void> end(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    world.monitor.dispose();
    await tester.pump(const Duration(seconds: 10));
  }

  const line = ValueKey('panel-machine-alert');

  testWidgets('nothing on the dashboard while everything is fine', (tester) async {
    await panel(tester);
    expect(world.monitor.views.every((v) => v.reading == MachineReading.ready), isTrue);
    expect(find.byKey(line), findsNothing);
    expect(find.textContaining('GB'), findsNothing);
    await end(tester);
  });

  testWidgets('one thin line for the critical one, and it opens it', (tester) async {
    world.states['lenovo'] = machine(free: 14.5, alerts: [diskAlert]);
    String? opened;
    await panel(tester, onOpen: (key) => opened = key);
    expect(find.text('Lenovo: quedan 14,5 GB libres'), findsOneWidget);
    expect(tester.getSize(find.byKey(line)).height, 44);
    await tester.tap(find.byKey(line));
    expect(opened, 'lenovo');
    await end(tester);
  });

  testWidgets('several alerts still take one line', (tester) async {
    world.states['mac'] = machine(alerts: [diskAlert, {'kind': 'cpu', 'text': 'x'}]);
    world.states['batata'] = machine(alerts: [diskAlert]);
    await panel(tester);
    expect(find.text('Mac: quedan 14,5 GB libres · y 2 más'), findsOneWidget);
    await end(tester);
  });

  testWidgets('one that is off neither delays nor hides the others', (tester) async {
    world.hanging.add('batata');
    world.states['mac'] = machine(alerts: [diskAlert]);
    await panel(tester);
    expect(find.byKey(line), findsOneWidget);
    expect(world.monitor.view('batata')!.reading, MachineReading.loading);
    await tester.pump(const Duration(seconds: 9));
    expect(world.monitor.view('batata')!.reading, MachineReading.unreachable);
    await end(tester);
  });

  testWidgets('a missed answer does not make the line blink; a real cut removes it', (tester) async {
    world.states['mac'] = machine(alerts: [diskAlert]);
    await panel(tester);
    world.down.add('mac');
    await tester.pump(const Duration(seconds: 60));
    await tester.pump();
    expect(find.byKey(line), findsOneWidget);
    await tester.pump(const Duration(seconds: 60));
    await tester.pump();
    expect(find.byKey(line), findsNothing);
    await end(tester);
  });

  testWidgets('the detail says the four figures and what is taking it up', (tester) async {
    world.states['mac'] = machine(free: 14.5, alerts: [diskAlert], pressure: 'warning', celsius: null);
    world.occupants['mac'] = [
      {'name': 'Emulador Android', 'detail': 'probando Polo Barber', 'kind': 'device', 'ram_gb': 3.4, 'cpu_pct': 22},
    ];
    await panel(tester);
    await screen(tester); // Opens on the critical one.
    expect(find.text('14,5 GB libres de 228', findRichText: true), findsOneWidget);
    expect(find.text('6,2 GB libres de 16 · justa', findRichText: true), findsOneWidget);
    expect(find.text('34 % en uso', findRichText: true), findsOneWidget);
    expect(find.text('no disponible', findRichText: true), findsOneWidget);
    expect(find.text('Emulador Android'), findsOneWidget);
    expect(find.text('probando Polo Barber'), findsOneWidget);
    expect(find.text('3,4 GB'), findsOneWidget);
    expect(find.textContaining('Cerrar'), findsNothing);
    await end(tester);
  });

  testWidgets('an older Bridge or one that is off says so', (tester) async {
    world.old.add('lenovo');
    world.down.add('batata');
    await screen(tester, initial: 'lenovo');
    expect(find.text('Sin datos de Lenovo'), findsOneWidget);
    expect(find.textContaining('anterior'), findsOneWidget);
    expect(find.text('sin datos'), findsNWidgets(2));
    expect(find.byKey(const ValueKey('machine-clean')), findsNothing);
    await tester.tap(find.byKey(const ValueKey('machine-tab-batata')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Está apagada o no responde.'), findsOneWidget);
    await end(tester);
  });

  testWidgets('clean: asks only that computer, shows progress and then before and after', (tester) async {
    world.states['mac'] = machine(free: 14.5, alerts: [diskAlert]);
    await screen(tester, initial: 'mac');
    await tester.tap(find.byKey(const ValueKey('machine-clean')));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump();
    expect(world.posts.single.url.toString(), 'https://mac.test/machine/clean');
    expect(world.posts.single.body, isEmpty);
    expect(find.text('Revisando las copias de trabajo · 12 de 72'), findsOneWidget);
    expect(find.text('Ahora hay 15,1 GB libres'), findsOneWidget);
    expect(find.byKey(const ValueKey('machine-clean')), findsNothing);

    world.states['mac'] = machine(free: 24.2);
    world.cleans['mac'] = {
      'state': 'done', 'free_before_gb': 14.5, 'free_gb': 24.2, 'message': '',
      'finished_at': DateTime.now().millisecondsSinceEpoch / 1000,
      'removed': [
        {'kind': 'copies', 'label': 'Copias de trabajo ya subidas', 'count': 2, 'gb': 8.1, 'names': ['work-a', 'work-b']},
      ],
      'kept': [
        {'reason': 'en uso ahora', 'count': 3, 'names': ['work-c', 'work-d', 'work-e']},
      ],
    };
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump();
    expect(find.text('Había 14,5 GB · quedaron 24,2 GB'), findsOneWidget);
    expect(find.text('Copias de trabajo ya subidas (2)'), findsOneWidget);
    expect(find.text('24,2 GB libres de 228', findRichText: true), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('machine-clean-list')));
    await tester.pumpAndSettle(const Duration(milliseconds: 100), EnginePhase.sendSemanticsUpdate, const Duration(seconds: 3));
    expect(find.text('work-a, work-b'), findsOneWidget);
    expect(find.text('En uso ahora (3)'), findsOneWidget);
    await end(tester);
  });

  testWidgets('nothing safe to delete, a failure and a refusal are said plainly', (tester) async {
    world.cleans['mac'] = {
      'state': 'done', 'free_before_gb': 14.5, 'free_gb': 14.5,
      'message': 'No encontré nada seguro para borrar.',
      'finished_at': DateTime.now().millisecondsSinceEpoch / 1000,
    };
    await screen(tester, initial: 'mac');
    expect(find.text('No encontré nada seguro para borrar.'), findsOneWidget);
    world.refuse = true;
    await tester.tap(find.byKey(const ValueKey('machine-clean')));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump();
    expect(find.text('No pude empezar a limpiar. Probá de nuevo.'), findsOneWidget);
    expect(find.byKey(const ValueKey('machine-clean')), findsOneWidget);
    await end(tester);
  });

  testWidgets('small phone with large letters does not overflow', (tester) async {
    world.states['mac'] = machine(free: 14.5, alerts: [diskAlert], pressure: 'critical');
    world.occupants['mac'] = [
      {'name': 'Un trabajo con un nombre larguísimo que no entra en una línea', 'detail': 'con servidor de prueba y compilación', 'kind': 'job', 'ram_gb': 13.4, 'cpu_pct': 100},
    ];
    world.cleans['mac'] = {
      'state': 'done', 'free_before_gb': 14.5, 'free_gb': 24.2, 'finished_at': 1,
      'removed': [], 'kept': [],
    };
    await screen(tester, initial: 'mac', size: const Size(320, 1600), text: 1.6);
    expect(tester.takeException(), isNull);
    await end(tester);
  });

  test('figures that are missing are not zeros', () {
    final state = MachineState.fromJson({'disk': {}, 'memory': null, 'alerts': 'x'});
    expect(state.diskFreeGb, isNull);
    expect(state.cpuPct, isNull);
    expect(state.alerts, isEmpty);
    expect(MachineClean.fromJson({'state': 'none'}), isNull);
    expect(formatGb(20), '20');
    expect(formatGb(14.46), '14,5');
  });
}
