import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import '../ui/app_theme.dart';
import 'whatsapp_usage_section.dart';

/// Una barra de /usage de Claude Code (p. ej. «Semana, todos los modelos»).
class ClaudeUsageBar {
  const ClaudeUsageBar({
    required this.key,
    required this.name,
    required this.percent,
    this.resetsAt,
  });

  final String key;
  final String name;
  final int percent;
  final DateTime? resetsAt;

  factory ClaudeUsageBar.fromJson(Map<String, dynamic> json) => ClaudeUsageBar(
        key: (json['clave'] ?? json['nombre'] ?? '').toString(),
        name: (json['nombre'] ?? json['clave'] ?? '').toString(),
        percent: (json['porcentaje'] as num?)?.round() ?? 0,
        resetsAt: DateTime.tryParse((json['reinicia'] ?? '').toString()),
      );
}

class ClaudeUsagePoint {
  const ClaudeUsagePoint(this.at, this.values);
  final DateTime at;
  final Map<String, int> values;
}

/// Lo consumido en un día: cuánto subió cada barra semanal (puntos de %) y, si se
/// pudo contar, los tokens de las conversaciones de esta Mac (sin lecturas de caché).
class ClaudeUsageDay {
  const ClaudeUsageDay(
      {required this.date, required this.consumed, this.tokens});

  final DateTime date;
  final Map<String, int> consumed;
  final int? tokens;

  static ClaudeUsageDay? fromJson(Map<dynamic, dynamic> json) {
    final date = DateTime.tryParse((json['fecha'] ?? '').toString());
    if (date == null) return null;
    final consumed = <String, int>{};
    final raw = json['consumo'];
    if (raw is Map) {
      raw.forEach((k, v) {
        if (v is num) consumed[k.toString()] = v.round();
      });
    }
    final tokens = json['tokens'];
    return ClaudeUsageDay(
      date: DateTime(date.year, date.month, date.day),
      consumed: consumed,
      tokens: tokens is Map && tokens['total'] is num
          ? (tokens['total'] as num).round()
          : null,
    );
  }
}

/// Lo que reparte el regulador de cupo del Bridge: cuánto queda hoy para los chats
/// y para el trabajo automático, qué está corriendo y qué sigue.
class ClaudeUsageSplit {
  const ClaudeUsageSplit({
    required this.chatsLeft,
    required this.automaticLeft,
    this.running = const <String>[],
    this.next,
    this.notice = '',
  });

  final double chatsLeft;
  final double automaticLeft;
  final List<String> running;
  final String? next;
  final String notice;

  static ClaudeUsageSplit? fromJson(Object? json) {
    if (json is! Map) return null;
    final chats = json['chats'], automatic = json['automatico'];
    if (chats is! Map || automatic is! Map) return null;
    final chatsLeft = chats['quedan'], automaticLeft = automatic['quedan'];
    if (chatsLeft is! num || automaticLeft is! num) return null;
    List<String> titles(Object? items) => (items is List ? items : const [])
        .whereType<Map>()
        .map((i) => (i['titulo'] ?? '').toString())
        .where((t) => t.isNotEmpty)
        .toList();
    final next = titles(json['sigue']);
    return ClaudeUsageSplit(
      chatsLeft: chatsLeft.toDouble(),
      automaticLeft: automaticLeft.toDouble(),
      running: titles(json['corriendo']),
      next: next.isEmpty ? null : next.first,
      notice: (json['aviso'] ?? '').toString(),
    );
  }
}

class ClaudeUsageStatus {
  const ClaudeUsageStatus({
    required this.bars,
    required this.updatedAt,
    required this.lastAttemptAt,
    required this.history,
    this.days = const <ClaudeUsageDay>[],
    this.split,
    this.error,
  });

  final List<ClaudeUsageBar> bars;
  final DateTime? updatedAt;
  final DateTime? lastAttemptAt;
  final List<ClaudeUsagePoint> history;
  final List<ClaudeUsageDay> days;
  final ClaudeUsageSplit? split;
  final String? error;

  /// La barra que manda: la más llena.
  ClaudeUsageBar? get top => bars.isEmpty
      ? null
      : bars.reduce((a, b) => b.percent > a.percent ? b : a);

