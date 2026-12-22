import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../models/server_profile.dart';

/// Equipo lives on one machine: the Bridge that says so in `GET /voice/team`,
/// whatever server the app is on. The screen, the call, Android Auto and the
/// notices all ask here; nobody picks a Bridge on their own and nobody moves
/// to another machine unless Bruno chooses it.
class TeamPlace {
  const TeamPlace({required this.url, required this.name, required this.home});

  final String url;

  /// «Mac», «Lenovo».
  final String name;

  /// False: a backup machine Bruno picked while the home one was not there.
  final bool home;
}

/// What was found: the home, or who could stand in for it.
class TeamSearch {
  const TeamSearch({this.home, this.homeName, this.backups = const []});

  final TeamPlace? home;

  /// Name of the home machine even when it does not answer (null: this phone
  /// has never seen it).
  final String? homeName;

  /// Other machines with a team of their own that answer right now.
  final List<TeamPlace> backups;
}

/// The home and one backup, kept on the phone for the car, the call and the
/// push isolate (the native side reads the same keys).
class TeamMemory {
  static const homeUrlKey = 'team.home_url';
  static const homeNameKey = 'team.home_name';
  static const backupUrlKey = 'team.backup_url';
  static const backupNameKey = 'team.backup_name';

  /// Before 1.0.0+216 it was any Bridge that answered: never used again.
  static const _oldBridgeKey = 'car.voice_bridge_url';

  static Future<TeamPlace?> home() => _read(homeUrlKey, homeNameKey, home: true);
  static Future<TeamPlace?> backup() =>
      _read(backupUrlKey, backupNameKey, home: false);

  static Future<TeamPlace?> _read(String urlKey, String nameKey,
      {required bool home}) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.reload();
      final url = prefs.getString(urlKey);
      if (url == null || url.isEmpty) return null;
      return TeamPlace(
          url: url, name: prefs.getString(nameKey) ?? 'el equipo', home: home);
    } catch (_) {
      return null;
    }
  }

  static Future<void> save(TeamPlace place) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(place.home ? homeUrlKey : backupUrlKey, place.url);
      await prefs.setString(place.home ? homeNameKey : backupNameKey, place.name);
      if (place.home) await prefs.remove(_oldBridgeKey);
    } catch (_) {/* The next search saves it. */}
  }
}

enum _Said { home, notHome, unreachable }

class TeamBridges {
  TeamBridges({
    required this.servers,
    http.Client Function()? client,
    this.attempts = 3,
    this.gap = const Duration(seconds: 2),
    this.timeout = const Duration(seconds: 4),
  }) : _client = client ?? http.Client.new;

  /// The servers saved in the app.
  final List<ServerProfile> Function() servers;
  final http.Client Function() _client;

  /// A short network cut is not the machine being off: it is asked this many
  /// times before saying it does not answer.
  final int attempts;
  final Duration gap;
  final Duration timeout;

  Timer? _waiting;
  Completer<void>? _wait;
  bool _closed = false;

  /// Whoever was asking left: no more attempts.
  void close() {
    _closed = true;
    _waiting?.cancel();
    if (_wait?.isCompleted == false) _wait!.complete();
  }

  Future<void> _pause() {
    final wait = _wait = Completer<void>();
    _waiting = Timer(gap, () {
      if (!wait.isCompleted) wait.complete();
    });
    return wait.future;
  }

  static String _clean(String url) => url.trim().replaceAll(RegExp(r'/+$'), '');

  Future<Map<String, dynamic>?> _get(
      http.Client client, String url, String path) async {
    final response =
        await client.get(Uri.parse('$url$path')).timeout(timeout);
    if (response.statusCode == 404) return null;
    if (response.statusCode != 200) {
      throw Exception('HTTP ${response.statusCode}');
    }
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }

  /// Looks for the home machine among the saved servers.
  Future<TeamSearch> find() async {
    final saved = <String, String>{
      for (final p in servers()) _clean(p.baseUrl): p.name,
    };
    final remembered = await TeamMemory.home();
    // A server Bruno removed from the app is not used behind his back.
    final known = remembered != null && saved.containsKey(_clean(remembered.url))
        ? remembered
        : null;
    final client = _client();
    try {
      for (var attempt = 0; attempt < attempts; attempt++) {
        if (attempt > 0) await _pause();
        if (_closed) return TeamSearch(homeName: known?.name);
        final (home, missing) = await _ask(client, saved);
        if (home != null) {
          await TeamMemory.save(home);
          return TeamSearch(home: home, homeName: home.name);
        }
        // Everybody answered and none is the home: asking again is the same.
        if (known == null && !missing) break;
      }
      final backups = await _backups(client, saved, except: known?.url);
      return TeamSearch(homeName: known?.name, backups: backups);
    } finally {
      client.close();
    }
  }

