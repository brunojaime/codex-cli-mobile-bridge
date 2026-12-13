import 'dart:async';

import 'package:flutter/material.dart';

import '../services/show_request_client.dart';

const _cardColor = Color(0xFF17181C);
const _borderColor = Color(0xFF30333A);
const _accent = Color(0xFF55D6BE);
const _muted = Color(0xFFCBCED7);

/// Botones «Mostrame / Mostranos / Mostrale» y tarjetas de los pedidos del chat.
/// Elegir a quién y cómo es inmediato y no usa IA; recién «Pedir» llega al agente.
class ShowPanel extends StatefulWidget {
  const ShowPanel({
    super.key,
    required this.baseUrl,
    required this.sessionId,
    required this.composerController,
    this.client,
    this.enablePolling = true,
  });

  final String baseUrl;
  final String? sessionId;
  final TextEditingController composerController;
  final ShowRequestClient? client;
  final bool enablePolling;

  @override
  State<ShowPanel> createState() => _ShowPanelState();
}

class _ShowPanelState extends State<ShowPanel> {
  late ShowRequestClient _client;
  List<ShowRequest> _items = <ShowRequest>[];
  Timer? _timer;
  final Set<String> _busy = <String>{};
  String? _error;

  @override
  void initState() {
    super.initState();
    _client = widget.client ?? ShowRequestClient(baseUrl: widget.baseUrl);
    _load();
  }

  @override
  void didUpdateWidget(covariant ShowPanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.baseUrl != widget.baseUrl && widget.client == null) {
      _client = ShowRequestClient(baseUrl: widget.baseUrl);
    }
    if (oldWidget.sessionId != widget.sessionId ||
        oldWidget.baseUrl != widget.baseUrl) {
      _items = <ShowRequest>[];
      _load();
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    _timer?.cancel();
    final sessionId = widget.sessionId;
    if (sessionId == null) return;
    try {
      final items = await _client.list(sessionId);
      if (!mounted || widget.sessionId != sessionId) return;
      setState(() {
        _items = items;
        _error = null;
      });
    } catch (_) {
      // Sin backend nuevo o sin conexión: los botones siguen disponibles.
    }
    if (!widget.enablePolling || !mounted) return;
    final open = _items.any((item) => item.isOpen);
    _timer = Timer(Duration(seconds: open ? 6 : 30), _load);
  }

  List<ShowRequest> get _visible {
    final now = DateTime.now().toUtc();
    return _items.where((item) {
      if (item.isOpen) return true;
      final updated = DateTime.tryParse(item.updatedAt ?? '');
      return updated != null && now.difference(updated).inMinutes < 20;
    }).take(3).toList();
  }

