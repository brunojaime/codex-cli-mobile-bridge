import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import '../ui/app_theme.dart';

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

class ClaudeUsageStatus {
  const ClaudeUsageStatus({
    required this.bars,
    required this.updatedAt,
    required this.lastAttemptAt,
    required this.history,
    this.error,
  });

  final List<ClaudeUsageBar> bars;
  final DateTime? updatedAt;
  final DateTime? lastAttemptAt;
  final List<ClaudeUsagePoint> history;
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

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(_refresh());
    _timer = Timer.periodic(widget.refreshEvery, (_) => unawaited(_refresh()));
  }

  @override
  void didUpdateWidget(covariant ClaudeUsageButton oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.baseUrls.join('|') != widget.baseUrls.join('|')) {
      unawaited(_refresh());
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(_refresh());
  }

  @override
  void dispose() {
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    if (widget.httpClient == null) _client.close();
    _sheetStatus.dispose();
    super.dispose();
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
    unawaited(_refresh());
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
            : ClaudeUsageSheet(status: status),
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
  const ClaudeUsageSheet({super.key, required this.status, this.now});

  final ClaudeUsageStatus status;
  final DateTime? now;

  @override
  Widget build(BuildContext context) {
    final ref = now ?? DateTime.now();
    final updated = status.updatedAt;
    return SafeArea(
      child: Padding(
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
                  style: const TextStyle(fontSize: 12.5, color: AppPalette.amber),
                ),
              ),
            ],
            const SizedBox(height: 18),
            for (final bar in status.bars) ...[
              _UsageBarTile(bar: bar, now: ref),
              const SizedBox(height: 16),
            ],
            if (status.history.length >= 2) ...[
              const Text('Últimos 7 días',
                  style: TextStyle(
                      fontSize: 12.5,
                      fontWeight: FontWeight.w600,
                      color: AppPalette.textMuted)),
              const SizedBox(height: 8),
              SizedBox(
                height: 90,
                width: double.infinity,
                child: CustomPaint(
                  painter: _HistoryPainter(
                    history: status.history,
                    keys: status.bars.map((b) => b.key).toList(),
                  ),
                ),
              ),
              const SizedBox(height: 6),
              Wrap(spacing: 14, children: <Widget>[
                for (var i = 0; i < status.bars.length; i++)
                  Row(mainAxisSize: MainAxisSize.min, children: <Widget>[
                    Container(
                        width: 10,
                        height: 3,
                        color: _seriesColors[i % _seriesColors.length]),
                    const SizedBox(width: 5),
                    Text(status.bars[i].name,
                        style: const TextStyle(
                            fontSize: 11.5, color: AppPalette.textMuted)),
                  ]),
              ]),
            ],
            const SizedBox(height: 12),
            const Text(
              'Se lee de /usage en la Mac cada 5 minutos, sin usar el modelo.',
              style: TextStyle(fontSize: 11.5, color: AppPalette.textFaint),
            ),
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

const _seriesColors = <Color>[AppPalette.accent, AppPalette.amber, AppPalette.accentDev];

class _HistoryPainter extends CustomPainter {
  _HistoryPainter({required this.history, required this.keys});

  final List<ClaudeUsagePoint> history;
  final List<String> keys;

  @override
  void paint(Canvas canvas, Size size) {
    final grid = Paint()
      ..color = AppPalette.border
      ..strokeWidth = 1;
    for (final f in const [0.0, 0.5, 1.0]) {
      final y = size.height * (1 - f);
      canvas.drawLine(Offset(0, y), Offset(size.width, y), grid);
    }
    final first = history.first.at.millisecondsSinceEpoch;
    final last = history.last.at.millisecondsSinceEpoch;
    final span = math.max(1, last - first);
    for (var i = 0; i < keys.length; i++) {
      final path = Path();
      var started = false;
      for (final p in history) {
        final v = p.values[keys[i]];
        if (v == null) continue;
        final x = size.width * (p.at.millisecondsSinceEpoch - first) / span;
        final y = size.height * (1 - v.clamp(0, 100) / 100);
        if (started) {
          path.lineTo(x, y);
        } else {
          path.moveTo(x, y);
          started = true;
        }
      }
      canvas.drawPath(
          path,
          Paint()
            ..color = _seriesColors[i % _seriesColors.length]
            ..strokeWidth = 2
            ..style = PaintingStyle.stroke
            ..strokeJoin = StrokeJoin.round);
    }
  }

  @override
  bool shouldRepaint(covariant _HistoryPainter old) =>
      old.history != history || old.keys != keys;
}
