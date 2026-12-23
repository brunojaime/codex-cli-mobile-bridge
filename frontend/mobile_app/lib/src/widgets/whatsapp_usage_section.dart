import 'package:flutter/material.dart';

import '../ui/app_theme.dart';
import 'claude_usage_button.dart'
    show formatAgo, formatRemaining, formatUsageMoment;

/// Mensajes de un número en un mes, contados por el medidor de nienfos-whatsapp.
class WhatsAppMonth {
  const WhatsAppMonth({
    required this.month,
    required this.free,
    required this.limit,
    required this.left,
    required this.charged,
    required this.rejected,
  });

  /// «2026-12».
  final String month;
  final int free;
  final int limit;
  final int left;
  final int charged;
  final int rejected;

  /// Un mes al que le falta un número no se muestra: sería un cero que nadie leyó.
  static WhatsAppMonth? fromJson(Object? json) {
    if (json is! Map) return null;
    final month = json['mes'];
    final numbers = <int>[
      for (final k in ['gratis', 'limite', 'quedan', 'cobrados', 'rechazados'])
        if (json[k] is num) (json[k] as num).round(),
    ];
    if (month is! String ||
        !RegExp(r'^\d{4}-(0[1-9]|1[0-2])$').hasMatch(month) ||
        numbers.length != 5 ||
        numbers[1] <= 0) {
      return null;
    }
    return WhatsAppMonth(
      month: month,
      free: numbers[0],
      limit: numbers[1],
      left: numbers[2],
      charged: numbers[3],
      rejected: numbers[4],
    );
  }
}

class WhatsAppNumber {
  const WhatsAppNumber({required this.name, required this.months});
  final String name;
  final List<WhatsAppMonth> months;
}

/// Lo que responde GET /usage/whatsapp.
class WhatsAppUsage {
  const WhatsAppUsage({
    required this.numbers,
    this.updatedAt,
    this.month,
    this.resetsAt,
    this.since,
    this.error,
  });

  final List<WhatsAppNumber> numbers;
  final DateTime? updatedAt;

  /// Mes en curso cuando se leyó.
  final String? month;
  final DateTime? resetsAt;

  /// Primer mensaje contado: lo anterior de ese mes no está incluido.
  final DateTime? since;
  final String? error;

  /// Los meses con datos, del más nuevo al más viejo.
  List<String> get months => (<String>{
        if (month != null) month!,
        for (final n in numbers)
          for (final m in n.months) m.month,
      }.toList()
        ..sort())
      .reversed
      .toList();

  /// Sin error y leído hace poco (el servicio lee cada 5 minutos).
  bool isFresh(DateTime now) =>
      error == null &&
      updatedAt != null &&
      now.difference(updatedAt!) <= const Duration(minutes: 20);

  static WhatsAppUsage? fromJson(Object? json) {
    if (json is! Map || json['numeros'] is! List) return null;
    DateTime? date(String key) =>
        DateTime.tryParse((json[key] ?? '').toString());
    final numbers = <WhatsAppNumber>[
      for (final n in (json['numeros'] as List).whereType<Map>())
        WhatsAppNumber(
          name: (n['nombre'] ?? 'WhatsApp').toString(),
          months: (n['meses'] is List ? n['meses'] as List : const [])
              .map(WhatsAppMonth.fromJson)
              .whereType<WhatsAppMonth>()
              .toList(),
        ),
    ];
    return WhatsAppUsage(
      numbers: numbers.where((n) => n.months.isNotEmpty).toList(),
      updatedAt: date('actualizado'),
      month: json['mes'] is String ? json['mes'] as String : null,
      resetsAt: date('reinicia'),
      since: date('desde'),
      error: json['error']?.toString(),
    );
  }
}

const _monthNames = <String>[
  'Enero',
  'Febrero',
  'Marzo',
  'Abril',
  'Mayo',
  'Junio',
  'Julio',
  'Agosto',
  'Septiembre',
  'Octubre',
  'Noviembre',
  'Diciembre',
];

/// «Diciembre 2026».
String formatWhatsAppMonth(String month) =>
    '${_monthNames[int.parse(month.substring(5)) - 1]} ${month.substring(0, 4)}';

/// «1.000».
String formatThousands(int n) => n.toString().replaceAllMapped(
    RegExp(r'(\d)(?=(\d{3})+$)'), (m) => '${m[1]}.');

/// Contador de WhatsApp dentro de la hoja de uso: cuántas respuestas gratis van en
/// el mes, cobrados y rechazados por número. Las flechas pasan a meses anteriores.
/// Sin colores de alerta ni pesos: el medidor sabe cuántos, no cuánto.
class WhatsAppUsageSection extends StatefulWidget {
  const WhatsAppUsageSection({
    super.key,
    required this.usage,
    this.loading = false,
    this.unreachable = false,
    this.now,
  });

  /// Último dato bueno; null si nunca se pudo leer.
  final WhatsAppUsage? usage;
  final bool loading;

  /// La última consulta no encontró ningún Bridge que lo entregue.
  final bool unreachable;
  final DateTime? now;

  @override
  State<WhatsAppUsageSection> createState() => _WhatsAppUsageSectionState();
}