  Future<void> _approve(ShowRequest request) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('¿Enviar al cliente?'),
        content: Text(
            'Se envía la versión ${request.latestVersion} por los canales configurados del proyecto.'),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Volver')),
          FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Aprobar y enviar')),
        ],
      ),
    );
    if (ok != true) return;
    await _act(request, () => _client.approve(request));
  }

  Future<void> _act(ShowRequest request, Future<ShowRequest> Function() action) async {
    setState(() => _busy.add(request.id));
    try {
      await action();
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _busy.remove(request.id));
      await _load();
    }
  }

  Future<void> _openSheet(ShowAudienceOption audience) async {
    final sessionId = widget.sessionId;
    if (sessionId == null) return;
    final composerText = widget.composerController.text.trim();
    final created = await showModalBottomSheet<ShowRequest>(
      context: context,
      isScrollControlled: true,
      backgroundColor: const Color(0xFF111B21),
      builder: (context) => ShowRequestSheet(
        audience: audience,
        sessionId: sessionId,
        client: _client,
        initialNote: composerText,
      ),
    );
    if (created == null || !mounted) return;
    if (composerText.isNotEmpty &&
        widget.composerController.text.trim() == composerText) {
      widget.composerController.clear();
    }
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    if (widget.sessionId == null) return const SizedBox.shrink();
    final visible = _visible;
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 4, 12, 6),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 920),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              for (final item in visible)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: _ShowRequestCard(
                    key: ValueKey<String>('show-card-${item.id}'),
                    request: item,
                    busy: _busy.contains(item.id),
                    onApprove: () => _approve(item),
                    onRetry: () => _act(item, () => _client.retry(item)),
                  ),
                ),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: 6),
                  child: Text(_error!,
                      style: const TextStyle(color: Color(0xFFFFB4A8), fontSize: 12)),
                ),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: <Widget>[
                  for (final audience in showAudienceOptions)
                    ActionChip(
                      key: ValueKey<String>('show-audience-${audience.id}'),
                      avatar: const Icon(Icons.visibility_outlined, size: 16, color: _accent),
                      label: Text(audience.label),
                      labelStyle: const TextStyle(color: Colors.white, fontSize: 13),
                      backgroundColor: const Color(0xFF1F2C34),
                      side: const BorderSide(color: _borderColor),
                      visualDensity: VisualDensity.compact,
                      onPressed: () => _openSheet(audience),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class ShowRequestSheet extends StatefulWidget {
  const ShowRequestSheet({
    super.key,
    required this.audience,
    required this.sessionId,
    required this.client,
    this.initialNote = '',
  });

  final ShowAudienceOption audience;
  final String sessionId;
  final ShowRequestClient client;
  final String initialNote;

  @override
  State<ShowRequestSheet> createState() => _ShowRequestSheetState();
}

class _ShowRequestSheetState extends State<ShowRequestSheet> {
  final Set<String> _selected = <String>{};
  late final TextEditingController _note =
      TextEditingController(text: widget.initialNote);
  Future<Map<String, dynamic>>? _channels;
  bool _sending = false;
  String? _error;

  bool get _forClient => widget.audience.id != 'me';

  @override
  void initState() {
    super.initState();
    _channels = widget.client.options(widget.sessionId);
  }

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    setState(() {
      _sending = true;
      _error = null;
    });
    try {
      final forms = showFormsFor(widget.audience.id)
          .where((form) => _selected.contains(form.id))
          .map((form) => form.id)
          .toList();
      final created = await widget.client.create(
        sessionId: widget.sessionId,
        audience: widget.audience.id,
        forms: forms,
        note: _note.text.trim(),
      );
      if (mounted) Navigator.pop(context, created);
    } catch (error) {
      if (mounted) {
        setState(() {
          _sending = false;
          _error = error.toString();
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final forms = showFormsFor(widget.audience.id);
    return Padding(
      padding: EdgeInsets.only(
          bottom: MediaQuery.viewInsetsOf(context).bottom),
      child: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 12),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Text(widget.audience.label,
                  style: const TextStyle(
                      color: Colors.white,
                      fontSize: 18,
                      fontWeight: FontWeight.w700)),
              const SizedBox(height: 2),
              Text(widget.audience.hint,
                  style: const TextStyle(color: _muted, fontSize: 13)),
              const SizedBox(height: 14),
              const Text('¿Cómo?',
                  style: TextStyle(color: Color(0xFF939BAD), fontSize: 12)),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  for (final form in forms)
                    FilterChip(
                      key: ValueKey<String>('show-form-${form.id}'),
                      label: Text(form.label),
                      tooltip: form.onlyCustomProjects
                          ? '${form.hint} · sólo proyectos a medida'
                          : form.hint,
                      selected: _selected.contains(form.id),
                      onSelected: (on) => setState(() =>
                          on ? _selected.add(form.id) : _selected.remove(form.id)),
                    ),
                ],
              ),
              if (_selected.isNotEmpty) ...<Widget>[
                const SizedBox(height: 8),
                for (final form in forms.where((f) => _selected.contains(f.id)))
                  Text(
                    '${form.label}: ${form.hint}${form.onlyCustomProjects ? ' · sólo proyectos a medida' : ''}',
                    style: const TextStyle(color: _muted, fontSize: 12),
                  ),
              ],
              const SizedBox(height: 12),
              TextField(
                key: const ValueKey<String>('show-note'),
                controller: _note,
                minLines: 1,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: '¿Qué mostrar? (opcional)',
                  hintText: 'Si lo dejás vacío, lo último del chat',
                ),
              ),
              if (_forClient) ...<Widget>[
                const SizedBox(height: 12),
                FutureBuilder<Map<String, dynamic>>(
                  future: _channels,
                  builder: (context, snapshot) {
                    if (snapshot.connectionState != ConnectionState.done) {
                      return const Text('Consultando canales del cliente…',
                          style: TextStyle(color: _muted, fontSize: 12));
                    }
                    final channels = snapshot.data?['channels'] as Map<String, dynamic>?;
                    final client = channels?['client'] as Map<String, dynamic>?;
                    final emails = (client?['email'] as List?)?.cast<String>() ?? const <String>[];
                    final group = client?['whatsappGroup'] == true;
                    final parts = <String>[
                      if (emails.isNotEmpty) 'correo a ${emails.join(', ')}',
                      if (group) 'grupo de WhatsApp del proyecto',
                    ];
                    return Text(
                      parts.isEmpty
                          ? 'Al cliente: todavía no hay canales configurados. Igual te lo muestro a vos.'
                          : 'Al cliente, cuando apruebes: ${parts.join(' y ')}.',
                      key: const ValueKey<String>('show-channels'),
                      style: const TextStyle(color: _muted, fontSize: 12),
                    );
                  },
                ),
              ],
              if (_error != null) ...<Widget>[
                const SizedBox(height: 8),
                Text(_error!, style: const TextStyle(color: Color(0xFFFFB4A8))),
              ],
              const SizedBox(height: 14),
              FilledButton(
                key: const ValueKey<String>('show-submit'),
                onPressed: _selected.isEmpty || _sending ? null : _submit,
                child: Text(_sending ? 'Pidiendo…' : 'Pedir'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ShowRequestCard extends StatelessWidget {
  const _ShowRequestCard({
    super.key,
    required this.request,
    required this.busy,
    required this.onApprove,
    required this.onRetry,
  });

  final ShowRequest request;
  final bool busy;
  final VoidCallback onApprove;
  final VoidCallback onRetry;

  String _deliveries(List<Map<String, dynamic>> items) {
    const names = <String, String>{
      'email': 'correo',
      'whatsapp_group': 'WhatsApp',
      'whatsapp_bruno': 'WhatsApp',
      'chat': 'chat',
      'files': 'archivos',
    };
    return items.map((d) {
      final mark = switch (d['status']) {
        'sent' => '✓',
        'skipped' => '—',
        _ => '✗',
      };
      return '${names[d['channel']] ?? d['channel']} $mark';
    }).join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    final title = '${request.audienceLabel} · ${request.formLabels.join(', ')}';
    final String state;
    switch (request.status) {
      case 'working':
        state = 'Preparando…';
      case 'awaiting_approval':
        state = 'Versión ${request.latestVersion} lista para aprobar';
      case 'sending':
        state = 'Enviando al cliente…';
      case 'sent':
        state = 'Enviado al cliente: ${_deliveries(request.clientDelivery)}';
      case 'delivered':
        state = 'Te lo mandé: ${_deliveries(request.brunoDelivery)}';
      case 'send_failed':
        final failed = request.clientDelivery.isNotEmpty
            ? request.clientDelivery
            : request.brunoDelivery;
        state = 'No se pudo enviar: ${failed.map((d) => d['detail']).where((d) => (d ?? '').toString().isNotEmpty).join('; ')}';
      default:
        state = request.status;
    }
    return DecoratedBox(
      decoration: BoxDecoration(
        color: _cardColor,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
            color: request.needsApproval ? _accent : _borderColor),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(children: <Widget>[
              const Icon(Icons.visibility_outlined, size: 16, color: _accent),
              const SizedBox(width: 8),
              Expanded(
                child: Text(title,
                    style: const TextStyle(
                        color: Colors.white, fontWeight: FontWeight.w700)),
              ),
              if (request.status == 'working' || busy)
                const SizedBox(
                    width: 14,
                    height: 14,
                    child: CircularProgressIndicator(strokeWidth: 2)),
            ]),
            const SizedBox(height: 4),
            Text(state, style: const TextStyle(color: _muted, fontSize: 12)),
            if (request.latestSummary.isNotEmpty &&
                request.status != 'working') ...<Widget>[
              const SizedBox(height: 6),
              Text(request.latestSummary,
                  maxLines: 4,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: Colors.white, fontSize: 13)),
            ],
            if (request.needsApproval) ...<Widget>[
              const SizedBox(height: 8),
              Row(children: <Widget>[
                FilledButton(
                  key: ValueKey<String>('show-approve-${request.id}'),
                  onPressed: busy ? null : onApprove,
                  child: const Text('Aprobar'),
                ),
                const SizedBox(width: 10),
                const Expanded(
                  child: Text('Si pedís cambios, llega otra versión para aprobar.',
                      style: TextStyle(color: Color(0xFF939BAD), fontSize: 11)),
                ),
              ]),
            ],
            if (request.status == 'send_failed' && request.audience != 'me') ...<Widget>[
              const SizedBox(height: 6),
              TextButton(
                onPressed: busy ? null : onRetry,
                child: const Text('Volver a dejar para aprobar'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
