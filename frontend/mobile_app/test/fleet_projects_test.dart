import 'package:codex_mobile_frontend/src/models/fleet.dart';
import 'package:codex_mobile_frontend/src/widgets/fleet_panel.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

FleetOverview _overview() => FleetOverview.fromJson(<String, dynamic>{
      'self': 'mac',
      'self_label': 'Mac',
      'hosts': [
        {'name': 'mac', 'label': 'Mac', 'reachable': true, 'is_self': true},
        {'name': 'lenovo', 'label': 'Lenovo', 'reachable': true},
        {'name': 'batata', 'label': 'Batata', 'reachable': true},
      ],
      'sessions': [
        {'host': 'mac', 'host_label': 'Mac', 'id': 'aqui', 'title': 'Chat local',
         'workspace_path': '/Users/b/Projects/patsa', 'workspace_name': 'patsa'},
        {'host': 'batata', 'host_label': 'Batata', 'app_url': 'https://batata.ts.net',
         'id': 'tarano', 'title': 'WhatsApp · cortinastarano · asistente',
         'workspace_path': '/home/batata/Projects/cortinastarano', 'workspace_name': 'cortinastarano',
         'updated_at': '2026-12-04T10:51:00Z', 'last_message_preview': 'Pedido del dólar'},
        {'host': 'lenovo', 'host_label': 'Lenovo', 'app_url': 'https://lenovo.ts.net',
         'id': 'viejo', 'title': 'Precios', 'workspace_path': '/home/b/Documents/Projects/cortinastarano',
         'workspace_name': 'cortinastarano', 'updated_at': '2026-12-01T10:00:00Z'},
        {'host': 'lenovo', 'host_label': 'Lenovo', 'id': 'p2', 'title': 'Pagos',
         'workspace_path': '/home/b/Documents/Projects/patsa', 'workspace_name': 'patsa'},
      ],
      'questions': [],
    });

void main() {
  test('project key is the folder name on every machine', () {
    expect(fleetProjectKey('/home/batata/Projects/cortinastarano'), 'cortinastarano');
    expect(fleetProjectKey('/Users/b/Projects/CortinasTarano/'), 'cortinastarano');
    expect(fleetProjectKey(r'C:\Projects\patsa'), 'patsa');
    expect(fleetProjectKey(''), '');
  });

  test('chats of other machines are grouped by project, newest first', () {
    final grouped = _overview().sessionsElsewhereByProject();
    expect(grouped.keys.toSet(), {'cortinastarano', 'patsa'});
    expect(grouped['cortinastarano']!.map((s) => s.id), ['tarano', 'viejo']);
    expect(grouped['patsa']!.map((s) => s.id), ['p2']);
  });

  test('search filters remote chats by title, preview or project', () {
    final o = _overview();
    expect(o.sessionsElsewhereByProject(query: 'dólar')['cortinastarano']!.single.id, 'tarano');
    expect(o.sessionsElsewhereByProject(query: 'cortinas').keys, ['cortinastarano']);
    expect(o.sessionsElsewhereByProject(query: 'nada-que-ver'), isEmpty);
  });

  test('project host labels follow fleet order and include this machine only with local chats', () {
    final o = _overview();
    expect(o.projectHostLabels('cortinastarano', hasLocalChats: false), ['Lenovo', 'Batata']);
    expect(o.projectHostLabels('patsa', hasLocalChats: true), ['Mac', 'Lenovo']);
    expect(o.projectHostLabels('otro', hasLocalChats: true), ['Mac']);
    expect(o.projectHostLabels('otro', hasLocalChats: false), isEmpty);
  });

  testWidgets('project shows where it runs and remote chats open on their machine', (tester) async {
    final o = _overview();
    final opened = <String>[];
    final remote = o.sessionsElsewhereByProject()['cortinastarano']!;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: ListView(children: <Widget>[
          FleetProjectHosts(
              overview: o, labels: o.projectHostLabels('cortinastarano', hasLocalChats: false)),
          for (final s in remote)
            FleetSessionTile(session: s, onTap: () => opened.add('${s.host}/${s.id}')),
        ]),
      ),
    ));
    expect(find.text('Corre en'), findsOneWidget);
    expect(find.text('Batata'), findsNWidgets(2));
    expect(find.text('Lenovo'), findsNWidgets(2));
    expect(find.text('WhatsApp · cortinastarano · asistente'), findsOneWidget);
    expect(find.text('Pedido del dólar'), findsOneWidget);
    await tester.tap(find.text('WhatsApp · cortinastarano · asistente'));
    expect(opened, ['batata/tarano']);
  });

  testWidgets('fleet panel can hide the separate «En otros equipos» list', (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: ListView(children: <Widget>[
          FleetPanel(
            overview: _overview(),
            showSessionsElsewhere: false,
            onOpenSession: (_) {},
            onAnswer: (_, __) {},
          ),
        ]),
      ),
    ));
    expect(find.textContaining('En otros equipos'), findsNothing);
    expect(find.text('Mac (acá)'), findsOneWidget);
  });
}
