import 'dart:convert';
import 'dart:io';

import 'package:codex_mobile_frontend/src/ui/app_theme.dart';
import 'package:codex_mobile_frontend/src/widgets/claude_usage_button.dart';
import 'package:codex_mobile_frontend/src/widgets/whatsapp_usage_section.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

/// Con --dart-define=USAGE_SHOT=/carpeta guarda las capturas (datos de prueba).
const _shot = String.fromEnvironment('USAGE_SHOT');

Map<String, Object?> month(String m,
        {int free = 1, int? left, int charged = 1, int rejected = 0}) =>
    {
      'mes': m,
      'gratis': free,
      'limite': 1000,
      'quedan': left ?? 1000 - free,
      'cobrados': charged,
      'rechazados': rejected,
    };

Map<String, Object?> usage({
  String at = '2026-12-23T20:05:00',
  List<Object?>? numbers,
  String? error,
}) =>
    {
      'actualizado': at,
      'mes': '2026-12',
      'reinicia': '2027-01-01T00:00:00',
      'desde': '2026-12-23T19:50:33',
      'numeros': numbers ??
          [
            {
              'nombre': 'Nienfos',
              'meses': [month('2026-12')]
            }
          ],
      'ultimo_intento': at,
      'error': error,
    };

final now = DateTime(2026, 12, 23, 20, 8);
final claude = {
  'actualizado': '2026-12-23T20:05:00',
  'barras': [
    {
      'clave': 'w',
      'nombre': 'Semana, todos los modelos',
      'porcentaje': 28,
      'reinicia': '2026-12-24T02:00'
    },
  ],
};

Future<void> show(WidgetTester tester, String name,
    {Object? data,
    bool unreachable = false,
    double scale = 1,
    Future<void> Function()? before}) async {
  if (_shot.isNotEmpty) {
    for (final e in {
      'Roboto': [
        'Roboto-Regular.ttf',
        'Roboto-Medium.ttf',
        'Roboto-Bold.ttf'
      ],
      'MaterialIcons': ['MaterialIcons-Regular.otf']
    }.entries) {
      final l = FontLoader(e.key);
      for (final f in e.value) {
        l.addFont(Future.value(ByteData.view(File(
                '/opt/homebrew/share/flutter/bin/cache/artifacts/material_fonts/$f')
            .readAsBytesSync()
            .buffer)));
      }
      await l.load();
    }
  }
  tester.view.physicalSize = const Size(360 * 3, 720 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    debugShowCheckedModeBanner: false,
    theme: buildAppTheme(accent: AppPalette.accent)
        .copyWith(textTheme: ThemeData.dark().textTheme.apply(fontFamily: 'Roboto')),
    home: MediaQuery(
      data: MediaQueryData(
          size: const Size(360, 720), textScaler: TextScaler.linear(scale)),
      child: Scaffold(
        backgroundColor: AppPalette.surface,
        body: DefaultTextStyle.merge(
          style: const TextStyle(fontFamily: 'Roboto'),
          child: ClaudeUsageSheet(
            status: ClaudeUsageStatus.fromJson(claude),
            now: now,
            whatsapp: WhatsAppUsageSection(
              usage: WhatsAppUsage.fromJson(data),
              unreachable: unreachable,
              now: now,
            ),
          ),
        ),
      ),
    ),
  ));
  await tester.pumpAndSettle();
  await before?.call();
  expect(tester.takeException(), isNull);
  if (_shot.isNotEmpty) {
    await expectLater(
        find.byType(Scaffold), matchesGoldenFile('$_shot/$name.png'));
  }
}

Finder rich(String text) => find.textContaining(text, findRichText: true);

