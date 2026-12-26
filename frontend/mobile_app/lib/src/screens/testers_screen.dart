import 'dart:async';

import 'package:flutter/material.dart';

import '../services/testers_client.dart';

const _card = Color(0xFF1B1D21);
const _border = Color(0xFF2B2E35);
const _muted = Color(0xFFA3ABBD);
const _teal = Color(0xFF55D6BE);
const _amber = Color(0xFFFFC857);
const _red = Color(0xFFFF8A80);

/// Who tests the new Android apps, and who already got each notice.
class TestersScreen extends StatefulWidget {
  const TestersScreen(
      {super.key,
      required this.connect,
      this.refreshEvery = const Duration(seconds: 15)});

  /// Finds the machine where the testers live.
  final Future<TestersClient> Function() connect;
  final Duration refreshEvery;

  @override
  State<TestersScreen> createState() => _TestersScreenState();
}

class _TestersScreenState extends State<TestersScreen> {
  TestersClient? _client;
  TestersState? _state;
  String? _error;
  bool _busy = false;
  int _version = 0;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
    _timer = Timer.periodic(widget.refreshEvery, (_) {
      if (!_busy && _state != null) unawaited(_load(quiet: true));
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _client?.close();
    super.dispose();
  }

  Future<void> _load({bool quiet = false}) async {
    final version = ++_version;
    if (!quiet && _state == null) setState(() => _error = null);
    try {
      final client = _client ??= await widget.connect();
      final state = await client.load();
      // An answer older than the last change does not undo it on screen.
      if (!mounted || version != _version) return;
      setState(() {
        _state = state;
        _error = null;
      });
    } catch (error) {
      if (!mounted || version != _version) return;
      setState(() => _error = _words(error));
    }
  }

  String _words(Object error) => error is TestersError
      ? error.message
      : 'No pude abrir los testers. Probá de nuevo.';

  /// Null if it went through; the reason if it did not.
  Future<String?> _do(Future<TestersState> Function(TestersClient) work) async {
    if (_busy) return 'Esperá que termine lo anterior.';
    setState(() => _busy = true);
    _version++;
    try {
      final state = await work(_client!);
      if (mounted) setState(() => _state = state);
      return null;
    } catch (error) {
      return _words(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _doAndSay(
      Future<TestersState> Function(TestersClient) work, String done) async {
    final failed = await _do(work);
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(failed ?? done)));
  }

  Future<bool> _confirm(String title, String text, String yes,
          {bool danger = false}) async =>
      await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(title),
          content: Text(text),
          actions: <Widget>[
            TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('Cancelar')),
            FilledButton(
              key: const Key('testers-confirm'),
              style: danger
                  ? FilledButton.styleFrom(
                      backgroundColor: _red, foregroundColor: Colors.black)
                  : null,
              onPressed: () => Navigator.pop(context, true),
              child: Text(yes),
            ),
          ],
        ),
      ) ??
      false;

  Future<void> _setEveryone(bool everyone) async {
    final state = _state!;
    if (state.everyone == everyone) return;
    if (everyone) {
      final n = state.testers
          .where((t) => !t.paused && t.phone != null && !t.missingInGoogle)
          .length;
      if (!await _confirm(
          '¿Avisar a todos?',
          'Desde ahora, cada app nueva le llega sola a ${n == 1 ? 'la única persona lista' : 'las $n personas listas'}. '
              'Ahora no se manda nada.',
          'Pasar a Todos')) {
        return;
      }
    }
    await _doAndSay((c) => c.setEveryone(everyone),
        everyone ? 'Listo: desde ahora, a todos.' : 'Listo: sólo a vos.');
  }

  Future<void> _sendMissing(TesterApp app) async {
    final ready = app.missing.where((m) => m.why == 'listo').toList();
    final names = ready.length <= 4
        ? ready.map((m) => m.name).join(', ')
        : '${ready.take(3).map((m) => m.name).join(', ')} y ${ready.length - 3} más';
    if (await _confirm('¿Mandar ${app.name}?',
        'Le llega por WhatsApp a $names, de a uno.', 'Mandar')) {
      await _doAndSay(
          (c) => c.sendMissing(app.package), 'Van saliendo de a uno.');
    }
  }

  Future<void> _openForm([Tester? tester]) => showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        useSafeArea: true,
        showDragHandle: true,
        builder: (context) => _TesterForm(
          tester: tester,
          save: (body) => _do(
              (c) => tester == null ? c.add(body) : c.edit(tester.id, body)),
          remove: tester == null || tester.owner
              ? null
              : () async {
                  if (!await _confirm(
                      '¿Quitar a ${tester.label}?',
                      'Deja de recibir avisos. En Google Play sigue en la lista.',
                      'Quitar',
                      danger: true)) {
                    return 'cancelled';
                  }
                  return _do((c) => c.remove(tester.id));
                },
        ),
      );

  @override
  Widget build(BuildContext context) {
    final state = _state;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Testers',
            style: TextStyle(fontWeight: FontWeight.w700)),
        bottom: _busy
            ? const PreferredSize(
                preferredSize: Size.fromHeight(3),
                child: LinearProgressIndicator(minHeight: 3))
            : null,
      ),
      floatingActionButton: state == null
          ? null
          : FloatingActionButton.extended(
              key: const Key('testers-add'),
              onPressed: _busy ? null : () => _openForm(),
              icon: const Icon(Icons.person_add_alt_1_rounded),
              label: const Text('Agregar'),
            ),
      body: SafeArea(
        child: state == null
            ? Center(
                child: _error == null
                    ? const CircularProgressIndicator()
                    : Padding(
                        padding: const EdgeInsets.all(32),
                        child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: <Widget>[
                              Text(_error!, textAlign: TextAlign.center),
                              const SizedBox(height: 16),
                              FilledButton(
                                  onPressed: _load,
                                  child: const Text('Reintentar')),
                            ]),
                      ))
            : RefreshIndicator(onRefresh: _load, child: _list(state)),
      ),
    );
  }

  Widget _list(TestersState state) {
    final fresh = state.apps.where((a) => a.state != 'anterior').toList();
    final old =
        state.apps.where((a) => a.state == 'anterior').map((a) => a.name);
    final withPhone = state.testers.where((t) => t.phone != null).length;
    final stopped = state.serviceAt == null ||
        DateTime.now().toUtc().difference(state.serviceAt!) >
            const Duration(minutes: 6);
    final trouble = <String>[
      if (_error != null) _error!,
      if (stopped) 'El aviso automático está detenido.',
      if (!stopped && state.whatsapp != null && state.whatsapp != 'conectado')
        state.whatsapp!,
      if (state.problem != null) state.problem!,
    ];
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 96),
      children: <Widget>[
        const _Title('Cuando sale una app nueva, avisar a'),
        SegmentedButton<bool>(
          key: const Key('testers-mode'),
          showSelectedIcon: false,
          expandedInsets: EdgeInsets.zero,
          segments: const <ButtonSegment<bool>>[
            ButtonSegment(value: false, label: Text('Sólo Bruno')),
            ButtonSegment(value: true, label: Text('Todos')),
          ],
          selected: <bool>{state.everyone},
          onSelectionChanged: _busy ? null : (s) => _setEveryone(s.first),
        ),
        for (final t in trouble)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  const Icon(Icons.warning_amber_rounded,
                      color: _amber, size: 20),
                  const SizedBox(width: 8),
                  Expanded(
                      child: Text(t, style: const TextStyle(color: _amber))),
                ]),
          ),
        const SizedBox(height: 24),
        const _Title('Apps nuevas'),
        for (final app in fresh)
          _AppCard(
            app: app,
            everyone: state.everyone,
            onSend: _busy ? null : () => _sendMissing(app),
            onRetry: _busy
                ? null
                : (d) => _doAndSay((c) => c.retry(d.id), 'Lo mando de nuevo.'),
          ),
        if (old.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text('Sin aviso, porque ya estaban: ${old.join(', ')}.',
                style: const TextStyle(color: _muted, fontSize: 14)),
          ),
        const SizedBox(height: 24),
        _Title('Personas',
            trailing: '$withPhone de ${state.testers.length} con celular'),
        Card(
          margin: EdgeInsets.zero,
          color: _card,
          shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(16),
              side: const BorderSide(color: _border)),
          clipBehavior: Clip.antiAlias,
          child: Column(children: <Widget>[
            for (final (i, t) in state.testers.indexed) ...<Widget>[
              if (i > 0) const Divider(height: 1, color: _border),
              _PersonTile(tester: t, onTap: _busy ? null : () => _openForm(t)),
            ],
          ]),
        ),
      ],
    );
  }
}

