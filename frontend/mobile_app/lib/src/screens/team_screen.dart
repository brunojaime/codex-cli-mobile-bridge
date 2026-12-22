import 'dart:async';

import 'package:flutter/material.dart';

import '../services/team_bridges.dart';
import '../ui/app_theme.dart';

/// Opens Equipo on the machine where it lives and says which one it is.
///
/// If that machine does not answer it says so and lets Bruno pick another one;
/// it never moves by itself, neither away nor back.
class TeamScreen extends StatefulWidget {
  const TeamScreen({
    super.key,
    required this.bridges,
    required this.builder,
    this.checkEvery = const Duration(seconds: 15),
    this.missingAfter = const Duration(seconds: 45),
  });

  final TeamBridges bridges;

  /// The conversation with the team at [place]; [header] goes on top.
  final Widget Function(BuildContext context, TeamPlace place, Widget header)
      builder;

  final Duration checkEvery;

  /// A cut shorter than this is not worth telling.
  final Duration missingAfter;

  @override
  State<TeamScreen> createState() => _TeamScreenState();
}

class _TeamScreenState extends State<TeamScreen> {
  TeamPlace? _place;
  TeamSearch? _missing;
  Timer? _timer;
  bool _checking = false;

  /// The home machine stopped answering while Bruno was here.
  DateTime? _downSince;
  int _misses = 0;
  bool _lost = false;
  List<TeamPlace> _backups = const <TeamPlace>[];

  /// On a backup: the home machine is there again.
  bool _homeIsBack = false;
  bool _stay = false;
  int _backStreak = 0;
  TeamPlace? _home;