  /// Every server at once; the first that says «it is me» wins.
  Future<(TeamPlace?, bool)> _ask(
      http.Client client, Map<String, String> saved) async {
    final found = Completer<TeamPlace?>();
    var missing = false;
    final asking = saved.entries.map((server) async {
      final (said, name) = await _whoIs(client, server.key);
      if (said == _Said.unreachable) missing = true;
      if (said == _Said.home && !found.isCompleted) {
        found.complete(TeamPlace(
            url: server.key, name: name ?? server.value, home: true));
      }
    });
    unawaited(Future.wait(asking).whenComplete(() {
      if (!found.isCompleted) found.complete(null);
    }));
    return (await found.future, missing);
  }

  Future<(_Said, String?)> _whoIs(http.Client client, String url) async {
    try {
      final team = await _get(client, url, '/voice/team');
      // Older Bridges do not know the question: they are not the home.
      return (
        team?['home'] == true ? _Said.home : _Said.notHome,
        team?['label'] as String?
      );
    } catch (_) {
      return (_Said.unreachable, null);
    }
  }

  Future<List<TeamPlace>> _backups(http.Client client, Map<String, String> saved,
      {String? except}) async {
    final places = await Future.wait(saved.entries
        .where((s) => except == null || s.key != _clean(except))
        .map((server) async {
      try {
        final health = await _get(client, server.key, '/health');
        final features = health?['features'];
        final identity = health?['environment_identity'];
        if (features is! Map || features['voice_mode_v1'] != true) return null;
        if (identity is Map && identity['environment'] == 'dev') return null;
        String? label;
        try {
          label = (await _get(client, server.key, '/voice/team'))?['label']
              as String?;
        } catch (_) {/* The name saved in the app will do. */}
        return TeamPlace(
            url: server.key, name: label ?? server.value, home: false);
      } catch (_) {
        return null;
      }
    }));
    return places.whereType<TeamPlace>().toList();
  }

  /// Machines that could stand in right now.
  Future<List<TeamPlace>> backups({required String homeUrl}) async {
    final client = _client();
    try {
      final found = await _backups(
          client,
          <String, String>{
            for (final p in servers()) _clean(p.baseUrl): p.name,
          },
          except: homeUrl);
      if (found.isNotEmpty) await TeamMemory.save(found.first);
      return found;
    } finally {
      client.close();
    }
  }

  /// At app start: the car and the call must know the home before Bruno ever
  /// opens Equipo.
  Future<void> learn() async {
    final search = await find();
    final home = search.home;
    if (home != null) {
      await backups(homeUrl: home.url);
    } else if (search.backups.isNotEmpty) {
      await TeamMemory.save(search.backups.first);
    }
  }

  /// One quick question: is that machine there?
  Future<bool> answers(String url) => teamBridgeAnswers(url,
      client: _client, attempts: 1, timeout: timeout);
}

/// Whether the Bridge at [url] answers, forgiving a short network cut.
Future<bool> teamBridgeAnswers(
  String url, {
  http.Client Function()? client,
  int attempts = 3,
  Duration gap = const Duration(seconds: 2),
  Duration timeout = const Duration(seconds: 4),
}) async {
  final http.Client asking = (client ?? http.Client.new)();
  final uri = Uri.parse('${TeamBridges._clean(url)}/voice/team');
  try {
    for (var attempt = 0; attempt < attempts; attempt++) {
      if (attempt > 0) await Future<void>.delayed(gap);
      try {
        final response = await asking.get(uri).timeout(timeout);
        // 404: an older Bridge, but it is there.
        if (response.statusCode == 200 || response.statusCode == 404) return true;
      } catch (_) {/* Again, unless it was the last one. */}
    }
    return false;
  } finally {
    asking.close();
  }
}

/// «La Mac no responde…» for the places without a screen (call, car).
String teamNotAnswering(String name) =>
    'La $name no responde. No mandé nada: abrí Equipo en el teléfono para '
    'reintentar o elegir otra máquina.';