class _Title extends StatelessWidget {
  const _Title(this.text, {this.trailing});

  final String text;
  final String? trailing;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: Wrap(
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.end,
          spacing: 12,
          children: <Widget>[
            Text(text,
                style:
                    const TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
            if (trailing != null)
              Text(trailing!,
                  style: const TextStyle(color: _muted, fontSize: 14)),
          ],
        ),
      );
}

class _PersonTile extends StatelessWidget {
  const _PersonTile({required this.tester, required this.onTap});

  final Tester tester;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final t = tester;
    final warnings = <String>[
      if (t.phone == null) 'Falta el celular',
      if (t.missingInGoogle) 'Falta sumarlo en Google Play',
      if (t.paused) 'En pausa',
    ];
    return ListTile(
      key: ValueKey('tester-${t.id}'),
      onTap: onTap,
      title: Text(t.owner ? '${t.label} (vos)' : t.label,
          maxLines: 1, overflow: TextOverflow.ellipsis),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          if (t.phone != null)
            Text(t.phone!, style: const TextStyle(color: _muted)),
          if (warnings.isNotEmpty)
            Text(warnings.join(' · '),
                style: TextStyle(
                    color: t.paused && warnings.length == 1 ? _muted : _amber)),
        ],
      ),
      trailing: Icon(
          t.phone == null ? Icons.add_call : Icons.chevron_right_rounded,
          color: t.phone == null ? _teal : _muted,
          semanticLabel: t.phone == null ? 'Cargar celular' : 'Editar'),
    );
  }
}