  factory ClaudeUsageStatus.fromJson(Map<String, dynamic> json) {
    final history = <ClaudeUsagePoint>[];
    for (final raw in (json['historia'] as List<dynamic>? ?? const [])) {
      if (raw is! Map) continue;
      final at = DateTime.tryParse((raw['t'] ?? '').toString());
      if (at == null) continue;
      final values = <String, int>{};
      raw.forEach((k, v) {
        if (k != 't' && v is num) values[k.toString()] = v.round();
      });
      history.add(ClaudeUsagePoint(at, values));
    }
    return ClaudeUsageStatus(
      bars: (json['barras'] as List<dynamic>? ?? const [])
          .whereType<Map>()
          .map((b) => ClaudeUsageBar.fromJson(b.cast<String, dynamic>()))
          .toList(),
      updatedAt: DateTime.tryParse((json['actualizado'] ?? '').toString()),
      lastAttemptAt:
          DateTime.tryParse((json['ultimo_intento'] ?? '').toString()),
      history: history,
      days: (json['dias'] as List<dynamic>? ?? const [])
          .whereType<Map>()
          .map(ClaudeUsageDay.fromJson)
          .whereType<ClaudeUsageDay>()
          .toList(),
      split: ClaudeUsageSplit.fromJson(json['presupuesto']),
      error: json['error']?.toString(),
    );
  }
}

Color claudeUsageColor(int percent) {
  if (percent >= 85) return AppPalette.red;
  if (percent >= 60) return AppPalette.amber;
  return AppPalette.accent;
}

const _weekdays = <String>['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom'];

String _two(int n) => n.toString().padLeft(2, '0');

/// «hoy 15:42», «ayer 09:05» o «mié 24/12 02:00», siempre en hora local.
String formatUsageMoment(DateTime moment, {DateTime? now}) {
  final local = moment.toLocal();
  final ref = (now ?? DateTime.now()).toLocal();
  final day = DateTime(local.year, local.month, local.day);
  final today = DateTime(ref.year, ref.month, ref.day);
  final hm = '${_two(local.hour)}:${_two(local.minute)}';
  final diff = day.difference(today).inDays;
  if (diff == 0) return 'hoy $hm';
  if (diff == -1) return 'ayer $hm';
  if (diff == 1) return 'mañana $hm';
  return '${_weekdays[local.weekday - 1]} ${_two(local.day)}/${_two(local.month)} $hm';
}

/// «hace 3 min», «hace 2 h 5 min».
String formatAgo(DateTime moment, {DateTime? now}) {
  final d = (now ?? DateTime.now()).difference(moment);
  if (d.inMinutes < 1) return 'recién';
  return 'hace ${_span(d)}';
}

/// «faltan 4 d 10 h», «faltan 2 h 15 min».
String formatRemaining(DateTime moment, {DateTime? now}) {
  final d = moment.difference(now ?? DateTime.now());
  if (d.isNegative) return 'ya se reinició';
  return 'faltan ${_span(d)}';
}

String _span(Duration d) {
  if (d.inDays >= 1) {
    final h = d.inHours % 24;
    return h == 0 ? '${d.inDays} d' : '${d.inDays} d $h h';
  }
  if (d.inHours >= 1) {
    final m = d.inMinutes % 60;
    return m == 0 ? '${d.inHours} h' : '${d.inHours} h $m min';
  }
  return '${d.inMinutes} min';
}

/// Indicador del uso de Claude Code en la barra superior. Consulta GET /usage/claude
/// cada 5 minutos (primero el Bridge activo, después los otros guardados: sólo la Mac
/// lo mide). Si ninguno lo tiene, no ocupa lugar.
class ClaudeUsageButton extends StatefulWidget {
  const ClaudeUsageButton({
    super.key,
    required this.baseUrls,
    this.compact = false,
    this.httpClient,
    this.refreshEvery = const Duration(minutes: 5),
  });

  final List<String> baseUrls;
  final bool compact;
  final http.Client? httpClient;
  final Duration refreshEvery;

  @override
  State<ClaudeUsageButton> createState() => _ClaudeUsageButtonState();
}

