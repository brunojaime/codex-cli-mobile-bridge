import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:codex_mobile_frontend/src/widgets/claude_usage_button.dart';

void main() {
  final now = DateTime(2026, 12, 19, 15, 45);
  final body = {
    'actualizado': '2026-12-19T15:42:18',
    'ultimo_intento': '2026-12-19T15:42:18',
    'error': null,
    'barras': [
      {'clave': 'w', 'nombre': 'Semana, todos los modelos', 'porcentaje': 28, 'reinicia': '2026-12-24T02:00'},
      {'clave': 'f', 'nombre': 'Semana, Fable', 'porcentaje': 6, 'reinicia': '2026-12-24T02:00'},
    ],
    'historia': [
      {'t': '2026-12-19T15:33', 'w': 27, 'f': 6},
      {'t': '2026-12-19T15:42', 'w': 28, 'f': 6},
    ],
  };

  test('formatos de hora', () {
    expect(formatUsageMoment(DateTime(2026, 12, 19, 15, 42), now: now), 'hoy 15:42');
    expect(formatUsageMoment(DateTime(2026, 12, 24, 2, 0), now: now), 'jue 24/12 02:00');
    expect(formatAgo(DateTime(2026, 12, 19, 15, 42), now: now), 'hace 3 min');
    expect(formatRemaining(DateTime(2026, 12, 24, 2, 0), now: now), 'faltan 4 d 10 h');
  });

  testWidgets('usa el primer Bridge que mide y muestra la barra más llena', (tester) async {
    final client = MockClient((request) async {
      if (request.url.host == 'batata') return http.Response('no', 404);
      return http.Response(jsonEncode(body), 200);
    });
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        appBar: AppBar(actions: [
          ClaudeUsageButton(baseUrls: const ['http://batata', 'http://mac'], httpClient: client),
        ]),
      ),
    ));
    await tester.pumpAndSettle();
    expect(find.text('28%'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('claude-usage-button')));
    await tester.pumpAndSettle();
    expect(find.text('Uso de Claude Code'), findsOneWidget);
    expect(find.text('Semana, Fable'), findsWidgets);
    expect(find.textContaining('Se reinicia'), findsNWidgets(2));
  });

  testWidgets('sin Bridge que mida, no ocupa lugar', (tester) async {
    final client = MockClient((_) async => http.Response('no', 404));
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: ClaudeUsageButton(baseUrls: const ['http://x'], httpClient: client)),
    ));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('claude-usage-button')), findsNothing);
  });
}
