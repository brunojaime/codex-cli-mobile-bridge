import 'dart:convert';

import 'package:codex_mobile_frontend/src/models/fleet.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/widgets/fleet_panel.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

Map<String, dynamic> _question({String status = 'question'}) => <String, dynamic>{
      'id': 'ubicacion-1',
      'status': status,
      'decided_on': 'mac',
      'answer_url': 'https://mac.ts.net:8444',
      'request': {'title': 'Arreglo de pagos'},
      'question': {
        'host': 'lenovo',
        'host_label': 'Lenovo',
        'fallback': 'batata',
        'fallback_label': 'Batata',
        'seconds_left': 150,
        'text': 'Mac con poca memoria o cola. ¿Lo corro en la Lenovo?',
      },
      if (status == 'placed')
        'result': {
          'host': 'batata',
          'label': 'Batata',
          'app_url': 'http://batata.ts.net:8000',
          'session_id': 'chat-b',
          'reason': 'Mac cargada; Lenovo rechazada por titular',
        },
    };

FleetOverview _overview() => FleetOverview.fromJson(<String, dynamic>{
      'self': 'mac',
      'self_label': 'Mac',
      'hosts': [
        {'name': 'mac', 'label': 'Mac', 'reachable': true, 'overloaded': true,
         'overloaded_reasons': ['poca memoria sostenida'], 'is_self': true,
         'memory': {'available_pct': 7.5}},
        {'name': 'lenovo', 'label': 'Lenovo', 'reachable': true, 'overloaded': false, 'confirm': true},
        {'name': 'batata', 'label': 'Batata', 'reachable': false, 'overloaded': false},
      ],
      'sessions': [
        {'host': 'mac', 'host_label': 'Mac', 'id': 'aqui', 'title': 'Chat local'},
        {'host': 'lenovo', 'host_label': 'Lenovo', 'app_url': 'https://lenovo.ts.net', 'id': 'remoto',
         'title': 'Chat en Lenovo', 'workspace_name': 'patsa', 'running': true,
         'placement': {'reason': 'Mac cargada; Lenovo confirmada por titular'}},
      ],
      'questions': [_question()],
    });

void main() {
  testWidgets('shows hosts, the question and only the chats of other machines', (tester) async {
    final answers = <String>[];
    final opened = <String>[];
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: ListView(children: <Widget>[
          FleetPanel(
            overview: _overview(),
            onOpenSession: (s) => opened.add('${s.host}/${s.id}'),
            onAnswer: (q, choice) => answers.add('${q.id}:$choice'),
          ),
        ]),
      ),
    ));
    expect(find.text('Mac (acá) · cargada'), findsOneWidget);
    expect(find.text('Lenovo'), findsWidgets);
    expect(find.text('Batata · sin conexión'), findsOneWidget);
    expect(find.text('Mac con poca memoria o cola. ¿Lo corro en la Lenovo?'), findsOneWidget);
    expect(find.textContaining('Sin respuesta va a Batata en 2:'), findsOneWidget);
    expect(find.text('En otros equipos (1 · 1 trabajando)'), findsOneWidget);
    expect(find.text('Chat local'), findsNothing);
    expect(find.text('patsa · Mac cargada; Lenovo confirmada por titular'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('fleet-answer-no')));
    await tester.tap(find.byKey(const ValueKey('fleet-answer-yes-4h')));
    await tester.tap(find.text('Chat en Lenovo'));
    expect(answers, ['ubicacion-1:no', 'ubicacion-1:yes_4h']);
    expect(opened, ['lenovo/remoto']);
  });

  testWidgets('placement dialog answers and closes with the placed chat', (tester) async {
    final requests = <String>[];
    final client = ApiClient(
      baseUrl: 'https://mac.ts.net:8444',
      client: MockClient((request) async {
        requests.add('${request.method} ${request.url.path} ${request.body}');
        return http.Response(jsonEncode(_question(status: 'placed')), 200,
            headers: {'content-type': 'application/json; charset=utf-8'});
      }),
    );
    FleetPlacement? result;
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async {
            result = await showDialog<FleetPlacement>(
              context: context,
              builder: (_) => FleetPlacementDialog(
                  client: client, initial: FleetPlacement.fromJson(_question())),
            );
          },
          child: const Text('abrir'),
        ),
      ),
    ));
    await tester.tap(find.text('abrir'));
    await tester.pumpAndSettle(const Duration(milliseconds: 200));
    expect(find.text('¿Dónde corre este chat?'), findsOneWidget);
    await tester.tap(find.text('No, a Batata'));
    await tester.pumpAndSettle(const Duration(milliseconds: 200));
    expect(requests.single, contains('POST /fleet/placements/ubicacion-1/answer'));
    expect(requests.single, contains('"choice":"no"'));
    expect(result?.isPlaced, isTrue);
    expect(result?.resultLabel, 'Batata');
    expect(result?.resultSessionId, 'chat-b');
  });

  test('overview parses placements and sessions elsewhere', () {
    final o = _overview();
    expect(o.sessionsElsewhere().map((s) => s.id), ['remoto']);
    expect(o.hosts.first.availablePct, 7.5);
    expect(o.questions.single.answerUrl, 'https://mac.ts.net:8444');
  });

  test('a Bridge without fleet registry answers 404 and the panel stays hidden', () async {
    final client = ApiClient(
      baseUrl: 'https://solo.ts.net',
      client: MockClient((request) async => http.Response('{"detail":"Not Found"}', 404)),
    );
    expect(await client.fleetOverview(), isNull);
  });
}