class _ClaudeUsageButtonState extends State<ClaudeUsageButton>
    with WidgetsBindingObserver {
  late final http.Client _client = widget.httpClient ?? http.Client();
  Timer? _timer;
  ClaudeUsageStatus? _status;
  String? _source;
  bool _loading = false;
  final _sheetStatus = ValueNotifier<ClaudeUsageStatus?>(null);
  final _whatsapp = ValueNotifier<
          ({WhatsAppUsage? usage, bool loading, bool unreachable})>(
      (usage: null, loading: true, unreachable: false));
  String? _whatsappSource;
  bool _whatsappLoading = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _refreshAll();
    _timer = Timer.periodic(widget.refreshEvery, (_) => _refreshAll());
  }

  @override
  void didUpdateWidget(covariant ClaudeUsageButton oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.baseUrls.join('|') != widget.baseUrls.join('|')) {
      _refreshAll();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _refreshAll();
  }

  @override
  void dispose() {
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    if (widget.httpClient == null) _client.close();
    _sheetStatus.dispose();
    _whatsapp.dispose();
    super.dispose();
  }

  void _refreshAll() {
    unawaited(_refresh());
    unawaited(_refreshWhatsApp());
  }

  /// El contador de WhatsApp lo lee un solo equipo. Se queda con la lectura más nueva:
  /// un equipo que dejó de leer sigue teniendo su último archivo.
  Future<void> _refreshWhatsApp() async {
    if (_whatsappLoading) return;
    _whatsappLoading = true;
    final before = _whatsapp.value.usage;
    WhatsAppUsage? best;
    try {
      for (final base in <String>[
        if (widget.baseUrls.contains(_whatsappSource)) _whatsappSource!,
        ...widget.baseUrls.where((u) => u != _whatsappSource),
      ]) {
        try {
          final response = await _client
              .get(Uri.parse('$base/usage/whatsapp'))
              .timeout(const Duration(seconds: 8));
          if (response.statusCode != 200) continue;
          final usage =
              WhatsAppUsage.fromJson(jsonDecode(utf8.decode(response.bodyBytes)));
          if (usage == null) continue;
          final at = usage.updatedAt, bestAt = best?.updatedAt;
          if (best == null ||
              (at != null && (bestAt == null || at.isAfter(bestAt)))) {
            best = usage;
            _whatsappSource = base;
          }
          if (usage.isFresh(DateTime.now())) break;
        } catch (_) {
          // Este Bridge no responde o no lo lee: probar el siguiente.
        }
      }
    } finally {
      _whatsappLoading = false;
    }
    if (!mounted) return;
    // Lo último bueno no se pierde si ahora nadie lo entrega o llega sin dato.
    final keep = best == null ||
        (best.updatedAt == null && before?.updatedAt != null);
    _whatsapp.value = (
      usage: keep ? before : best,
      loading: false,
      unreachable: keep,
    );
  }

  Future<void> _refresh() async {
    if (_loading) return;
    _loading = true;
    try {
      final ordered = <String>[
        if (_source != null && widget.baseUrls.contains(_source)) _source!,
        ...widget.baseUrls.where((u) => u != _source),
      ];
      for (final base in ordered) {
        try {
          final response = await _client
              .get(Uri.parse('$base/usage/claude'))
              .timeout(const Duration(seconds: 8));
          if (response.statusCode != 200) continue;
          final status = ClaudeUsageStatus.fromJson(
              jsonDecode(utf8.decode(response.bodyBytes))
                  as Map<String, dynamic>);
          if (status.bars.isEmpty) continue;
          if (!mounted) return;
          setState(() {
            _status = status;
            _source = base;
          });
          _sheetStatus.value = status;
          return;
        } catch (_) {
          // Este Bridge no responde o no mide el uso: probar el siguiente.
        }
      }
    } finally {
      _loading = false;
    }
  }

  void _openSheet() {
    _sheetStatus.value = _status;
    _refreshAll();
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppPalette.surface,
      shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
      builder: (_) => ValueListenableBuilder<ClaudeUsageStatus?>(
        valueListenable: _sheetStatus,
        builder: (context, status, _) => status == null
            ? const SizedBox(height: 120)
            : ValueListenableBuilder(
                valueListenable: _whatsapp,
                builder: (context, w, _) => ClaudeUsageSheet(
                  status: status,
                  whatsapp: WhatsAppUsageSection(
                    usage: w.usage,
                    loading: w.loading,
                    unreachable: w.unreachable,
                  ),
                ),
              ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final status = _status;
    final top = status?.top;
    if (status == null || top == null) return const SizedBox.shrink();
    final color = claudeUsageColor(top.percent);
    final stale = status.updatedAt != null &&
        DateTime.now().difference(status.updatedAt!) >
            const Duration(minutes: 20);
    final ring = SizedBox(
      width: widget.compact ? 30 : 16,
      height: widget.compact ? 30 : 16,
      child: Stack(
        alignment: Alignment.center,
        children: <Widget>[
          Positioned.fill(
            child: CircularProgressIndicator(
              value: top.percent / 100,
              strokeWidth: widget.compact ? 2.8 : 2.6,
              backgroundColor: AppPalette.borderStrong,
              color: color,
            ),
          ),
          if (widget.compact)
            Text(
              '${top.percent}',
              style: TextStyle(
                fontSize: 11,
                fontWeight: FontWeight.w700,
                color: stale ? AppPalette.textMuted : AppPalette.text,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
        ],
      ),
    );
    return Tooltip(
      message: 'Uso de Claude Code · ${top.name} ${top.percent}%',
      child: widget.compact
          // Celular: sólo el aro con el número, del tamaño de un ícono.
          ? IconButton(
              key: const ValueKey('claude-usage-button'),
              onPressed: _openSheet,
              visualDensity: VisualDensity.compact,
              icon: ring,
            )
          : Padding(
              padding: const EdgeInsets.symmetric(horizontal: 2, vertical: 10),
              child: InkWell(
                key: const ValueKey('claude-usage-button'),
                borderRadius: BorderRadius.circular(18),
                onTap: _openSheet,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 9),
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: 0.10),
                    borderRadius: BorderRadius.circular(18),
                    border: Border.all(color: color.withValues(alpha: 0.35)),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      ring,
                      const SizedBox(width: 6),
                      Text(
                        '${top.percent}%',
                        style: TextStyle(
                          fontSize: 12.5,
                          fontWeight: FontWeight.w700,
                          color: stale ? AppPalette.textMuted : AppPalette.text,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                      if (stale || status.error != null) ...[
                        const SizedBox(width: 3),
                        const Icon(Icons.schedule,
                            size: 12, color: AppPalette.amber),
                      ],
                    ],
                  ),
                ),
              ),
            ),
    );
  }
}

