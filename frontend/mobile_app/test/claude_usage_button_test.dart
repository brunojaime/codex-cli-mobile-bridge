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

  group('reparto por día', () {
    ClaudeUsageStatus st(int current, List<List<Object>> hist, String resets) =>
        ClaudeUsageStatus.fromJson({
          'barras': [
            {
              'clave': 'w',
              'nombre': 'Semana',
              'porcentaje': current,
              'reinicia': resets
            },
          ],
          'historia': [
            for (final h in hist) {'t': h[0], 'w': h[1]},
          ],
        });
    final sunday = DateTime(2026, 12, 20, 15, 0);
    const thu2am = '2026-12-24T02:00';

    test('arranca en 60: 10 por día; usé 5 → quedan 5 hoy y 10 el resto', () {
      final s = st(
          65,
          [
            ['2026-12-19T23:58', 60],
            ['2026-12-20T10:00', 63],
          ],
          thu2am);
      final b = ClaudeDailyBudget.compute(s, s.bars.first, now: sunday)!;
      expect(b.days, 4);
      expect(b.startPercent, 60);
      expect(formatPercent2(b.todayQuota), '10,00');
      expect(b.usedToday, 5);
      expect(formatPercent2(b.leftToday), '5,00');
      expect(formatPercent2(b.restPerDay!), '10,00');
    });

    test('me paso de la cuota: hoy queda 0 y el resto baja', () {
      for (final c in [
        [71, '9,67'],
        [72, '9,33'],
      ]) {
        final s = st(
            c[0] as int,
            [
              ['2026-12-19T23:58', 60],
            ],
            thu2am);
        final b = ClaudeDailyBudget.compute(s, s.bars.first, now: sunday)!;
        expect(b.usedToday, (c[0] as int) - 60);
        expect(formatPercent2(b.leftToday), '0,00');
        expect(formatPercent2(b.restPerDay!), c[1]);
      }
    });

    test('al día siguiente se rehace con el % de medianoche', () {
      final s = st(
          65,
          [
            ['2026-12-19T23:58', 60],
            ['2026-12-20T23:59', 65],
          ],
          thu2am);
      final b = ClaudeDailyBudget.compute(s, s.bars.first,
          now: DateTime(2026, 12, 21, 9))!;
      expect(b.days, 3);
      expect(formatPercent2(b.todayQuota), '11,67');
      expect(formatPercent2(b.restPerDay!), '11,67');
    });

    test('reinicio a las 8 o después: ese día cuenta', () {
      final s = st(
          60,
          [
            ['2026-12-19T23:58', 60],
          ],
          '2026-12-24T09:00');
      expect(ClaudeDailyBudget.compute(s, s.bars.first, now: sunday)!.days, 5);
    });

    testWidgets('se muestra debajo de la barra, sin colores de alerta',
        (tester) async {
      final s = st(
          71,
          [
            ['2026-12-19T23:58', 60],
          ],
          thu2am);
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: ClaudeUsageSheet(status: s, now: sunday)),
      ));
      expect(find.text('Hoy (dom): 10,00% · usaste 11,00 · te quedan 0,00'),
          findsOneWidget);
      expect(find.text('Lun a mié: 9,67% por día'), findsOneWidget);
    });

    testWidgets('con el regulador muestra el reparto, lo que corre y lo que sigue',
        (tester) async {
      final s = ClaudeUsageStatus.fromJson({
        'barras': [
          {'clave': 'w', 'nombre': 'Semana', 'porcentaje': 74, 'reinicia': thu2am}
        ],
        'presupuesto': {
          'aviso': '',
          'chats': {'quedan': 6.3},
          'automatico': {'quedan': 19},
          'corriendo': [
            {'titulo': 'Arreglo A'}
          ],
          'sigue': [
            {'titulo': 'Mejora B'},
            {'titulo': 'Mejora C'}
          ],
        },
      });
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: ClaudeUsageSheet(status: s, now: sunday)),
      ));
      expect(find.text('Quedan hoy para tus chats: 6,3%'), findsOneWidget);
      expect(find.text('Quedan hoy para lo automático: 19%'), findsOneWidget);
      expect(find.text('Corriendo: Arreglo A'), findsOneWidget);
      expect(find.text('Sigue: Mejora B'), findsOneWidget);
      expect(find.byKey(const ValueKey('usage-daily-budget')), findsNothing);
      expect(ClaudeUsageSplit.fromJson({'chats': 3}), isNull);
    });
  });
}
