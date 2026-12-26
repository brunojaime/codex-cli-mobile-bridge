import 'dart:convert';

import 'package:codex_mobile_frontend/src/screens/testers_screen.dart';
import 'package:codex_mobile_frontend/src/services/testers_client.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

Map<String, dynamic> person(String id, String name,
        {String? phone, bool? google = true, bool paused = false}) =>
    {
      'id': id,
      'name': name,
      'email': '$id@test.com',
      'phone': phone,
      'paused': paused,
      'owner': id == 'bruno',
      'in_google': google
    };

void main() {
  late Map<String, dynamic> state;
  late List<(String, String, Object?)> calls;
  (int, Object)? answer;

  setUp(() {
    answer = null;
    calls = [];
    state = {
      'mode': 'bruno',
      'service_at': DateTime.now().toUtc().toIso8601String(),
      'whatsapp': 'conectado',
      'problem': null,
      'testers': [
        person('bruno', 'Bruno Jaime', phone: '11 0000-0001'),
        person('ana', '', google: true),
        person('caro', 'Caro', phone: '11 0000-0004', google: false),
      ],
      'apps': [
        {
          'package': 'com.nienfos.peloteo',
          'name': 'Peloteo',
          'state': 'espera',
          'play': null,
          'deliveries': [],
          'missing': []
        },
        {
          'package': 'com.nienfos.sea',
          'name': 'SEA',
          'state': 'anterior',
          'deliveries': [],
          'missing': []
        },
      ],
    };
  });

  Future<void> open(WidgetTester tester,
      {Size size = const Size(390, 844), double text = 1}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final client = MockClient((request) async {
      final body = request.body.isEmpty ? null : jsonDecode(request.body);
      if (request.method != 'GET') {
        calls.add((request.method, request.url.path, body));
      }
      final (code, out) =
          request.method == 'GET' ? (200, state) : answer ?? (200, state);
      return http.Response(jsonEncode(out), code,
          headers: {'content-type': 'application/json; charset=utf-8'});
    });
    await tester.pumpWidget(MaterialApp(
      theme: ThemeData.dark(),
      builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: TextScaler.linear(text)),
          child: child!),
      home: TestersScreen(
          connect: () async =>
              TestersClient(baseUrl: 'http://mac', client: client)),
    ));
    await tester.pumpAndSettle();
  }

  testWidgets('muestra quién falta y no repite lo que ya estaba',
      (tester) async {
    await open(tester);
    expect(find.text('Esperando que salga en Google Play.'), findsOneWidget);
    expect(find.text('Sin aviso, porque ya estaban: SEA.'), findsOneWidget);
    expect(find.text('2 de 3 con celular'), findsOneWidget);
    expect(find.text('Falta el celular'), findsOneWidget);
    expect(find.text('Falta sumarlo en Google Play'), findsOneWidget);
    expect(find.textContaining('detenido'), findsNothing);
  });

  testWidgets('agrega, y un rechazo deja lo escrito con el motivo',
      (tester) async {
    await open(tester);
    await tester.tap(find.byKey(const Key('testers-add')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('tester-name')), 'Dani');
    await tester.enterText(find.byKey(const Key('tester-phone')), '1100000004');
    await tester.enterText(
        find.byKey(const Key('tester-email')), 'dani@test.com');
    answer = (422, {'detail': 'Ese celular ya es de Caro.'});
    await tester.tap(find.byKey(const Key('tester-save')));
    await tester.pumpAndSettle();
    expect(find.text('Ese celular ya es de Caro.'), findsOneWidget);
    expect(find.text('Dani'), findsOneWidget);
    answer = null;
    await tester.tap(find.byKey(const Key('tester-save')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('tester-save')), findsNothing);
    expect(calls.last.$3,
        {'name': 'Dani', 'email': 'dani@test.com', 'phone': '1100000004'});
  });

  testWidgets('completar el celular manda sólo lo que cambió', (tester) async {
    await open(tester);
    await tester.tap(find.byKey(const ValueKey('tester-ana')));
    await tester.pumpAndSettle();
    await tester.enterText(
        find.byKey(const Key('tester-phone')), '11 0000 0002');
    await tester.tap(find.byKey(const Key('tester-save')));
    await tester.pumpAndSettle();
    expect(calls.single.$1, 'PATCH');
    expect(calls.single.$3, {'phone': '11 0000 0002'});
  });

  testWidgets('quitar pide confirmación; a Bruno no se lo puede quitar',
      (tester) async {
    await open(tester);
    await tester.tap(find.byKey(const ValueKey('tester-caro')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('tester-remove')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancelar'));
    await tester.pumpAndSettle();
    expect(calls, isEmpty);
    await tester.tap(find.byKey(const Key('tester-remove')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('testers-confirm')));
    await tester.pumpAndSettle();
    expect(calls.single.$1, 'DELETE');
    await tester.tap(find.byKey(const ValueKey('tester-bruno')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('tester-remove')), findsNothing);
    expect(find.byKey(const Key('tester-paused')), findsNothing);
  });

  testWidgets('pasar a Todos pide confirmación y cuenta sólo a los listos',
      (tester) async {
    await open(tester);
    await tester.tap(find.text('Todos'));
    await tester.pumpAndSettle();
    expect(find.textContaining('la única persona lista'), findsOneWidget);
    await tester.tap(find.text('Cancelar'));
    await tester.pumpAndSettle();
    expect(calls, isEmpty);
    await tester.tap(find.text('Todos'));
    await tester.pumpAndSettle();
    state['mode'] = 'todos';
    await tester.tap(find.byKey(const Key('testers-confirm')));
    await tester.pumpAndSettle();
    expect(calls.single.$3, {'mode': 'todos'});
  });

  testWidgets(
      'cada app dice a quién le llegó, reintenta y manda a los que faltan',
      (tester) async {
    state['mode'] = 'todos';
    (state['apps'] as List).first
      ..['state'] = 'avisada'
      ..['deliveries'] = [
        {
          'id': 'd1',
          'name': 'Bruno Jaime',
          'status': 'entregado',
          'at': '2026-12-20T15:00:00Z'
        },
        {
          'id': 'd2',
          'name': 'Caro',
          'status': 'fallido',
          'error': 'no_whatsapp'
        },
      ]
      ..['missing'] = [
        {'name': 'Dani', 'why': 'listo'},
        {'name': 'Ana', 'why': 'sin_celular'}
      ];
    await open(tester);
    expect(find.textContaining('Le llegó 20/12'), findsOneWidget);
    expect(find.text('Falló: ese celular no tiene WhatsApp'), findsOneWidget);
    expect(find.text('No les llegó: 1 sin celular.'), findsOneWidget);
    await tester.tap(find.text('Reintentar'));
    await tester.pumpAndSettle();
    expect(calls.single.$2, '/testers/deliveries/d2/retry');
    await tester.tap(find.text('Mandar a Dani'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('testers-confirm')));
    await tester.pumpAndSettle();
    expect(calls.last.$2, '/testers/apps/com.nienfos.peloteo/send');
  });

  testWidgets('avisa si el servicio está detenido', (tester) async {
    state['service_at'] = '2026-01-01T00:00:00Z';
    await open(tester);
    expect(find.text('El aviso automático está detenido.'), findsOneWidget);
  });

  testWidgets('entra en un teléfono chico con letra grande', (tester) async {
    await open(tester, size: const Size(320, 640), text: 1.8);
    expect(tester.takeException(), isNull);
    await tester.tap(find.byKey(const Key('testers-add')));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });
}