class ClaudeUsageSheet extends StatelessWidget {
  const ClaudeUsageSheet(
      {super.key, required this.status, this.whatsapp, this.now});

  final ClaudeUsageStatus status;

  /// El contador de WhatsApp, al pie de la misma hoja.
  final Widget? whatsapp;
  final DateTime? now;

  @override
  Widget build(BuildContext context) {
    final ref = now ?? DateTime.now();
    final updated = status.updatedAt;
    return SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 20),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Center(
              child: Container(
                width: 36,
                height: 4,
                decoration: BoxDecoration(
                    color: AppPalette.borderStrong,
                    borderRadius: BorderRadius.circular(2)),
              ),
            ),
            const SizedBox(height: 16),
            const Text('Uso de Claude Code',
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Row(children: <Widget>[
              const Icon(Icons.update, size: 14, color: AppPalette.textMuted),
              const SizedBox(width: 5),
              Flexible(
                child: Text(
                  updated == null
                      ? 'Sin datos todavía'
                      : 'Actualizado ${formatUsageMoment(updated, now: ref)} · ${formatAgo(updated, now: ref)}',
                  style: const TextStyle(
                      fontSize: 12.5, color: AppPalette.textMuted),
                ),
              ),
            ]),
            if (status.error != null) ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: AppPalette.amber.withValues(alpha: 0.10),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(
                  'La última lectura falló'
                  '${status.lastAttemptAt != null ? ' (${formatUsageMoment(status.lastAttemptAt!, now: ref)})' : ''}'
                  '. Muestro el último dato bueno.',
                  style:
                      const TextStyle(fontSize: 12.5, color: AppPalette.amber),
                ),
              ),
            ],
            const SizedBox(height: 18),
            for (final bar in status.bars) ...[
              _UsageBarTile(bar: bar, now: ref),
              if (bar.key == status.top?.key && status.split != null) ...[
                const SizedBox(height: 10),
                _SplitLines(split: status.split!),
              ] else if (bar.key == status.top?.key)
                for (final budget in [
                  ClaudeDailyBudget.compute(status, bar, now: ref)
                ])
                  if (budget != null) ...[
                    const SizedBox(height: 10),
                    _DailyBudgetLines(budget: budget),
                  ],
              const SizedBox(height: 16),
            ],
            if (status.days.isNotEmpty && status.top != null) ...[
              const SizedBox(height: 4),
              ClaudeUsageWeekChart(
                days: status.days,
                seriesKey: status.top!.key,
                now: ref,
              ),
            ],
            const SizedBox(height: 12),
            const Text(
              'Se lee de /usage en la Mac cada 5 minutos, sin usar el modelo. '
              'El consumo de cada día es cuánto subió el % de la semana ese día; '
              'los tokens son los de esta Mac, sin contar lecturas de caché.',
              style: TextStyle(fontSize: 11.5, color: AppPalette.textFaint),
            ),
            if (whatsapp != null) ...[
              const Divider(height: 36, color: AppPalette.border),
              whatsapp!,
            ],
          ],
        ),
      ),
    );
  }
}