void main() {
  testWidgets('mes en curso: gratis, cuántas quedan, reinicio, cobrados y hora',
      (tester) async {
    await show(tester, '1-normal', data: usage());
    expect(find.text('WhatsApp: 1 de 1.000 gratis'), findsOneWidget);
    expect(rich('Quedan hasta 999 · Cobrados 1 · Rechazados 0'), findsOneWidget);
    expect(find.text('Diciembre 2026'), findsOneWidget);
    expect(find.text('contado desde el 23/12'), findsOneWidget);
    expect(find.text('Se reinicia vie 01/01 00:00 · faltan 8 d 3 h'),
        findsOneWidget);
    expect(find.text('Actualizado hoy 20:05 · hace 3 min'), findsNWidgets(2));
    expect(rich(r'$'), findsNothing);
  });

  testWidgets('no se pudo leer: lo dice y deja el último dato con su hora',
      (tester) async {
    await show(tester, '2-sin-lectura',
        data: usage(at: '2026-12-23T18:40:00', error: 'No hubo respuesta'));
    expect(
        find.text('No se pudo leer. Último dato hoy 18:40 · hace 1 h 28 min'),
        findsOneWidget);
    expect(find.text('WhatsApp: 1 de 1.000 gratis'), findsOneWidget);
  });

  testWidgets('dato viejo sin error (el servicio está parado): también lo dice',
      (tester) async {
    await show(tester, 'x', data: usage(at: '2026-12-23T19:40:00'));
    expect(find.textContaining('No se pudo leer. Último dato'), findsOneWidget);
  });

  testWidgets('nunca hubo lectura: no inventa un cero', (tester) async {
    await show(tester, '3-nunca-leido',
        data: {'actualizado': null, 'numeros': [], 'error': 'x'},
        unreachable: true);
    expect(find.textContaining('todavía no hay un dato anterior'),
        findsOneWidget);
    expect(find.textContaining('gratis'), findsNothing);
  });

  final two = [
    {
      'nombre': 'Nienfos',
      'meses': [
        month('2026-12', free: 1000, left: 0, charged: 64, rejected: 2),
        month('2026-11', free: 412, charged: 9, rejected: 1),
      ]
    },
    {
      'nombre': 'Sureste Automotores',
      'meses': [month('2026-12', free: 87, charged: 0)]
    },
  ];
  testWidgets('más de un número y mes anterior con las flechas', (tester) async {
    final data = {
      ...usage(numbers: two),
      'desde': '2026-11-10T09:00:00',
    };
    await show(tester, '4-dos-numeros', data: data);
    expect(find.text('Nienfos: 1.000 de 1.000 gratis'), findsOneWidget);
    expect(rich('Quedan 0 · Cobrados 64 · Rechazados 2'), findsOneWidget);
    expect(find.text('Sureste Automotores: 87 de 1.000 gratis'), findsOneWidget);
    expect(find.textContaining('contado desde'), findsNothing);
    await show(tester, '5-mes-anterior', data: data, before: () async {
      final prev = find.byKey(const ValueKey('whatsapp-month-prev'));
      await tester.ensureVisible(prev);
      await tester.tap(prev);
      await tester.pumpAndSettle();
    });
    expect(find.text('Noviembre 2026'), findsOneWidget);
    expect(find.text('Nienfos: 412 de 1.000 gratis'), findsOneWidget);
    expect(find.textContaining('Sureste'), findsNothing,
        reason: 'ese mes no hay datos de ese número: no se muestra en cero');
    expect(find.textContaining('Se reinicia vie'), findsNothing);
    expect(rich('Quedan'), findsNothing);
  });

  testWidgets('entra en 360 dp con letra grande', (tester) async {
    await show(tester, 'y', data: usage(numbers: two), scale: 1.5);
  });

  test('un mes incompleto o un cuerpo ajeno no se muestran', () {
    expect(WhatsAppUsage.fromJson(claude), isNull);
    expect(
        WhatsAppUsage.fromJson(usage(numbers: [
          {
            'nombre': 'A',
            'meses': [
              {'mes': '2026-12', 'gratis': 3}
            ]
          }
        ]))!
            .numbers,
        isEmpty);
  });

  testWidgets(
      'usa el Bridge con la lectura más nueva y no pierde el último dato',
      (tester) async {
    final t = DateTime.now();
    String at(int minutes) =>
        t.subtract(Duration(minutes: minutes)).toUtc().toIso8601String();
    var down = false;
    final client = MockClient((r) async {
      if (r.url.path == '/usage/claude') {
        return http.Response(jsonEncode(claude), 200);
      }
      if (down || r.url.host == 'batata') return http.Response('no', 404);
      return http.Response(
          jsonEncode(usage(
              at: at(r.url.host == 'mac' ? 180 : 2),
              numbers: [
                {
                  'nombre': 'N',
                  'meses': [month('2026-12', free: r.url.host == 'mac' ? 5 : 8)]
                }
              ])),
          200);
    });
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        appBar: AppBar(actions: [
          ClaudeUsageButton(
              baseUrls: const ['http://batata', 'http://mac', 'http://lenovo'],
              httpClient: client),
        ]),
      ),
    ));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('claude-usage-button')));
    await tester.pumpAndSettle();
    expect(find.text('WhatsApp: 8 de 1.000 gratis'), findsOneWidget);
    expect(find.textContaining('No se pudo leer'), findsNothing);
    down = true;
    await tester.pump(const Duration(minutes: 5));
    await tester.pumpAndSettle();
    expect(find.text('WhatsApp: 8 de 1.000 gratis'), findsOneWidget);
    expect(find.textContaining('No se pudo leer. Último dato'), findsOneWidget);
  });
}