class _AppCard extends StatelessWidget {
  const _AppCard(
      {required this.app,
      required this.everyone,
      required this.onSend,
      required this.onRetry});

  final TesterApp app;
  final bool everyone;
  final VoidCallback? onSend;
  final void Function(TesterDelivery)? onRetry;

  static String when(DateTime? at) {
    if (at == null) return '';
    String two(int n) => n.toString().padLeft(2, '0');
    final now = DateTime.now();
    final today =
        at.year == now.year && at.month == now.month && at.day == now.day;
    return ' ${today ? '' : '${at.day}/${at.month} '}${two(at.hour)}:${two(at.minute)}';
  }

  static (String, Color) said(TesterDelivery d) => switch (d.status) {
        'entregado' => ('Le llegó${when(d.at)}', _teal),
        'enviado' => ('Enviado${when(d.at)}', _teal),
        'fallido' => (
            switch (d.error) {
              'no_whatsapp' => 'Falló: ese celular no tiene WhatsApp',
              'changed' => 'Falló: cambió el celular mientras salía',
              _ => 'Falló: WhatsApp no lo aceptó',
            },
            _red
          ),
        'incierto' => ('No sé si le llegó', _amber),
        _ => ('En la cola', _muted),
      };

  @override
  Widget build(BuildContext context) {
    final waitingFor = app.missing.where((m) => m.why == 'listo').toList();
    final ready = waitingFor.length;
    const reasons = <String, String>{
      'sin_celular': 'sin celular',
      'falta_google': 'falta en Google Play',
      'pausado': 'en pausa',
    };
    final counts = <String, int>{};
    for (final m in app.missing) {
      final r = reasons[m.why];
      if (r != null) counts[r] = (counts[r] ?? 0) + 1;
    }
    final waiting = switch (app.play) {
      null => 'Esperando que salga en Google Play.',
      'publicada' =>
        'Ya salió. Se avisa en unas 2 horas, cuando el enlace funcione.',
      'en revisión' => 'Google la está revisando.',
      'RECHAZADA' => 'Google la rechazó.',
      final p => p.endsWith('.') ? p : '$p.',
    };
    return Card(
      key: ValueKey('tester-app-${app.package}'),
      margin: const EdgeInsets.only(bottom: 10),
      color: _card,
      shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: const BorderSide(color: _border)),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(app.name,
                style:
                    const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
            if (app.state == 'espera')
              Text(waiting[0].toUpperCase() + waiting.substring(1),
                  style: const TextStyle(color: _muted)),
            for (final d in app.deliveries)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Row(children: <Widget>[
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Text(d.name),
                        Text(said(d).$1,
                            style: TextStyle(color: said(d).$2, fontSize: 14)),
                      ],
                    ),
                  ),
                  if (d.canRetry)
                    TextButton(
                      key: ValueKey('tester-retry-${d.id}'),
                      onPressed: onRetry == null ? null : () => onRetry!(d),
                      child: const Text('Reintentar'),
                    ),
                ]),
              ),
            if (everyone && counts.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: Text(
                    'No les llegó: ${counts.entries.map((e) => '${e.value} ${e.key}').join(', ')}.',
                    style: const TextStyle(color: _muted, fontSize: 14)),
              ),
            if (ready > 0)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: FilledButton.tonal(
                  key: ValueKey('tester-send-${app.package}'),
                  onPressed: onSend,
                  child: Text(ready == 1
                      ? 'Mandar a ${waitingFor.single.name}'
                      : 'Mandar a los $ready que faltan'),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _TesterForm extends StatefulWidget {
  const _TesterForm({required this.tester, required this.save, this.remove});

  final Tester? tester;
  final Future<String?> Function(Map<String, Object?>) save;
  final Future<String?> Function()? remove;

  @override
  State<_TesterForm> createState() => _TesterFormState();
}

class _TesterFormState extends State<_TesterForm> {
  late final _name = TextEditingController(text: widget.tester?.name);
  late final _phone = TextEditingController(text: widget.tester?.phone);
  late final _email = TextEditingController(text: widget.tester?.email);
  late bool _paused = widget.tester?.paused ?? false;
  String? _error;
  bool _saving = false;

  @override
  void dispose() {
    _name.dispose();
    _phone.dispose();
    _email.dispose();
    super.dispose();
  }

  Future<void> _run(Future<String?> Function() work) async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    final failed = await work();
    if (!mounted) return;
    if (failed == null) {
      Navigator.of(context).pop();
      return;
    }
    setState(() {
      _saving = false;
      _error = failed == 'cancelled' ? null : failed;
    });
  }

  Future<String?> _save() {
    final t = widget.tester;
    return widget.save(<String, Object?>{
      if (t == null || _name.text != t.name) 'name': _name.text,
      if (t == null || _email.text != t.email) 'email': _email.text,
      if (t == null || _phone.text != (t.phone ?? '')) 'phone': _phone.text,
      if (t != null && _paused != t.paused) 'paused': _paused,
    });
  }

  @override
  Widget build(BuildContext context) {
    final t = widget.tester;
    final owner = t?.owner ?? false;
    return Padding(
      padding: EdgeInsets.fromLTRB(
          20, 0, 20, 20 + MediaQuery.viewInsetsOf(context).bottom),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(t == null ? 'Agregar tester' : t.label,
                style:
                    const TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
            const SizedBox(height: 16),
            TextField(
              key: const Key('tester-name'),
              controller: _name,
              textCapitalization: TextCapitalization.words,
              textInputAction: TextInputAction.next,
              decoration: const InputDecoration(labelText: 'Nombre'),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const Key('tester-phone'),
              controller: _phone,
              enabled: !owner,
              autofocus: t != null && t.phone == null && !owner,
              keyboardType: TextInputType.phone,
              textInputAction: TextInputAction.next,
              decoration: const InputDecoration(
                  labelText: 'Celular', hintText: '11 1234-5678'),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const Key('tester-email'),
              controller: _email,
              autocorrect: false,
              keyboardType: TextInputType.emailAddress,
              textInputAction: TextInputAction.done,
              decoration: const InputDecoration(labelText: 'Correo de Google'),
            ),
            if (t?.missingInGoogle ?? false)
              const Padding(
                padding: EdgeInsets.only(top: 12),
                child: Text(
                    'Este correo no está en la lista de Google Play: el enlace no le va a funcionar hasta sumarlo.',
                    style: TextStyle(color: _amber)),
              ),
            if (t != null && !owner)
              SwitchListTile(
                key: const Key('tester-paused'),
                contentPadding: EdgeInsets.zero,
                title: const Text('En pausa'),
                subtitle: Text(_paused
                    ? 'No le llegan avisos'
                    : 'Activalo para dejar de avisarle'),
                value: _paused,
                onChanged: _saving ? null : (v) => setState(() => _paused = v),
              ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Semantics(
                    liveRegion: true,
                    child: Text(_error!, style: const TextStyle(color: _red))),
              ),
            const SizedBox(height: 16),
            FilledButton(
              key: const Key('tester-save'),
              onPressed: _saving ? null : () => _run(_save),
              child: Text(_saving ? 'Guardando…' : 'Guardar'),
            ),
            if (widget.remove != null)
              TextButton(
                key: const Key('tester-remove'),
                style: TextButton.styleFrom(foregroundColor: _red),
                onPressed: _saving ? null : () => _run(widget.remove!),
                child: const Text('Quitar de la lista'),
              ),
          ],
        ),
      ),
    );
  }
}