class _WhatsAppUsageSectionState extends State<WhatsAppUsageSection> {
  String? _picked;

  static const _muted = TextStyle(fontSize: 12.5, color: AppPalette.textMuted);
  static const _value = TextStyle(
    fontSize: 12.5,
    color: AppPalette.text,
    fontWeight: FontWeight.w600,
    fontFeatures: [FontFeature.tabularFigures()],
  );

  @override
  Widget build(BuildContext context) {
    final now = widget.now ?? DateTime.now();
    final usage = widget.usage;
    final updated = usage?.updatedAt;
    final failed =
        widget.unreachable || (usage != null && !usage.isFresh(now));
    return Column(
      key: const ValueKey('whatsapp-usage'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        const Text('Mensajes de WhatsApp',
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        if (updated == null)
          Text(
            widget.loading && !failed
                ? 'Leyendo…'
                : 'No se pudo leer el contador y todavía no hay un dato anterior.',
            style: _muted,
          )
        else ...[
          Row(children: <Widget>[
            const Icon(Icons.update, size: 14, color: AppPalette.textMuted),
            const SizedBox(width: 5),
            Flexible(
              child: Text(
                '${failed ? 'No se pudo leer. Último dato' : 'Actualizado'} '
                '${formatUsageMoment(updated, now: now)} · ${formatAgo(updated, now: now)}',
                style: _muted,
              ),
            ),
          ]),
          const SizedBox(height: 10),
          if (usage!.months.isEmpty || usage.numbers.isEmpty)
            const Text('Todavía no se contó ningún mensaje.', style: _muted)
          else
            ..._month(usage, now),
        ],
      ],
    );
  }

  List<Widget> _month(WhatsAppUsage usage, DateTime now) {
    final months = usage.months;
    final at = months.contains(_picked) ? months.indexOf(_picked!) : 0;
    final month = months[at];
    final since = usage.since?.toLocal();
    final partial = since != null &&
        '${since.year}-${since.month.toString().padLeft(2, '0')}' == month;
    final numbers = <(String, WhatsAppMonth)>[
      for (final n in usage.numbers)
        for (final m in n.months)
          if (m.month == month) (n.name, m),
    ];
    Widget arrow(IconData icon, String key, int? goTo, String tip) =>
        IconButton(
          key: ValueKey(key),
          tooltip: tip,
          visualDensity: VisualDensity.compact,
          onPressed:
              goTo == null ? null : () => setState(() => _picked = months[goTo]),
          icon: Icon(icon),
        );
    return <Widget>[
      Row(children: <Widget>[
        arrow(Icons.chevron_left, 'whatsapp-month-prev',
            at < months.length - 1 ? at + 1 : null, 'Mes anterior'),
        Expanded(
          child: Column(children: <Widget>[
            Text(formatWhatsAppMonth(month),
                key: const ValueKey('whatsapp-month-title'),
                style: const TextStyle(
                    fontSize: 14.5, fontWeight: FontWeight.w700)),
            if (partial)
              Text('contado desde el ${since.day}/${since.month}',
                  style:
                      const TextStyle(fontSize: 12, color: AppPalette.textMuted)),
          ]),
        ),
        arrow(Icons.chevron_right, 'whatsapp-month-next',
            at > 0 ? at - 1 : null, 'Mes siguiente'),
      ]),
      const SizedBox(height: 8),
      for (final (name, m) in numbers)
        _number(usage.numbers.length > 1 ? name : 'WhatsApp', m,
            current: month == usage.month, partial: partial),
      if (month == usage.month && usage.resetsAt != null)
        Text(
          'Se reinicia ${formatUsageMoment(usage.resetsAt!, now: now)} · '
          '${formatRemaining(usage.resetsAt!, now: now)}',
          style: const TextStyle(fontSize: 12, color: AppPalette.textMuted),
        ),
    ];
  }

  Widget _number(String name, WhatsAppMonth m,
      {required bool current, required bool partial}) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(
            '$name: ${formatThousands(m.free)} de ${formatThousands(m.limit)} gratis',
            style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 6),
          ClipRRect(
            borderRadius: BorderRadius.circular(6),
            child: LinearProgressIndicator(
              value: (m.free / m.limit).clamp(0.0, 1.0),
              minHeight: 9,
              backgroundColor: AppPalette.surfaceHigher,
              color: AppPalette.accent,
            ),
          ),
          const SizedBox(height: 6),
          Text.rich(TextSpan(style: _muted, children: <InlineSpan>[
            if (current) ...[
              // Si el mes se empezó a contar tarde, lo de antes también gastó gratis.
              TextSpan(text: partial && m.left > 0 ? 'Quedan hasta ' : 'Quedan '),
              TextSpan(text: formatThousands(m.left), style: _value),
              const TextSpan(text: ' · '),
            ],
            const TextSpan(text: 'Cobrados '),
            TextSpan(text: formatThousands(m.charged), style: _value),
            const TextSpan(text: ' · Rechazados '),
            TextSpan(text: formatThousands(m.rejected), style: _value),
          ])),
        ],
      ),
    );
  }
}