class _UsageBarTile extends StatelessWidget {
  const _UsageBarTile({required this.bar, required this.now});

  final ClaudeUsageBar bar;
  final DateTime now;

  @override
  Widget build(BuildContext context) {
    final color = claudeUsageColor(bar.percent);
    final resets = bar.resetsAt;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: <Widget>[
            Expanded(
              child: Text(bar.name,
                  style: const TextStyle(
                      fontSize: 14, fontWeight: FontWeight.w600)),
            ),
            Text('${bar.percent}%',
                style: TextStyle(
                    fontSize: 22,
                    fontWeight: FontWeight.w800,
                    color: color,
                    fontFeatures: const [FontFeature.tabularFigures()])),
          ],
        ),
        const SizedBox(height: 6),
        ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: LinearProgressIndicator(
            value: bar.percent / 100,
            minHeight: 9,
            backgroundColor: AppPalette.surfaceHigher,
            color: color,
          ),
        ),
        if (resets != null) ...[
          const SizedBox(height: 6),
          Text(
            'Se reinicia ${formatUsageMoment(resets, now: now)} · ${formatRemaining(resets, now: now)}',
            style: const TextStyle(fontSize: 12, color: AppPalette.textMuted),
          ),
        ],
      ],
    );
  }
}

String formatTokens(int n) {
  String one(double v) =>
      (v >= 100 ? v.round().toString() : v.toStringAsFixed(1))
          .replaceAll('.', ',')
          .replaceAll(RegExp(r',0$'), '');
  if (n >= 1000000) return '${one(n / 1000000)} M';
  if (n >= 1000) return '${(n / 1000).round()} k';
  return '$n';
}

const _months = <String>[
  'ene',
  'feb',
  'mar',
  'abr',
  'may',
  'jun',
  'jul',
  'ago',
  'sep',
  'oct',
  'nov',
  'dic'
];

DateTime _mondayOf(DateTime d) {
  final day = DateTime(d.year, d.month, d.day);
  return day.subtract(Duration(days: day.weekday - 1));
}

/// «15 al 21 dic» o «29 dic al 4 ene».
String formatWeekRange(DateTime monday) {
  final sunday = DateTime(monday.year, monday.month, monday.day + 6);
  if (monday.month == sunday.month) {
    return '${monday.day} al ${sunday.day} ${_months[sunday.month - 1]}';
  }
  return '${monday.day} ${_months[monday.month - 1]} al ${sunday.day} ${_months[sunday.month - 1]}';
}

/// Gráfico de barras de lunes a domingo con lo consumido cada día. Arranca en la
/// semana actual; las flechas pasan a semanas anteriores (hasta la primera con datos).
class ClaudeUsageWeekChart extends StatefulWidget {
  const ClaudeUsageWeekChart({
    super.key,
    required this.days,
    required this.seriesKey,
    this.now,
  });

  final List<ClaudeUsageDay> days;
  final String seriesKey;
  final DateTime? now;

  @override
  State<ClaudeUsageWeekChart> createState() => _ClaudeUsageWeekChartState();
}

