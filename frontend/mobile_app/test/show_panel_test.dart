import 'dart:convert';

import 'package:codex_mobile_frontend/src/services/show_request_client.dart';
import 'package:codex_mobile_frontend/src/widgets/show_panel.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

class _Backend {
  final List<Map<String, dynamic>> created = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> approved = <Map<String, dynamic>>[];
  List<Map<String, dynamic>> items = <Map<String, dynamic>>[];
  bool group = true;

  MockClient get client => MockClient((request) async {
        final path = request.url.path;
        if (path.endsWith('/show-requests/options')) {
          return _json({
            'channels': {
              'client': {
                'email': <String>['c…@example.com'],
                'whatsappGroup': group,
              },
            },
          });
        }
        if (path.endsWith('/show-requests') && request.method == 'GET') {
          return _json({'items': items});
        }
        if (path.endsWith('/show-requests') && request.method == 'POST') {
          final body = jsonDecode(request.body) as Map<String, dynamic>;
          created.add(body);
          return _json(_item('r1', 'working', body['audience'] as String), 201);
        }
        if (path.endsWith('/approve')) {
          approved.add(jsonDecode(request.body) as Map<String, dynamic>);
          return _json(_item('r2', 'sent', 'client'));
        }
        return http.Response('{}', 404);
      });
}

http.Response _json(Object body, [int status = 200]) => http.Response(
    jsonEncode(body), status,
    headers: <String, String>{'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _item(String id, String status, String audience,
        {int version = 1, String summary = 'Lista la guía'}) =>
    <String, dynamic>{
      'id': id,
      'status': status,
      'audience': audience,
      'audienceLabel': audience == 'me' ? 'Mostrame' : 'Mostrale',
      'formLabels': <String>['Guía'],
      'needsApproval': status == 'awaiting_approval',
      'updatedAt': DateTime.now().toUtc().toIso8601String(),
      'latest': status == 'working'
          ? null
          : <String, dynamic>{'version': version, 'summary': summary, 'clientDelivery': <dynamic>[], 'brunoDelivery': <dynamic>[]},
    };

final _panelKey = GlobalKey<ShowPanelState>();

Future<void> _open(WidgetTester tester) async {
  _panelKey.currentState!.openChooser();
  await tester.pumpAndSettle();
}

Widget _harness(_Backend backend, TextEditingController composer) => MaterialApp(
      home: Scaffold(
        body: Align(
          alignment: Alignment.bottomCenter,
          child: ShowPanel(
            key: _panelKey,
            baseUrl: 'http://bridge',
            sessionId: 's1',
            composerController: composer,
            client: ShowRequestClient(baseUrl: 'http://bridge', client: backend.client),
            enablePolling: false,
          ),
        ),
      ),
    );

void main() {
  test('las formas se filtran por audiencia en el front, sin backend', () {
    expect(showFormsFor('me').map((f) => f.id), contains('parte'));
    expect(showFormsFor('client').map((f) => f.id), isNot(contains('parte')));
    expect(showFormsFor('both').length, 9);
  });

  testWidgets('Mostrame: elige la forma al instante y pide con el texto del composer',
      (tester) async {
    final backend = _Backend();
    final composer = TextEditingController(text: 'lo de extras');
    await tester.pumpWidget(_harness(backend, composer));
    await tester.pumpAndSettle();

    // Sin pedidos abiertos el panel no ocupa lugar.
    expect(find.text('Mostrame'), findsNothing);
    await _open(tester);
    expect(find.text('Mostrame'), findsOneWidget);
    expect(find.text('Mostranos'), findsOneWidget);
    expect(find.text('Mostrale'), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('show-form-parte')), findsOneWidget);
    // Para Bruno no se consultan ni muestran canales del cliente.
    expect(find.byKey(const ValueKey<String>('show-channels')), findsNothing);
    final submit = find.byKey(const ValueKey<String>('show-submit'));
    expect(tester.widget<FilledButton>(submit).onPressed, isNull);

    await tester.tap(find.byKey(const ValueKey<String>('show-form-parte')));
    await tester.tap(find.byKey(const ValueKey<String>('show-form-video')));
    await tester.pump();
    await tester.tap(submit);
    await tester.pumpAndSettle();

    expect(backend.created.single, <String, dynamic>{
      'session_id': 's1',
      'audience': 'me',
      'forms': <String>['parte', 'video'],
      'note': 'lo de extras',
    });
    expect(composer.text, isEmpty);
  });

  testWidgets('Mostrale: no ofrece Parte y muestra a dónde se enviará', (tester) async {
    final backend = _Backend();
    await tester.pumpWidget(_harness(backend, TextEditingController()));
    await tester.pumpAndSettle();
    await _open(tester);
    await tester.tap(find.byKey(const ValueKey<String>('show-form-parte')));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey<String>('show-audience-client')));
    await tester.pumpAndSettle();
    // Parte desaparece y se desmarca: sin formas elegidas no se puede pedir.
    expect(find.byKey(const ValueKey<String>('show-form-parte')), findsNothing);
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey<String>('show-submit'))).onPressed, isNull);
    expect(find.textContaining('correo a c…@example.com y grupo de WhatsApp'), findsOneWidget);
  });

  testWidgets('versión lista: Aprobar confirma y envía la última versión', (tester) async {
    final backend = _Backend()
      ..items = <Map<String, dynamic>>[
        _item('r2', 'awaiting_approval', 'client', version: 2, summary: 'Guía v2'),
      ];
    await tester.pumpWidget(_harness(backend, TextEditingController()));
    await tester.pumpAndSettle();
    expect(find.text('Versión 2 lista para aprobar'), findsOneWidget);
    expect(find.text('Guía v2'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey<String>('show-approve-r2')));
    await tester.pumpAndSettle();
    expect(find.text('¿Enviar al cliente?'), findsOneWidget);
    await tester.tap(find.text('Volver'));
    await tester.pumpAndSettle();
    expect(backend.approved, isEmpty);

    await tester.tap(find.byKey(const ValueKey<String>('show-approve-r2')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Aprobar y enviar'));
    await tester.pumpAndSettle();
    expect(backend.approved.single, <String, dynamic>{'version': 2});
  });
}
