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
      {
        'clave': 'w',
        'nombre': 'Semana, todos los modelos',
        'porcentaje': 28,
        'reinicia': '2026-12-24T02:00'
      },
      {
        'clave': 'f',
        'nombre': 'Semana, Fable',
        'porcentaje': 6,
        'reinicia': '2026-12-24T02:00'
      },
    ],
    'historia': [
      {'t': '2026-12-19T15:33', 'w': 27, 'f': 6},
      {'t': '2026-12-19T15:42', 'w': 28, 'f': 6},
    ],
  };

  test('formatos de hora', () {
    expect(formatUsageMoment(DateTime(2026, 12, 19, 15, 42), now: now),
        'hoy 15:42');
    expect(formatUsageMoment(DateTime(2026, 12, 24, 2, 0), now: now),
        'jue 24/12 02:00');
    expect(formatAgo(DateTime(2026, 12, 19, 15, 42), now: now), 'hace 3 min');
    expect(formatRemaining(DateTime(2026, 12, 24, 2, 0), now: now),
        'faltan 4 d 10 h');
  });

  testWidgets('usa el primer Bridge que mide y muestra la barra más llena',
      (tester) async {
    final client = MockClient((request) async {
      if (request.url.host == 'batata') return http.Response('no', 404);
      return http.Response(jsonEncode(body), 200);
    });
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        appBar: AppBar(actions: [
          ClaudeUsageButton(
              baseUrls: const ['http://batata', 'http://mac'],
              httpClient: client),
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
      home: Scaffold(
          body: ClaudeUsageButton(
              baseUrls: const ['http://x'], httpClient: client)),
    ));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('claude-usage-button')), findsNothing);
  });

  testWidgets('consumo por día: semana actual y flecha a la anterior',
      (tester) async {
    final status = ClaudeUsageStatus.fromJson({
      ...body,
      'dias': [
        {
          'fecha': '2026-12-11',
          'tokens': {'total': 15191778}
        },
        {
          'fecha': '2026-12-18',
          'consumo': {'w': 4, 'f': 1},
          'tokens': {'total': 820000}
        },
        {
          'fecha': '2026-12-19',
          'consumo': {'w': 6, 'f': 3},
          'tokens': {'total': 6666667}
        },
      ],
    });
    expect(status.days, hasLength(3));
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: ClaudeUsageSheet(status: status, now: now)),
    ));
    expect(find.text('Esta semana'), findsOneWidget);
    expect(find.text('14 al 20 dic'), findsOneWidget);
    expect(
        find.descendant(
            of: find.byKey(const ValueKey('usage-day-2026-12-18')),
            matching: find.text('4%')),
        findsOneWidget);
    expect(
        find.descendant(
            of: find.byKey(const ValueKey('usage-day-2026-12-19')),
            matching: find.text('6%')),
        findsOneWidget);
    expect(find.text('6,7 M'), findsOneWidget);
    expect(find.text('820 k'), findsOneWidget);
    expect(find.text('En la semana: 10% · 7,5 M tokens'), findsOneWidget);
    // La semana siguiente no existe todavía.
    final next = tester
        .widget<IconButton>(find.byKey(const ValueKey('usage-week-next')));
    expect(next.onPressed, isNull);
    await tester.tap(find.byKey(const ValueKey('usage-week-prev')));
    await tester.pump();
    expect(find.text('Semana pasada'), findsOneWidget);
    expect(find.text('7 al 13 dic'), findsOneWidget);
    expect(find.text('15,2 M'), findsOneWidget);
    expect(find.text('15,2 M tokens'), findsOneWidget);
    final prev = tester
        .widget<IconButton>(find.byKey(const ValueKey('usage-week-prev')));
    expect(prev.onPressed, isNull);
  });

  test('formatos de semana y tokens', () {
    expect(formatWeekRange(DateTime(2026, 12, 29)), '29 dic al 4 ene');
    expect(formatTokens(950), '950');
    expect(formatTokens(15191778), '15,2 M');
    expect(formatTokens(1200000), '1,2 M');
  });

  testWidgets(
      'la hoja con el gráfico entra en un celular de 360 dp con letra grande',
      (tester) async {
    tester.view.physicalSize = const Size(360 * 3, 720 * 3);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    final status = ClaudeUsageStatus.fromJson({
      ...body,
      'dias': [
        for (var d = 14; d <= 19; d++)
          {
            'fecha': '2026-12-$d',
            'consumo': {'w': d * 3 % 17, 'f': 1},
            'tokens': {'total': 18663395}
          },
      ],
    });
    await tester.pumpWidget(MaterialApp(
      home: MediaQuery(
        data: const MediaQueryData(
            size: Size(360, 720), textScaler: TextScaler.linear(1.3)),
        child: Scaffold(body: ClaudeUsageSheet(status: status, now: now)),
      ),
    ));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Esta semana'), findsOneWidget);
  });
}