  @override
  void initState() {
    super.initState();
    unawaited(_search());
    _timer = Timer.periodic(widget.checkEvery, (_) => unawaited(_check()));
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _search() async {
    setState(() => _missing = null);
    final search = await widget.bridges.find();
    if (!mounted || _place != null) return;
    setState(() {
      _place = search.home;
      _missing = search.home == null ? search : null;
    });
  }

  void _go(TeamPlace place) {
    setState(() {
      _place = place;
      _missing = null;
      _downSince = null;
      _misses = 0;
      _lost = false;
      _homeIsBack = false;
      _stay = false;
      _backStreak = 0;
    });
  }

  Future<void> _check() async {
    final place = _place;
    if (place == null || _checking) return;
    _checking = true;
    try {
      if (place.home) {
        await _checkHome(place);
      } else if (!_stay && !_homeIsBack) {
        await _checkBack(place);
      }
    } finally {
      _checking = false;
    }
  }

  Future<void> _checkHome(TeamPlace place) async {
    final there = await widget.bridges.answers(place.url);
    if (!mounted || _place != place) return;
    if (there) {
      _misses = 0;
      _downSince = null;
      if (_lost) setState(() => _lost = false);
      return;
    }
    final now = DateTime.now();
    _downSince ??= now;
    _misses++;
    // Several misses in a row, not only time: the phone may have been asleep.
    if (_misses < 3 || now.difference(_downSince!) < widget.missingAfter) return;
    final backups = await widget.bridges.backups(homeUrl: place.url);
    if (!mounted || _place != place || _misses == 0) return;
    setState(() {
      _lost = true;
      _backups = backups;
    });
  }

  Future<void> _checkBack(TeamPlace place) async {
    final home = _home ??= await TeamMemory.home();
    if (home == null || home.url == place.url) return;
    final there = await widget.bridges.answers(home.url);
    if (!mounted || _place != place) return;
    _backStreak = there ? _backStreak + 1 : 0;
    if (_backStreak >= 2) setState(() => _homeIsBack = true);
  }

  @override
  Widget build(BuildContext context) {
    final place = _place;
    if (place != null) {
      return KeyedSubtree(
        key: ValueKey('team-at-${place.url}'),
        child: widget.builder(context, place, _header(place)),
      );
    }
    final missing = _missing;
    return Scaffold(
      backgroundColor: AppPalette.background,
      body: SafeArea(
        child: Stack(
          children: <Widget>[
            Align(
              alignment: Alignment.topLeft,
              child: IconButton(
                key: const ValueKey('team-close'),
                onPressed: () => Navigator.of(context).maybePop(),
                icon: const Icon(Icons.close,
                    color: Colors.white70, semanticLabel: 'Salir'),
              ),
            ),
            Center(
              child: SingleChildScrollView(
                padding: const EdgeInsets.all(28),
                child: missing == null ? _searching() : _choose(missing),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _searching() => const Column(
        key: ValueKey('team-searching'),
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          SizedBox(
              width: 28,
              height: 28,
              child: CircularProgressIndicator(strokeWidth: 2.5)),
          SizedBox(height: 18),
          Text('Conectando con Equipo…',
              style: TextStyle(color: Colors.white70, fontSize: 16)),
        ],
      );

  Widget _choose(TeamSearch search) {
    final name = search.homeName;
    final others = search.backups;
    final title = name != null
        ? 'La $name no responde'
        : 'No encuentro la máquina de Equipo';
    final detail = others.isEmpty
        ? 'Tampoco responde ninguna otra. Fijate si el teléfono tiene internet '
            'y Tailscale. No se mandó nada.'
        : '${name != null ? 'Equipo vive ahí. ' : 'No responde o no está '
            'entre tus servidores. '}Podés esperar y reintentar, o seguir en '
            'otra máquina: es una charla aparte. No se mandó nada.';
    return Column(
      key: const ValueKey('team-missing'),
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        const Icon(Icons.cloud_off_outlined, color: Colors.white54, size: 44),
        const SizedBox(height: 16),
        Text(title,
            textAlign: TextAlign.center,
            style: const TextStyle(
                color: Colors.white, fontSize: 22, fontWeight: FontWeight.w700)),
        const SizedBox(height: 10),
        Text(detail,
            textAlign: TextAlign.center,
            style: const TextStyle(
                color: Colors.white70, fontSize: 16, height: 1.4)),
        const SizedBox(height: 24),
        FilledButton.icon(
          key: const ValueKey('team-retry'),
          onPressed: () => unawaited(_search()),
          icon: const Icon(Icons.refresh),
          label: const Text('Reintentar'),
        ),
        for (final other in others) ...<Widget>[
          const SizedBox(height: 10),
          OutlinedButton(
            key: ValueKey('team-use-${other.name}'),
            onPressed: () => _go(other),
            child: Text('Usar la ${other.name}'),
          ),
        ],
      ],
    );
  }

  Widget _header(TeamPlace place) {
    final backup = !place.home;
    final color = backup ? const Color(0xFFF2C14E) : Colors.white54;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.only(top: 6, bottom: 2),
          child: Semantics(
            label: 'Equipo en la ${place.name}${backup ? ', de respaldo' : ''}',
            excludeSemantics: true,
            child: Row(
              key: const ValueKey('team-place'),
              mainAxisAlignment: MainAxisAlignment.center,
              children: <Widget>[
                Icon(Icons.computer, size: 13, color: color),
                const SizedBox(width: 5),
                Text(backup ? '${place.name} · respaldo' : place.name,
                    style: TextStyle(color: color, fontSize: 12.5)),
              ],
            ),
          ),
        ),
        if (_lost && place.home)
          _notice(
            key: const ValueKey('team-lost'),
            text: 'La ${place.name} dejó de responder. Lo que escribas queda acá.',
            actions: <Widget>[
              for (final other in _backups)
                TextButton(
                  key: ValueKey('team-use-${other.name}'),
                  onPressed: () => _go(other),
                  child: Text('Usar la ${other.name}'),
                ),
            ],
          ),
        if (_homeIsBack && _home != null)
          _notice(
            key: const ValueKey('team-back'),
            text: 'La ${_home!.name} volvió.',
            actions: <Widget>[
              TextButton(
                key: const ValueKey('team-stay'),
                onPressed: () => setState(() {
                  _stay = true;
                  _homeIsBack = false;
                }),
                child: const Text('Seguir acá'),
              ),
              TextButton(
                key: const ValueKey('team-return'),
                onPressed: () => _go(_home!),
                child: Text('Pasar a la ${_home!.name}'),
              ),
            ],
          ),
      ],
    );
  }

  Widget _notice(
          {required Key key,
          required String text,
          required List<Widget> actions}) =>
      Container(
        key: key,
        margin: const EdgeInsets.fromLTRB(10, 4, 10, 6),
        padding: const EdgeInsets.fromLTRB(14, 8, 6, 4),
        decoration: BoxDecoration(
          color: const Color(0x22F2C14E),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: const Color(0x66F2C14E)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(text,
                style: const TextStyle(color: Colors.white, fontSize: 14.5)),
            if (actions.isEmpty)
              const SizedBox(height: 4)
            else
              Wrap(alignment: WrapAlignment.end, children: actions),
          ],
        ),
      );
}
