import 'dart:convert';

import 'package:http/http.dart' as http;

/// «Mostrar» (backend: /show-requests). Las opciones de a quién y cómo se
/// resuelven en el front sin esperar al backend; el backend sólo informa los
/// canales disponibles del cliente y recibe el pedido.
class ShowAudienceOption {
  const ShowAudienceOption(this.id, this.label, this.hint);
  final String id;
  final String label;
  final String hint;
}

class ShowFormOption {
  const ShowFormOption(this.id, this.label, this.hint,
      {this.audiences = const <String>{'me', 'both', 'client'},
      this.onlyCustomProjects = false});
  final String id;
  final String label;
  final String hint;
  final Set<String> audiences;
  final bool onlyCustomProjects;
}

const List<ShowAudienceOption> showAudienceOptions = <ShowAudienceOption>[
  ShowAudienceOption('me', 'Mostrame', 'A vos, por WhatsApp y en este chat'),
  ShowAudienceOption(
      'both', 'Mostranos', 'Primero a vos; al cliente cuando apruebes'),
  ShowAudienceOption(
      'client', 'Mostrale', 'Primero a vos; al cliente cuando apruebes'),
];

const List<ShowFormOption> showFormOptions = <ShowFormOption>[
  ShowFormOption('parte', 'Parte', 'Resumen con capturas, GIF y link',
      audiences: <String>{'me'}),
  ShowFormOption('guia', 'Guía', 'Paso a paso con capturas marcadas'),
  ShowFormOption('video', 'Video', 'Grabación del recorrido real'),
  ShowFormOption('tutorial', 'Tutorial', 'En la biblioteca de la app',
      onlyCustomProjects: true),
  ShowFormOption('novedad', 'Novedad', 'Aviso al entrar a la app',
      onlyCustomProjects: true),
  ShowFormOption('probar', 'Probar', 'Link directo a la pantalla'),
  ShowFormOption('recorrido', 'Recorrido', 'Guiado sobre la app real'),
  ShowFormOption('demo', 'Demo', 'Con datos de ejemplo'),
  ShowFormOption('whatsapp', 'WhatsApp', 'Texto corto con GIF o link'),
  ShowFormOption('antes_despues', 'Antes y después', 'Dos capturas lado a lado'),
];

List<ShowFormOption> showFormsFor(String audience) => showFormOptions
    .where((form) => form.audiences.contains(audience))
    .toList(growable: false);

class ShowRequest {
  ShowRequest(this.raw);
  final Map<String, dynamic> raw;

  String get id => raw['id'] as String;
  String get status => raw['status'] as String? ?? '';
  String get audience => raw['audience'] as String? ?? 'me';
  String get audienceLabel => raw['audienceLabel'] as String? ?? '';
  List<String> get formLabels =>
      (raw['formLabels'] as List? ?? const <dynamic>[]).cast<String>();
  bool get needsApproval => raw['needsApproval'] == true;
  String? get updatedAt => raw['updatedAt'] as String?;
  Map<String, dynamic>? get latest => raw['latest'] as Map<String, dynamic>?;
  int? get latestVersion => latest?['version'] as int?;
  String get latestSummary => latest?['summary'] as String? ?? '';
  List<Map<String, dynamic>> get clientDelivery =>
      ((latest?['clientDelivery'] as List?) ?? const <dynamic>[])
          .cast<Map<String, dynamic>>();
  List<Map<String, dynamic>> get brunoDelivery =>
      ((latest?['brunoDelivery'] as List?) ?? const <dynamic>[])
          .cast<Map<String, dynamic>>();
  bool get isOpen => const <String>{
        'working',
        'awaiting_approval',
        'sending',
        'send_failed',
      }.contains(status);
}

class ShowApiException implements Exception {
  ShowApiException(this.statusCode, this.message);
  final int statusCode;
  final String message;
  @override
  String toString() => message;
}

class ShowRequestClient {
  ShowRequestClient({required this.baseUrl, http.Client? client})
      : _client = client ?? http.Client();
  final String baseUrl;
  final http.Client _client;

  Future<dynamic> _request(String method, String path,
      [Map<String, dynamic>? data]) async {
    final uri = Uri.parse(
        '${baseUrl.replaceAll(RegExp(r'/$'), '')}/show-requests$path');
    final request = http.Request(method, uri);
    request.headers['Content-Type'] = 'application/json';
    if (data != null) request.body = jsonEncode(data);
    final response = await http.Response.fromStream(
            await _client.send(request).timeout(const Duration(seconds: 30)))
        .timeout(const Duration(seconds: 30));
    if (response.statusCode < 200 || response.statusCode >= 300) {
      var detail = 'No se pudo completar (${response.statusCode}).';
      try {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        if (body['detail'] is String) detail = body['detail'] as String;
      } catch (_) {/* Conserva el error HTTP. */}
      throw ShowApiException(response.statusCode, detail);
    }
    return jsonDecode(utf8.decode(response.bodyBytes));
  }

  Future<Map<String, dynamic>> options(String sessionId) async =>
      await _request('GET', '/options?session_id=${Uri.encodeComponent(sessionId)}')
          as Map<String, dynamic>;

  Future<List<ShowRequest>> list(String sessionId) async {
    final body = await _request(
            'GET', '?session_id=${Uri.encodeComponent(sessionId)}')
        as Map<String, dynamic>;
    return ((body['items'] as List?) ?? const <dynamic>[])
        .map((item) => ShowRequest(item as Map<String, dynamic>))
        .toList();
  }

  Future<ShowRequest> create({
    required String sessionId,
    required String audience,
    required List<String> forms,
    String note = '',
  }) async =>
      ShowRequest(await _request('POST', '', <String, dynamic>{
        'session_id': sessionId,
        'audience': audience,
        'forms': forms,
        'note': note,
      }) as Map<String, dynamic>);

  Future<ShowRequest> approve(ShowRequest request) async => ShowRequest(
      await _request('POST', '/${Uri.encodeComponent(request.id)}/approve',
          <String, dynamic>{'version': request.latestVersion}) as Map<String, dynamic>);

  Future<ShowRequest> retry(ShowRequest request) async => ShowRequest(
      await _request('POST', '/${Uri.encodeComponent(request.id)}/retry')
          as Map<String, dynamic>);

  void close() => _client.close();
}