class _ClaudeUsageWeekChartState extends State<ClaudeUsageWeekChart> {
  int _weeksBack = 0;

  @override
  Widget build(BuildContext context) {
    final now = (widget.now ?? DateTime.now()).toLocal();
    final today = DateTime(now.year, now.month, now.day);
    final byDate = <DateTime, ClaudeUsageDay>{
      for (final d in widget.days) d.date: d,
    };
    final first = widget.days
        .map((d) => d.date)
        .fold<DateTime?>(null, (a, b) => a == null || b.isBefore(a) ? b : a);
    final thisMonday = _mondayOf(today);
    final maxBack = first == null
        ? 0
        : (thisMonday.difference(_mondayOf(first)).inDays / 7).round();
    final weeksBack = _weeksBack.clamp(0, maxBack);
    final monday = DateTime(
        thisMonday.year, thisMonday.month, thisMonday.day - 7 * weeksBack);
    final week = <DateTime>[
      for (var i = 0; i < 7; i++)
        DateTime(monday.year, monday.month, monday.day + i)
    ];
    final values = <int?>[
      for (final d in week) byDate[d]?.consumed[widget.seriesKey]
    ];
    final tokens = <int?>[for (final d in week) byDate[d]?.tokens];
    final scale = math.max(
        5, values.whereType<int>().fold<int>(0, (a, b) => math.max(a, b)));
    final totalPct = values.whereType<int>().fold<int>(0, (a, b) => a + b);
    final totalTokens = tokens.whereType<int>().fold<int>(0, (a, b) => a + b);
    final hasPct = values.any((v) => v != null);
    final title = weeksBack == 0
        ? 'Esta semana'
        : weeksBack == 1
            ? 'Semana pasada'
            : 'Hace $weeksBack semanas';

    Widget arrow(IconData icon, String key, int? goTo, String tip) =>
        IconButton(
          key: ValueKey(key),
          tooltip: tip,
          visualDensity: VisualDensity.compact,
          onPressed:
              goTo == null ? null : () => setState(() => _weeksBack = goTo),
          icon: Icon(icon),
        );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        const Text('Consumo por día',
            style: TextStyle(
                fontSize: 12.5,
                fontWeight: FontWeight.w600,
                color: AppPalette.textMuted)),
        Row(
          children: <Widget>[
            arrow(Icons.chevron_left, 'usage-week-prev',
                weeksBack < maxBack ? weeksBack + 1 : null, 'Semana anterior'),
            Expanded(
              child: Column(
                children: <Widget>[
                  Text(title,
                      key: const ValueKey('usage-week-title'),
                      style: const TextStyle(
                          fontSize: 14.5, fontWeight: FontWeight.w700)),
                  Text(formatWeekRange(monday),
                      style: const TextStyle(
                          fontSize: 12, color: AppPalette.textMuted)),
                ],
              ),
            ),
            arrow(Icons.chevron_right, 'usage-week-next',
                weeksBack > 0 ? weeksBack - 1 : null, 'Semana siguiente'),
          ],
        ),
        const SizedBox(height: 8),
        SizedBox(
          height: 170,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: <Widget>[
              for (var i = 0; i < 7; i++)
                Expanded(
                  child: _DayBar(
                    key: ValueKey(
                        'usage-day-${week[i].year}-${_two(week[i].month)}-${_two(week[i].day)}'),
                    label: _weekdays[i],
                    dayNumber: week[i].day,
                    value: values[i],
                    tokens: tokens[i],
                    scale: scale,
                    isToday: week[i] == today,
                    isFuture: week[i].isAfter(today),
                  ),
                ),
            ],
          ),
        ),
        const SizedBox(height: 10),
        Text(
          [
            if (hasPct) 'En la semana: $totalPct%',
            if (totalTokens > 0) '${formatTokens(totalTokens)} tokens',
            if (!hasPct && totalTokens == 0) 'Sin datos esta semana',
          ].join(' · '),
          key: const ValueKey('usage-week-total'),
          style: const TextStyle(fontSize: 12.5, color: AppPalette.textMuted),
        ),
      ],
    );
  }
}

class _DayBar extends StatelessWidget {
  const _DayBar({
    super.key,
    required this.label,
    required this.dayNumber,
    required this.value,
    required this.tokens,
    required this.scale,
    required this.isToday,
    required this.isFuture,
  });

