import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

/// Why something did not go through, in words for Bruno.
class TestersError implements Exception {
  const TestersError(this.message);
  final String message;
  @override
  String toString() => message;
}

class Tester {
  Tester.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        name = j['name'] as String? ?? '',
        email = j['email'] as String? ?? '',
        phone = j['phone'] as String?,
        paused = j['paused'] == true,
        owner = j['owner'] == true,
        missingInGoogle = j['in_google'] == false;

  final String id, name, email;
  final String? phone;
  final bool paused, owner;

  /// Not in the Google Play list: the link will not work for them.
  final bool missingInGoogle;

  String get label => name.isEmpty ? email : name;
}

class TesterDelivery {
  TesterDelivery.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        name = j['name'] as String? ?? '',
        status = j['status'] as String? ?? '',
        error = j['error'] as String?,
        at = DateTime.tryParse(j['at'] as String? ?? '')?.toLocal();

  final String id, name, status;
  final String? error;
  final DateTime? at;

  bool get canRetry => status == 'fallido' || status == 'incierto';
}

class TesterApp {
  TesterApp.fromJson(Map<String, dynamic> j)
      : package = j['package'] as String,
        name = j['name'] as String? ?? '',
        state = j['state'] as String? ?? '',
        play = j['play'] as String?,
        deliveries = <TesterDelivery>[
          for (final d in j['deliveries'] as List<dynamic>? ?? const [])
            TesterDelivery.fromJson(d as Map<String, dynamic>)
        ],
        missing = <({String name, String why})>[
          for (final m in j['missing'] as List<dynamic>? ?? const [])
            (name: '${(m as Map)['name']}', why: '${m['why']}')
        ];

  final String package, name, state;
  final String? play;
  final List<TesterDelivery> deliveries;
  final List<({String name, String why})> missing;
}

class TestersState {
  TestersState.fromJson(Map<String, dynamic> j)
      : everyone = j['mode'] == 'todos',
        whatsapp = j['whatsapp'] as String?,
        problem = j['problem'] as String?,
        serviceAt = DateTime.tryParse(j['service_at'] as String? ?? ''),
        testers = <Tester>[
          for (final t in j['testers'] as List<dynamic>? ?? const [])
            Tester.fromJson(t as Map<String, dynamic>)
        ],
        apps = <TesterApp>[
          for (final a in j['apps'] as List<dynamic>? ?? const [])
            TesterApp.fromJson(a as Map<String, dynamic>)
        ];

  final bool everyone;
  final String? whatsapp, problem;
  final DateTime? serviceAt;
  final List<Tester> testers;
  final List<TesterApp> apps;
}

/// The testers live in one machine (the home of Equipo, the Mac).
class TestersClient {
  TestersClient({required this.baseUrl, http.Client? client})
      : _client = client ?? http.Client();

  final String baseUrl;
  final http.Client _client;

  Future<TestersState> load() => _call('GET', '');
  Future<TestersState> add(Map<String, Object?> body) =>
      _call('POST', '', body);
  Future<TestersState> edit(String id, Map<String, Object?> body) =>
      _call('PATCH', '/$id', body);
  Future<TestersState> remove(String id) => _call('DELETE', '/$id');
  Future<TestersState> setEveryone(bool everyone) =>
      _call('POST', '/mode', {'mode': everyone ? 'todos' : 'bruno'});
  Future<TestersState> sendMissing(String package) =>
      _call('POST', '/apps/$package/send', const {});
  Future<TestersState> retry(String deliveryId) =>
      _call('POST', '/deliveries/$deliveryId/retry');

  Future<TestersState> _call(String method, String path,
      [Map<String, Object?>? body]) async {
    final request = http.Request(method, Uri.parse('$baseUrl/testers$path'));
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    final http.Response response;
    try {
      response = await http.Response.fromStream(
              await _client.send(request).timeout(const Duration(seconds: 45)))
          .timeout(const Duration(seconds: 45));
    } catch (_) {
      throw const TestersError(
          'No hay conexión con la Mac. Fijate en la lista si quedó antes de repetirlo.');
    }
    Object? decoded;
    try {
      decoded = jsonDecode(utf8.decode(response.bodyBytes));
    } catch (_) {/* Said below. */}
    if (response.statusCode == 200 && decoded is Map<String, dynamic>) {
      return TestersState.fromJson(decoded);
    }
    final detail = decoded is Map ? decoded['detail'] : null;
    if (detail is String && detail != 'Not Found') throw TestersError(detail);
    throw TestersError(response.statusCode == 404
        ? 'El Bridge de la Mac todavía no tiene esta pantalla.'
        : 'No se pudo (${response.statusCode}). Probá de nuevo.');
  }

  void close() => _client.close();
}