  final String label;
  final int dayNumber;
  final int? value;
  final int? tokens;
  final int scale;
  final bool isToday;
  final bool isFuture;

  @override
  Widget build(BuildContext context) {
    final v = value;
    final color =
        isToday ? AppPalette.accent : AppPalette.accent.withValues(alpha: 0.6);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 3),
      child: Column(
        children: <Widget>[
          Expanded(
            child: LayoutBuilder(builder: (context, box) {
              final maxBar = math.max(8.0, box.maxHeight - 24);
              final height = isFuture || v == null || v == 0
                  ? 3.0
                  : math.max(6.0, maxBar * v / scale);
              return Column(
                mainAxisAlignment: MainAxisAlignment.end,
                children: <Widget>[
                  SizedBox(
                    height: 20,
                    child: FittedBox(
                      child: Text(
                        isFuture ? '' : (v == null ? '—' : '$v%'),
                        style: TextStyle(
                          fontSize: 12.5,
                          fontWeight: FontWeight.w700,
                          color: v == null
                              ? AppPalette.textFaint
                              : AppPalette.text,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 4),
                  Container(
                    height: height,
                    decoration: BoxDecoration(
                      color: isFuture || v == null
                          ? AppPalette.surfaceHigher
                          : color,
                      borderRadius: BorderRadius.circular(4),
                    ),
                  ),
                ],
              );
            }),
          ),
          const SizedBox(height: 6),
          Text(
            label,
            style: TextStyle(
              fontSize: 11.5,
              fontWeight: isToday ? FontWeight.w700 : FontWeight.w500,
              color: isToday ? AppPalette.accent : AppPalette.textMuted,
            ),
          ),
          Text('$dayNumber',
              style:
                  const TextStyle(fontSize: 11, color: AppPalette.textFaint)),
          SizedBox(
            height: 15,
            child: FittedBox(
              child: Text(
                tokens == null || isFuture ? '' : formatTokens(tokens!),
                style: const TextStyle(
                    fontSize: 10.5, color: AppPalette.textFaint),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Reparto de lo que queda de la semana entre los días hasta el reinicio.
///
/// Al empezar el día se fija la cuota de hoy: (100 − % con que arrancó el día) ÷ días
/// que faltan, contando hoy. El día del reinicio cuenta sólo si se reinicia a las 8:00
/// o después. Lo usado hoy se descuenta de la cuota; si hoy se usa más que la cuota,
/// lo de más se descuenta del promedio del resto de los días.
class ClaudeDailyBudget {
  const ClaudeDailyBudget({
    required this.today,
    required this.startPercent,
    required this.days,
    required this.todayQuota,
    required this.usedToday,
    required this.restDays,
    required this.restPerDay,
  });

  final DateTime today;
  final int startPercent;
  final int days;
  final double todayQuota;
  final int usedToday;
  final int restDays;
  final double? restPerDay;

  double get leftToday => math.max(0, todayQuota - usedToday);

  static ClaudeDailyBudget? compute(
      ClaudeUsageStatus status, ClaudeUsageBar bar,
      {DateTime? now}) {
    final resets = bar.resetsAt?.toLocal();
    if (resets == null) return null;
    final ref = (now ?? DateTime.now()).toLocal();
    final today = DateTime(ref.year, ref.month, ref.day);
    final resetDay = DateTime(resets.year, resets.month, resets.day);
    var days = resetDay.difference(today).inDays + (resets.hour >= 8 ? 1 : 0);
    if (days < 1) days = 1;

    // % con el que arrancó el día: la última foto de antes de las 00:00 (o la primera
    // de hoy si no hay). Si la semana se reinició después de esa foto, arrancó en 0.
    final points = status.history
        .where((p) => p.values[bar.key] != null)
        .toList()
      ..sort((a, b) => a.at.compareTo(b.at));
    ClaudeUsagePoint? before;
    ClaudeUsagePoint? firstToday;
    for (final p in points) {
      final at = p.at.toLocal();
      if (at.isBefore(today)) {
        before = p;
      } else {
        firstToday ??= p;
      }
    }
    final base = before ?? firstToday;
    var start = base?.values[bar.key] ?? bar.percent;
    final previousReset = resets.subtract(const Duration(days: 7));
    if (base != null &&
        base.at.toLocal().isBefore(previousReset) &&
        !previousReset.isAfter(ref)) {
      start = 0;
    }
    if (start > bar.percent) start = bar.percent;

    final quota = (100 - start) / days;
    final used = math.max(0, bar.percent - start);
    final restDays = days - 1;
    final restPerDay = restDays < 1
        ? null
        : math.max(
            0.0, (100 - start - math.max(used.toDouble(), quota)) / restDays);
    return ClaudeDailyBudget(
      today: today,
      startPercent: start,
      days: days,
      todayQuota: quota,
      usedToday: used,
      restDays: restDays,
      restPerDay: restPerDay,
    );
  }
}

String formatPercent2(double v) => v.toStringAsFixed(2).replaceAll('.', ',');

String _points(double v) =>
    v.toStringAsFixed(1).replaceAll('.', ',').replaceAll(RegExp(r',0$'), '');

class _SplitLines extends StatelessWidget {
  const _SplitLines({required this.split});

  final ClaudeUsageSplit split;

  @override
  Widget build(BuildContext context) {
    const label = TextStyle(fontSize: 12.5, color: AppPalette.textMuted);
    const value = TextStyle(
      fontSize: 12.5,
      color: AppPalette.text,
      fontWeight: FontWeight.w600,
      fontFeatures: [FontFeature.tabularFigures()],
    );
    Widget line(String name, String text) => Padding(
          padding: const EdgeInsets.only(bottom: 3),
          child: Text.rich(TextSpan(children: <InlineSpan>[
            TextSpan(text: name, style: label),
            TextSpan(text: text, style: value),
          ])),
        );
    return Column(
      key: const ValueKey('usage-split'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        line('Quedan hoy para tus chats: ', '${_points(split.chatsLeft)}%'),
        line('Quedan hoy para lo automático: ',
            '${_points(split.automaticLeft)}%'),
        for (final title in split.running) line('Corriendo: ', title),
        if (split.next != null) line('Sigue: ', split.next!),
        if (split.notice.isNotEmpty) Text(split.notice, style: label),
        const Text('El reparto es una estimación.', style: label),
      ],
    );
  }
}

class _DailyBudgetLines extends StatelessWidget {
  const _DailyBudgetLines({required this.budget});

  final ClaudeDailyBudget budget;

  @override
  Widget build(BuildContext context) {
    final b = budget;
    final todayName = _weekdays[b.today.weekday - 1];
    String dayName(int offset) => _weekdays[
        DateTime(b.today.year, b.today.month, b.today.day + offset).weekday -
            1];
    final restLabel =
        b.restDays == 1 ? dayName(1) : '${dayName(1)} a ${dayName(b.restDays)}';
    const label = TextStyle(fontSize: 12.5, color: AppPalette.textMuted);
    const value = TextStyle(
      fontSize: 12.5,
      color: AppPalette.text,
      fontWeight: FontWeight.w600,
      fontFeatures: [FontFeature.tabularFigures()],
    );
    return Column(
      key: const ValueKey('usage-daily-budget'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Text.rich(
          TextSpan(children: <InlineSpan>[
            TextSpan(text: 'Hoy ($todayName): ', style: label),
            TextSpan(text: '${formatPercent2(b.todayQuota)}%', style: value),
            const TextSpan(text: ' · usaste ', style: label),
            TextSpan(
                text: formatPercent2(b.usedToday.toDouble()), style: value),
            const TextSpan(text: ' · te quedan ', style: label),
            TextSpan(text: formatPercent2(b.leftToday), style: value),
          ]),
          key: const ValueKey('usage-budget-today'),
        ),
        if (b.restPerDay != null) ...[
          const SizedBox(height: 3),
          Text.rich(
            TextSpan(children: <InlineSpan>[
              TextSpan(
                  text:
                      '${restLabel[0].toUpperCase()}${restLabel.substring(1)}: ',
                  style: label),
              TextSpan(
                  text: '${formatPercent2(b.restPerDay!)}% por día',
                  style: value),
            ]),
            key: const ValueKey('usage-budget-rest'),
          ),
        ],
      ],
    );
  }
}
