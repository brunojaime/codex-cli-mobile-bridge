import '../models/pending_permission.dart';
import '../models/saved_reel.dart';
import '../models/voice_mode.dart';
import '../models/relevo.dart';
import '../models/fleet.dart';
import '../models/run_overview.dart';
import '../models/machine_state.dart';
import 'dart:convert';

import 'package:cross_file/cross_file.dart';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';

import '../models/job_status_response.dart';
import '../models/agent_configuration.dart';
import '../models/agent_profile.dart';
import '../models/chat_message.dart';
import '../models/codex_tooling.dart';
import '../models/dev_pipeline_handoff.dart';
import '../models/domain_factory.dart';
import '../models/feedback_queue_item.dart';
import '../models/installable_app.dart';
import '../models/project_documents.dart';
import '../models/project_factory.dart';
import '../models/project_secrets.dart';
import '../models/prod_update_status.dart';
import '../models/server_capabilities.dart';
import '../models/session_detail.dart';
import '../models/session_file.dart';
import '../models/chat_session_summary.dart';
import '../models/server_health.dart';
import '../models/workspace.dart';

class SynthesizedSpeechClip {
  const SynthesizedSpeechClip({
    required this.audioBytes,
    required this.contentType,
    required this.responseFormat,
  });

  final List<int> audioBytes;
  final String contentType;
  final String responseFormat;
}

class ProjectFactoryUnavailableException implements Exception {
  const ProjectFactoryUnavailableException(this.message);

  final String message;

  @override
  String toString() => message;
}

class OutboxApiException implements Exception {
  OutboxApiException(this.statusCode, this.message);
  final int statusCode;
  final String message;
  @override
  String toString() => message;
}

class VoiceTurnException implements Exception {
  VoiceTurnException(this.statusCode, this.body);

  final int statusCode;
  final String body;

  /// The Bridge heard only silence or noise and sent nothing to the role.
  bool get nothingHeard => statusCode == 422 && body.contains('no_speech');

  @override
  String toString() => 'VoiceTurnException($statusCode): $body';
}

class ApiClient {
  ApiClient({required this.baseUrl, http.Client? client})
      : _client = client ?? http.Client();

  final String baseUrl;
  final http.Client _client;

  /// Following the chats must never wait forever: a Bridge that takes the
  /// connection and goes silent would leave old data until a restart.
  Future<http.Response> _read(Future<http.Response> answer) =>
      answer.timeout(const Duration(seconds: 90),
          onTimeout: () => throw http.ClientException(
              'El servidor no respondió a tiempo.'));

  Uri sessionFileUri(
    String sessionId,
    String path, {
    String? relativeTo,
    bool content = false,
  }) =>
      Uri.parse('$baseUrl/sessions/${Uri.encodeComponent(sessionId)}/files'
              '${content ? '/content' : ''}')
          .replace(queryParameters: {
        'path': path,
        if (relativeTo != null) 'relative_to': relativeTo,
      });

  Future<SessionFile> getSessionFile(
    String sessionId,
    String path, {
    String? relativeTo,
  }) async {
    final response = await _client
        .get(sessionFileUri(sessionId, path, relativeTo: relativeTo))
        .timeout(const Duration(seconds: 30));
    if (response.statusCode != 200) {
      var detail = 'No se pudo abrir el archivo del servidor.';
      try {
        detail = (jsonDecode(response.body) as Map<String, dynamic>)['detail']
                as String? ??
            detail;
      } catch (_) {/* Older servers may return a non-JSON error. */}
      throw Exception(detail);
    }
    return SessionFile.fromJson(
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>);
  }

  Future<Stream<List<int>>> streamSessionFile(
      String sessionId, String path) async {
    final response = await _client
        .send(
          http.Request('GET', sessionFileUri(sessionId, path, content: true)),
        )
        .timeout(const Duration(seconds: 30));
    if (response.statusCode != 200) {
      await response.stream.drain<void>();
      throw Exception('No se pudo descargar el archivo del servidor.');
    }
    return response.stream.timeout(const Duration(seconds: 60));
  }

  Future<Uint8List> downloadSessionFile(String sessionId, String path) async {
    final response = await _client
        .get(sessionFileUri(sessionId, path, content: true))
        .timeout(const Duration(seconds: 60));
    if (response.statusCode != 200) {
      throw Exception('No se pudo descargar el archivo del servidor.');
    }
    return response.bodyBytes;
  }

  Uri sessionStreamUri(String sessionId) {
    final httpUri = Uri.parse(baseUrl);
    final scheme = httpUri.scheme == 'https' ? 'wss' : 'ws';
    return httpUri.replace(
      scheme: scheme,
      path:
          '${httpUri.path.replaceAll(RegExp(r'/$'), '')}/ws/sessions/$sessionId',
    );
  }

  Uri runsStreamUri() {
    final httpUri = Uri.parse(baseUrl);
    final scheme = httpUri.scheme == 'https' ? 'wss' : 'ws';
    return httpUri.replace(
      scheme: scheme,
      path: '${httpUri.path.replaceAll(RegExp(r'/$'), '')}/ws/runs',
    );
  }

  Future<List<RelevoDestination>> getRelevoDestinations() async {
    final response = await _client.get(Uri.parse('$baseUrl/relevo/destinations'));
    if (response.statusCode != 200) {
      throw Exception('No pude leer los equipos: ${response.body}');
    }
    final body = jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    return (body['destinations'] as List<dynamic>)
        .map((e) => RelevoDestination.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// Inicia el relevo de todo el sistema. Si ya hay uno en curso devuelve ese.
  Future<RelevoRun> startRelevo(String destination) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/relevo/runs'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, String>{'destination': destination}),
    );
    if (response.statusCode != 202) {
      throw Exception('No pude iniciar el relevo: ${response.body}');
    }
    return RelevoRun.fromJson(jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>);
  }

  Future<RelevoRun> getLatestRelevo() async {
    final response = await _client.get(Uri.parse('$baseUrl/relevo/runs/latest'));
    if (response.statusCode != 200) {
      throw Exception('No pude leer el relevo: ${response.body}');
    }
    return RelevoRun.fromJson(jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>);
  }

  Future<RunsOverview> getRunsOverview() async {
    final response = await _client.get(Uri.parse('$baseUrl/runs/overview'));
    if (response.statusCode != 200) {
      throw Exception('Failed to load runs: ${response.body}');
    }
    return RunsOverview.fromJson(
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>);
  }

  /// State of the computer this Bridge runs on. Null: an older Bridge.
  Future<MachineState?> getMachineState({bool detail = false}) async {
    final response = await _client
        .get(Uri.parse('$baseUrl/machine/${detail ? 'detail' : 'status'}'));
    if (response.statusCode == 404) return null;
    if (response.statusCode != 200) {
      throw Exception('Failed to load machine: ${response.statusCode}');
    }
    return MachineState.fromJson(
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>);
  }

  /// The cleaning in progress or the last one. Null: never cleaned.
  Future<MachineClean?> getMachineClean() async {
    final response = await _client.get(Uri.parse('$baseUrl/machine/clean'));
    if (response.statusCode != 200) {
      throw Exception('Failed to load cleaning: ${response.statusCode}');
    }
    return MachineClean.fromJson(jsonDecode(utf8.decode(response.bodyBytes)));
  }

  /// Starts cleaning. The Bridge decides what is safe to delete.
  Future<MachineClean?> startMachineClean() async {
    final response = await _client.post(Uri.parse('$baseUrl/machine/clean'));
    if (response.statusCode != 202) {
      throw Exception('Failed to start cleaning: ${response.statusCode}');
    }
    return MachineClean.fromJson(jsonDecode(utf8.decode(response.bodyBytes)));
  }

  /// Answers a permission, question or plan. False when it is no longer
  /// waiting (already answered elsewhere or the run ended).
  Future<bool> respondInteraction(
    String jobId,
    String requestId,
    InteractionDecision decision,
  ) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/jobs/$jobId/interactions/$requestId'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(decision.toJson()),
    );
    if (response.statusCode == 200) return true;
    if (response.statusCode == 409 || response.statusCode == 404) return false;
    throw Exception('Failed to answer: ${response.body}');
  }

  Future<Map<String, dynamic>> getSessionPermissions(String sessionId) async {
    final response = await _client
        .get(Uri.parse('$baseUrl/sessions/$sessionId/permissions'));
    if (response.statusCode != 200) {
      throw Exception('Failed to load permissions: ${response.body}');
    }
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }

  /// Saves the Claude permission mode for this chat's project (`null` goes
  /// back to the server default) and returns the updated permissions.
  Future<Map<String, dynamic>> setPermissionMode(
      String sessionId, String? mode) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/sessions/$sessionId/permissions/mode'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, String?>{'mode': mode}),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to change permission mode: ${response.body}');
    }
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }

  Future<bool> removePermissionRule(
      String sessionId, String list, String rule) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/sessions/$sessionId/permissions/remove'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, String>{'list': list, 'rule': rule}),
    );
    if (response.statusCode == 200) return true;
    if (response.statusCode == 404) return false;
    throw Exception('Failed to remove rule: ${response.body}');
  }

  Future<List<Map<String, dynamic>>> getSubagents(String sessionId) async {
    final response =
        await _client.get(Uri.parse('$baseUrl/sessions/$sessionId/subagents'));
    if (response.statusCode != 200) {
      throw Exception('Failed to load subagents: ${response.body}');
    }
    final data =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    return (data['subagents'] as List? ?? const [])
        .whereType<Map>()
        .map((item) => Map<String, dynamic>.from(item))
        .toList();
  }

  Uri jobStreamUri(String jobId) {
    final httpUri = Uri.parse(baseUrl);
    final scheme = httpUri.scheme == 'https' ? 'wss' : 'ws';
    return httpUri.replace(
      scheme: scheme,
      path: '${httpUri.path.replaceAll(RegExp(r'/$'), '')}/ws/jobs/$jobId',
    );
  }

  Set<String> _trackedSessionIds = {};
  final Map<String, ChatSessionSummary> _activityCards = {};
  void trackSessionCards(Set<String> ids) { _trackedSessionIds = ids; }
  ChatSessionSummary? activityCard(String id) => _activityCards[id];

  final Map<String, ChatSessionSummary> _historyCards = {};
  final Map<String, String> _historyRevisions = {};
  String? _historyCursor;
  bool _historyInitialized = false;
  bool _legacyHistory = false;
  bool _historyArchived = false;
  String _historySearch = '';
  int _historyGeneration = 0;
  Future<void> _historyQueue = Future<void>.value();

  bool get hasMoreSessions => _historyCursor != null;

  void setSessionFilter({required bool archived, String search = ''}) {
    _historyGeneration++;
    _historyArchived = archived;
    _historySearch = search.trim();
    _historyInitialized = false;
    _historyCursor = null;
    _historyCards.clear();
    _historyRevisions.clear();
  }

  Future<List<ChatSessionSummary>> listSessions() => _readHistory(more: false);
  Future<List<ChatSessionSummary>> loadMoreSessions() => _readHistory(more: true);

  Future<List<ChatSessionSummary>> _readHistory({required bool more}) {
    final generation = _historyGeneration;
    final operation = _historyQueue.then((_) async {
      if (generation != _historyGeneration) return _historyCards.values.toList();
      if (more && _historyCursor == null) return _historyCards.values.toList();
      final isPage = !_historyInitialized || more;
      http.Response response;
      if (_legacyHistory) {
        response = await _read(_client.get(Uri.parse('$baseUrl/sessions?compact=true')));
      } else if (isPage) {
        response = await _read(_client.get(Uri.parse('$baseUrl/sessions/page').replace(
          queryParameters: {
            'limit': '40', 'archived': '$_historyArchived',
            if (_historySearch.isNotEmpty) 'search': _historySearch,
            if (more) 'before': _historyCursor!,
          },
        )));
        if (response.statusCode == 404 || response.statusCode == 405) {
          _legacyHistory = true;
          response = await _read(_client.get(Uri.parse('$baseUrl/sessions?compact=true')));
        }
      } else {
        response = await _read(_client.post(Uri.parse('$baseUrl/sessions/changes'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({'known': _historyRevisions,
            'archived': _historyArchived, 'search': _historySearch, 'limit': 40})));
      }
      if (response.statusCode != 200) {
        throw Exception('Failed to list sessions: ${response.statusCode}');
      }
      if (generation != _historyGeneration) return _historyCards.values.toList();
      final decoded = jsonDecode(utf8.decode(response.bodyBytes));
      if (decoded is List) {
        // Compatibility with servers that have not activated the new API yet.
        _legacyHistory = true;
        final cards = response.bodyBytes.length > 65536
            ? await compute(_decodeSessionSummaries, response.bodyBytes)
            : _decodeSessionSummaries(response.bodyBytes);
        if (generation != _historyGeneration) return _historyCards.values.toList();
        _historyCards.clear();
        _activityCards.clear();
        for (final card in cards) {
          if (_trackedSessionIds.contains(card.id)) _activityCards[card.id] = card;
          if (card.isArchived == _historyArchived &&
              '${card.title} ${card.workspaceName}'.toLowerCase().contains(_historySearch.toLowerCase())) {
            _historyCards[card.id] = card;
          }
        }
        _historyCursor = null;
      } else {
        final data = decoded as Map<String, dynamic>;
        for (final id in (data['removed_ids'] as List? ?? const [])) {
          _historyCards.remove(id);
          _historyRevisions.remove(id);
        }
        for (final item in data['items'] as List) {
          final json = item as Map<String, dynamic>;
          final card = ChatSessionSummary.fromJson(json);
          _historyCards[card.id] = card;
          _historyRevisions[card.id] = json['revision'] as String;
        }
        if (isPage) {
          _historyCursor = data['next_cursor'] as String?;
        } else if (data['gap_cursor'] != null) {
          _historyCursor = data['gap_cursor'] as String;
        }
      }
      if (!_legacyHistory) {
        final missing = _trackedSessionIds.where((id) => !_historyCards.containsKey(id)).toList();
        if (missing.isNotEmpty) {
          final tracked = await _read(_client.post(Uri.parse('$baseUrl/sessions/cards'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'ids': missing})));
          if (tracked.statusCode != 200) throw Exception('Failed to refresh running chats');
          if (generation != _historyGeneration) return _historyCards.values.toList();
          final items = (jsonDecode(tracked.body) as Map<String, dynamic>)['items'] as List;
          _activityCards.clear();
          for (final item in items) {
            final card = ChatSessionSummary.fromJson(item as Map<String, dynamic>);
            _activityCards[card.id] = card;
          }
        } else {
          _activityCards.clear();
        }
      }
      _historyInitialized = true;
      return _historyCards.values.toList();
    });
    _historyQueue = operation.then<void>((_) {}, onError: (Object _, StackTrace __) {});
    return operation;
  }

  /// Flota: equipos, chats de todos y preguntas pendientes. Null si el Bridge no la tiene.
  Future<FleetOverview?> fleetOverview({int limit = 40}) async {
    final response = await _client
        .get(Uri.parse('$baseUrl/fleet/overview?limit=$limit'))
        .timeout(const Duration(seconds: 25));
    if (response.statusCode == 404) return null;
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch fleet overview: ${response.body}');
    }
    return FleetOverview.fromJson(
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
    );
  }

  /// Pide al selector de equipo un chat nuevo (Mac → Lenovo* → Batata).
  Future<FleetPlacement> createPlacement({
    String? title,
    String? workspacePath,
    String? agentProfileId,
    bool turnSummariesEnabled = false,
    String? originHost,
    String? clientRequestId,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/fleet/placements'),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (title != null) 'title': title,
        if (workspacePath != null) 'workspace_path': workspacePath,
        if (agentProfileId != null) 'agent_profile_id': agentProfileId,
        'turn_summaries_enabled': turnSummariesEnabled,
        if (originHost != null) 'origin_host': originHost,
        if (clientRequestId != null) 'client_request_id': clientRequestId,
      }),
    );
    if (response.statusCode != 201 && response.statusCode != 200) {
      throw Exception('Failed to place chat: ${response.body}');
    }
    return FleetPlacement.fromJson(
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
    );
  }

  Future<FleetPlacement> getPlacement(String id) async {
    final response = await _client.get(Uri.parse('$baseUrl/fleet/placements/$id'));
    if (response.statusCode != 200) {
      throw Exception('Failed to read placement: ${response.body}');
    }
    return FleetPlacement.fromJson(
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
    );
  }

  /// choice: `yes`, `yes_4h` o `no`.
  Future<FleetPlacement> answerPlacement(String id, String choice) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/fleet/placements/$id/answer'),
      headers: const {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{'choice': choice, 'by': 'titular'}),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to answer placement: ${response.body}');
    }
    return FleetPlacement.fromJson(
      jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
    );
  }

  Future<ServerHealth> getHealth() async {
    final response = await _client.get(Uri.parse('$baseUrl/health'));

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch health: ${response.body}');
    }

    return ServerHealth.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<DevPipelineHandoff> enqueueDevHandoff(
    DevPipelineHandoffRequest request, {
    required String idempotencyKey,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/dev-pipeline/handoffs'),
      headers: <String, String>{
        'Content-Type': 'application/json',
        'X-Idempotency-Key': idempotencyKey,
      },
      body: jsonEncode(request.toJson()),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to enqueue DEV handoff: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return DevPipelineHandoff.fromJson(
      payload['data'] as Map<String, dynamic>,
    );
  }

  Future<DevPipelineHandoffRequest> draftDevHandoff({
    String? sessionId,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/dev-pipeline/handoffs/draft'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (sessionId != null) 'session_id': sessionId,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to draft DEV handoff: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return DevPipelineHandoffRequest.fromJson(
      payload['data'] as Map<String, dynamic>,
    );
  }

  Future<DevPipelineHandoffRequest> getDevHandoffDraft(String draftId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/dev-pipeline/handoffs/drafts/$draftId'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch DEV handoff draft: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return DevPipelineHandoffRequest.fromJson(
      payload['data'] as Map<String, dynamic>,
    );
  }

  Future<ProdUpdateStatus> getProdUpdateStatus() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/dev-pipeline/prod-update/status'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch PROD update status: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ProdUpdateStatus.fromJson(payload['data'] as Map<String, dynamic>);
  }

  Future<ProdUpdateStatus> acknowledgeProdUpdate({
    required String acknowledgedBy,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/dev-pipeline/prod-update/acknowledge'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{'acknowledged_by': acknowledgedBy}),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to acknowledge PROD update: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ProdUpdateStatus.fromJson(payload['data'] as Map<String, dynamic>);
  }

  Future<ProdUpdateStatus> forceProdUpdate({
    required String requestedBy,
    required String strongConfirmation,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/dev-pipeline/prod-update/force'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'requested_by': requestedBy,
        'strong_confirmation': strongConfirmation,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to force PROD update: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ProdUpdateStatus.fromJson(payload['data'] as Map<String, dynamic>);
  }

  Future<SynthesizedSpeechClip> synthesizeSpeech(
    String text, {
    String? voice,
    String? rate,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/audio/speech'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'text': text,
        if (voice != null) 'voice': voice,
        if (rate != null) 'rate': rate,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to synthesize speech: ${response.body}');
    }

    return SynthesizedSpeechClip(
      audioBytes: response.bodyBytes,
      contentType: response.headers['content-type'] ?? 'audio/mpeg',
      responseFormat: response.headers['x-response-format'] ?? 'mp3',
    );
  }

  Future<ServerCapabilities> getCapabilities() async {
    final response = await _client.get(Uri.parse('$baseUrl/capabilities'));

    if (response.statusCode != 200) {
      throw OutboxApiException(response.statusCode,
          'Failed to fetch capabilities: ${response.body}');
    }

    return ServerCapabilities.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<InstallableApp>> listInstallableApps() async {
    final response = await _client.get(Uri.parse('$baseUrl/installable-apps'));

    if (response.statusCode != 200) {
      throw Exception('Failed to list installable apps: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ((payload['apps'] as List<dynamic>?) ?? <dynamic>[])
        .whereType<Map<String, dynamic>>()
        .map(InstallableApp.fromJson)
        .toList(growable: false);
  }

  Future<InstallableApp> getInstallableApp(String sourceApp) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/installable-apps/$sourceApp'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch installable app: ${response.body}');
    }

    return InstallableApp.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryOptions> getProjectFactoryOptions() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/project-factory/options'),
    );

    if (response.statusCode == 404) {
      throw const ProjectFactoryUnavailableException(
        'This backend does not expose Project Factory yet. Restart or update the bridge backend, then try again.',
      );
    }

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to fetch project factory options: ${response.body}',
      );
    }

    return ProjectFactoryOptions.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectScaffoldDraft> createProjectScaffoldDraft(
    ProjectScaffoldDraftRequest request,
  ) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/scaffolds'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(request.toJson()),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to create scaffold draft: ${response.body}');
    }
    return ProjectScaffoldDraft.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectScaffoldDraft> confirmProjectScaffoldDraft(
    ProjectScaffoldDraft draft,
  ) async {
    final response = await _client.post(
      Uri.parse(
        '$baseUrl/project-factory/scaffolds/${draft.draftId}/confirm',
      ),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'expectedContractHash': draft.contractHash,
      }),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to confirm scaffold draft: ${response.body}');
    }
    return ProjectScaffoldDraft.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectScaffoldJob> startProjectScaffoldJob(String draftId) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/scaffolds/$draftId/jobs'),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to start scaffold job: ${response.body}');
    }
    return ProjectScaffoldJob.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectScaffoldJob> getProjectScaffoldJob(String jobId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/project-factory/scaffold-jobs/$jobId'),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch scaffold job: ${response.body}');
    }
    return ProjectScaffoldJob.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectScaffoldJob> retryProjectScaffoldJob(String jobId) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/scaffold-jobs/$jobId/retry'),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to retry scaffold job: ${response.body}');
    }
    return ProjectScaffoldJob.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectScaffoldJob> startProductFromScaffold({
    required String jobId,
    required String sessionId,
  }) async {
    final response = await _client.post(
      Uri.parse(
        '$baseUrl/project-factory/scaffold-jobs/$jobId/start-product',
      ),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{'sessionId': sessionId}),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to start product: ${response.body}');
    }
    return ProjectScaffoldJob.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryDraft> createProjectFactoryDraft(
    ProjectFactoryDraftRequest request,
  ) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/drafts'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(request.toJson()),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to create project factory draft: ${response.body}',
      );
    }

    return ProjectFactoryDraft.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<ProjectFactoryDraftSummary>> listProjectFactoryDrafts({
    int limit = 50,
  }) async {
    final uri = Uri.parse(
      '$baseUrl/project-factory/drafts',
    ).replace(queryParameters: <String, String>{'limit': '$limit'});
    final response = await _client.get(uri);

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to list project factory drafts: ${response.body}',
      );
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ((payload['drafts'] as List<dynamic>?) ?? <dynamic>[])
        .whereType<Map<String, dynamic>>()
        .map(ProjectFactoryDraftSummary.fromJson)
        .toList(growable: false);
  }

  Future<ProjectFactoryDraft> getProjectFactoryDraft(String draftId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId'),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to fetch project factory draft: ${response.body}',
      );
    }

    return ProjectFactoryDraft.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryGuidedIntake> getProjectFactoryGuidedIntake(
    String draftId,
  ) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/intake'),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to fetch project intake: ${response.body}',
      );
    }

    return ProjectFactoryGuidedIntake.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryGuidedIntake> answerProjectFactoryGuidedIntake({
    required String draftId,
    required String questionId,
    required Object? value,
    String source = 'user',
    double confidence = 1,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/intake/answers'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, Object?>{
        'questionId': questionId,
        'value': value,
        'source': source,
        'confidence': confidence,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to answer project intake: ${response.body}',
      );
    }

    return ProjectFactoryGuidedIntake.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryGuidedIntake> previewProjectFactoryGuidedIntake(
    String draftId,
  ) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/intake/preview'),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to preview project intake: ${response.body}',
      );
    }

    return ProjectFactoryGuidedIntake.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryGuidedIntake> confirmProjectFactoryGuidedIntake(
    String draftId,
  ) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/intake/confirm'),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to confirm project intake: ${response.body}',
      );
    }

    return ProjectFactoryGuidedIntake.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryJob> generateProjectFactoryDraft(String draftId) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/generate'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to generate project: ${response.body}');
    }

    return ProjectFactoryJob.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryInitJob> startProjectFactoryInit({
    required String draftId,
    String? chatSessionId,
    String? workspacePath,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/init'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (chatSessionId != null) 'chatSessionId': chatSessionId,
        if (workspacePath != null) 'workspacePath': workspacePath,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to start project init: ${response.body}');
    }

    return ProjectFactoryInitJob.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryInitJob> getProjectFactoryInitJob(
      String initJobId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/project-factory/init-jobs/$initJobId'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch project init: ${response.body}');
    }

    return ProjectFactoryInitJob.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectDocuments> listProjectDocuments({
    String? workspacePath,
    String? draftId,
    String? jobId,
  }) async {
    final response = await _client.get(
      _projectDocumentsUri(
        '/project-documents',
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
      ),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to list project documents: ${response.body}');
    }

    return ProjectDocuments.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectDocumentCharterDetail> getProjectDocumentCharter({
    String? workspacePath,
    String? draftId,
    String? jobId,
    bool includeRenderContent = true,
  }) async {
    final response = await _client.get(
      _projectDocumentsUri(
        '/project-documents/charter',
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
        extraQuery: <String, String>{
          'include_render_content': '$includeRenderContent',
        },
      ),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch project charter: ${response.body}');
    }

    return ProjectDocumentCharterDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectDocumentCharterValidationResponse>
      validateProjectDocumentCharter({
    String? workspacePath,
    String? draftId,
    String? jobId,
    bool clientExport = true,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-documents/charter/validate'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(_projectDocumentsRequestBody(
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
        extra: <String, dynamic>{'clientExport': clientExport},
      )),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to validate project charter: ${response.body}');
    }

    return ProjectDocumentCharterValidationResponse.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectDocumentCharterRenderResponse> renderProjectDocumentCharter({
    String? workspacePath,
    String? draftId,
    String? jobId,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-documents/charter/render'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(_projectDocumentsRequestBody(
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
      )),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to render project charter: ${response.body}');
    }

    return ProjectDocumentCharterRenderResponse.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectDocumentCharterPdfResponse> generateProjectDocumentCharterPdf({
    String? workspacePath,
    String? draftId,
    String? jobId,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-documents/charter/pdf'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(_projectDocumentsRequestBody(
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
      )),
    );
    if (response.statusCode != 200) {
      throw Exception('No se pudo generar el PDF: ${response.body}');
    }
    return ProjectDocumentCharterPdfResponse.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<Uint8List> downloadProjectDocumentCharterPdf({
    String? workspacePath,
    String? draftId,
    String? jobId,
    String? releaseVersion,
  }) async {
    final endpoint = releaseVersion == null
        ? '/project-documents/charter/pdf/download'
        : '/project-documents/charter/releases/$releaseVersion/pdf';
    final response = await _client.get(
      _projectDocumentsUri(
        endpoint,
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
      ),
    );
    if (response.statusCode != 200) {
      throw Exception('No se pudo descargar el PDF: ${response.body}');
    }
    final bytes = response.bodyBytes;
    if (bytes.length < 5 || String.fromCharCodes(bytes.take(5)) != '%PDF-') {
      throw Exception('El servidor devolvio un archivo PDF invalido.');
    }
    return bytes;
  }

  Future<ProjectDocumentCharterReleaseResponse> releaseProjectDocumentCharter({
    required String version,
    String? workspacePath,
    String? draftId,
    String? jobId,
    List<String> changedFields = const <String>[],
    String? changelogEntry,
    bool clientExport = true,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-documents/charter/release'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(_projectDocumentsRequestBody(
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
        extra: <String, dynamic>{
          'version': version,
          'changedFields': changedFields,
          if (changelogEntry != null && changelogEntry.trim().isNotEmpty)
            'changelogEntry': changelogEntry.trim(),
          'clientExport': clientExport,
        },
      )),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to release project charter: ${response.body}');
    }

    return ProjectDocumentCharterReleaseResponse.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectDocumentCharterReleasesResponse>
      listProjectDocumentCharterReleases({
    String? workspacePath,
    String? draftId,
    String? jobId,
  }) async {
    final response = await _client.get(
      _projectDocumentsUri(
        '/project-documents/charter/releases',
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
      ),
    );

    if (response.statusCode != 200) {
      throw Exception(
          'Failed to list project charter releases: ${response.body}');
    }

    return ProjectDocumentCharterReleasesResponse.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectDocumentCharterReleaseResponse>
      getProjectDocumentCharterRelease({
    required String version,
    String? workspacePath,
    String? draftId,
    String? jobId,
    bool includeRenderContent = false,
  }) async {
    final response = await _client.get(
      _projectDocumentsUri(
        '/project-documents/charter/releases/$version',
        workspacePath: workspacePath,
        draftId: draftId,
        jobId: jobId,
        extraQuery: <String, String>{
          'include_render_content': '$includeRenderContent',
        },
      ),
    );

    if (response.statusCode != 200) {
      throw Exception(
          'Failed to fetch project charter release: ${response.body}');
    }

    return ProjectDocumentCharterReleaseResponse.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<ProjectFactoryJobSummary>> listProjectFactoryJobs({
    String? status,
    String? draftId,
    int limit = 50,
  }) async {
    final query = <String, String>{'limit': '$limit'};
    if (status != null && status.trim().isNotEmpty) {
      query['status'] = status.trim();
    }
    if (draftId != null && draftId.trim().isNotEmpty) {
      query['draft_id'] = draftId.trim();
    }
    final uri = Uri.parse(
      '$baseUrl/project-factory/jobs',
    ).replace(queryParameters: query);
    final response = await _client.get(uri);

    if (response.statusCode != 200) {
      throw Exception('Failed to list project factory jobs: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ((payload['jobs'] as List<dynamic>?) ?? <dynamic>[])
        .whereType<Map<String, dynamic>>()
        .map(ProjectFactoryJobSummary.fromJson)
        .toList(growable: false);
  }

  Future<ProjectFactoryJob> getProjectFactoryJob(String jobId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/project-factory/jobs/$jobId'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch project factory job: ${response.body}');
    }

    return ProjectFactoryJob.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<WebPreview>> listWebPreviews({int limit = 50}) async {
    final uri = Uri.parse(
      '$baseUrl/web-previews',
    ).replace(queryParameters: <String, String>{'limit': '$limit'});
    final response = await _client.get(uri);

    if (response.statusCode != 200) {
      throw Exception('Failed to list web previews: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ((payload['previews'] as List<dynamic>?) ?? <dynamic>[])
        .whereType<Map<String, dynamic>>()
        .map(WebPreview.fromJson)
        .toList(growable: false);
  }

  Future<WebPreview> getWebPreview(String previewId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/web-previews/$previewId'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch web preview: ${response.body}');
    }

    return WebPreview.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<WebPreview> planWebPreview({
    String? projectPath,
    String? manifestPath,
    String? sourceApp,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/web-previews/plan'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (projectPath != null) 'projectPath': projectPath,
        if (manifestPath != null) 'manifestPath': manifestPath,
        if (sourceApp != null) 'sourceApp': sourceApp,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to plan web preview: ${response.body}');
    }

    return WebPreview.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<WebPreview> deployWebPreview({
    String? projectPath,
    String? manifestPath,
    String? sourceApp,
    bool confirmApply = false,
    String? expectedPlanHash,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/web-previews/deploy'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (projectPath != null) 'projectPath': projectPath,
        if (manifestPath != null) 'manifestPath': manifestPath,
        if (sourceApp != null) 'sourceApp': sourceApp,
        'confirmApply': confirmApply,
        if (expectedPlanHash != null) 'expectedPlanHash': expectedPlanHash,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to deploy web preview: ${response.body}');
    }

    return WebPreview.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<WebPreview> disableWebPreview({
    required String previewId,
    String? reason,
  }) {
    return _mutateWebPreviewLifecycle(
      previewId: previewId,
      action: 'disable',
      reason: reason,
    );
  }

  Future<WebPreview> expireWebPreview({
    required String previewId,
    String? reason,
  }) {
    return _mutateWebPreviewLifecycle(
      previewId: previewId,
      action: 'expire',
      reason: reason,
    );
  }

  Future<WebPreview> extendWebPreview({
    required String previewId,
    int? ttlSeconds,
    String? reason,
  }) {
    return _mutateWebPreviewLifecycle(
      previewId: previewId,
      action: 'extend',
      ttlSeconds: ttlSeconds,
      reason: reason,
    );
  }

  Future<WebPreview> _mutateWebPreviewLifecycle({
    required String previewId,
    required String action,
    int? ttlSeconds,
    String? reason,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/web-previews/$previewId/$action'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (ttlSeconds != null) 'ttlSeconds': ttlSeconds,
        if (reason != null && reason.trim().isNotEmpty) 'reason': reason.trim(),
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to $action web preview: ${response.body}');
    }

    return WebPreview.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<WebPreviewInvite>> listWebPreviewInvites(String previewId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/web-previews/$previewId/invites'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to list web preview invites: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ((payload['invites'] as List<dynamic>?) ?? <dynamic>[])
        .whereType<Map<String, dynamic>>()
        .map(WebPreviewInvite.fromJson)
        .toList(growable: false);
  }

  Future<WebPreviewInvite> createWebPreviewInvite(
    String previewId, {
    int? ttlSeconds,
    bool singleUse = true,
    String? email,
    String role = 'admin',
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/web-previews/$previewId/invites'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (ttlSeconds != null) 'ttlSeconds': ttlSeconds,
        'singleUse': singleUse,
        if (email != null && email.trim().isNotEmpty) 'email': email.trim(),
        'role': role,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to create web preview invite: ${response.body}');
    }

    return WebPreviewInvite.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<WebPreviewInvite> resendWebPreviewInvite({
    required String previewId,
    required String inviteId,
    int? ttlSeconds,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/web-previews/$previewId/invites/$inviteId/resend'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (ttlSeconds != null) 'ttlSeconds': ttlSeconds,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to resend web preview invite: ${response.body}');
    }

    return WebPreviewInvite.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<WebPreviewInvite> expireWebPreviewInvite({
    required String previewId,
    required String inviteId,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/web-previews/$previewId/invites/$inviteId/expire'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to expire web preview invite: ${response.body}');
    }

    return WebPreviewInvite.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<WebPreviewInvite> revokeWebPreviewInvite({
    required String previewId,
    required String inviteId,
  }) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/web-previews/$previewId/invites/$inviteId'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to revoke web preview invite: ${response.body}');
    }

    return WebPreviewInvite.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<WebPreviewInvite> syncWebPreviewInvite({
    required String previewId,
    required String inviteId,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/web-previews/$previewId/invites/$inviteId/sync'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to sync web preview invite: ${response.body}');
    }

    return WebPreviewInvite.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<ProjectFactoryReferenceAsset>> listProjectFactoryReferenceAssets(
    String draftId,
  ) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/reference-assets'),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to list project reference assets: ${response.body}',
      );
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    final assets = payload['assets'] as List<dynamic>? ?? <dynamic>[];
    return assets
        .map(
          (item) => ProjectFactoryReferenceAsset.fromJson(
            item as Map<String, dynamic>,
          ),
        )
        .toList(growable: false);
  }

  Future<ProjectFactoryReferenceAsset> uploadProjectFactoryReferenceAsset(
    String draftId,
    XFile image,
  ) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/reference-assets'),
    );
    request.files.add(await _multipartFileFromXFile('asset', image));

    final streamedResponse = await _client.send(request);
    final response = await http.Response.fromStream(streamedResponse);
    if (response.statusCode != 200) {
      throw Exception('Failed to upload reference asset: ${response.body}');
    }

    return ProjectFactoryReferenceAsset.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<AssetDepotAsset> uploadAssetDepotAsset(
    XFile file, {
    String source = 'manual_upload',
  }) async {
    final request = http.MultipartRequest('POST', Uri.parse('$baseUrl/assets'));
    request.fields['source'] = source;
    request.files.add(await _multipartFileFromXFile('asset', file));

    final streamedResponse = await _client.send(request);
    final response = await http.Response.fromStream(streamedResponse);
    if (response.statusCode != 200) {
      throw Exception('Failed to upload asset: ${response.body}');
    }

    return AssetDepotAsset.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<AssetDepotAsset> createAssetFromJobAttachment({
    required String jobId,
    required int attachmentIndex,
    String source = 'chat_upload',
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/assets/from-job-attachment'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'job_id': jobId,
        'attachment_index': attachmentIndex,
        'source': source,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to create asset from chat attachment: ${response.body}',
      );
    }

    return AssetDepotAsset.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectFactoryDraftAsset> linkProjectFactoryDraftAsset({
    required String draftId,
    required String assetId,
    required ProjectAssetRole role,
    String notes = '',
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/assets'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'asset_id': assetId,
        'role': role.apiValue,
        'notes': notes,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to link project asset: ${response.body}');
    }

    return ProjectFactoryDraftAsset.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<ProjectFactoryDraftAsset>> listProjectFactoryDraftAssets(
    String draftId,
  ) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/project-factory/drafts/$draftId/assets'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to list project assets: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    final assets = payload['assets'] as List<dynamic>? ?? <dynamic>[];
    return assets
        .map(
          (item) =>
              ProjectFactoryDraftAsset.fromJson(item as Map<String, dynamic>),
        )
        .toList(growable: false);
  }

  Future<void> deleteProjectFactoryReferenceAsset({
    required String draftId,
    required String assetId,
  }) async {
    final response = await _client.delete(
      Uri.parse(
        '$baseUrl/project-factory/drafts/$draftId/reference-assets/$assetId',
      ),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to delete reference asset: ${response.body}');
    }
  }

  Future<CodexToolingSnapshot> getCodexTooling({String? workspacePath}) async {
    final uri = Uri.parse('$baseUrl/codex/tooling').replace(
      queryParameters: <String, String>{
        if (workspacePath != null && workspacePath.trim().isNotEmpty)
          'workspace_path': workspacePath,
      },
    );
    final response = await _client.get(uri);

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch Codex tooling: ${response.body}');
    }

    return CodexToolingSnapshot.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<CodexMcpAppInstallResult> installCodexMcpApp(String appId) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/codex/mcp-apps/$appId/install'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to install MCP app: ${response.body}');
    }

    return CodexMcpAppInstallResult.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<Workspace>> listWorkspaces() async {
    final response = await _client.get(Uri.parse('$baseUrl/workspaces'));

    if (response.statusCode != 200) {
      throw Exception('Failed to list workspaces: ${response.body}');
    }

    final payload = jsonDecode(response.body) as List<dynamic>;
    return payload
        .map((item) => Workspace.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<ProjectSecrets> listProjectSecrets({
    required String workspacePath,
  }) async {
    final uri = Uri.parse('$baseUrl/project-secrets').replace(
      queryParameters: <String, String>{'workspace_path': workspacePath},
    );
    final response = await _client.get(uri);
    if (response.statusCode != 200) {
      throw Exception('Failed to list project secrets: ${response.body}');
    }
    return ProjectSecrets.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectSecrets> setProjectSecret({
    required String workspacePath,
    required String name,
    required String value,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/project-secrets'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, String>{
        'workspace_path': workspacePath,
        'name': name,
        'value': value,
      }),
    );
    if (response.statusCode != 200) {
      throw Exception(
          'Could not save secret (HTTP ${response.statusCode}). Check the name and try again.');
    }
    return ProjectSecrets.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<ProjectSecrets> updateProjectSecret({
    required String workspacePath,
    required String name,
    required String newName,
    String? value,
  }) async {
    final response = await _client.patch(
      Uri.parse('$baseUrl/project-secrets'),
      headers: <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'workspace_path': workspacePath,
        'name': name,
        'new_name': newName,
        if (value != null) 'value': value,
      }),
    );
    if (response.statusCode != 200) {
      throw Exception(response.statusCode == 409
          ? 'The secret changed or the name is already in use. Refresh and try again.'
          : 'Could not update secret (HTTP ${response.statusCode}).');
    }
    return ProjectSecrets.fromJson(
        jsonDecode(response.body) as Map<String, dynamic>);
  }

  Future<ProjectSecrets> deleteProjectSecret({
    required String workspacePath,
    required String name,
  }) async {
    final uri = Uri.parse('$baseUrl/project-secrets').replace(
      queryParameters: <String, String>{
        'workspace_path': workspacePath,
        'name': name
      },
    );
    final response = await _client.delete(uri);
    if (response.statusCode != 200) {
      throw Exception(
          'Could not delete secret (HTTP ${response.statusCode}). Refresh and try again.');
    }
    return ProjectSecrets.fromJson(
        jsonDecode(response.body) as Map<String, dynamic>);
  }

  Future<List<AgentProfile>> listAgentProfiles() async {
    final response = await _client.get(Uri.parse('$baseUrl/agent-profiles'));

    if (response.statusCode != 200) {
      throw Exception('Failed to list agent profiles: ${response.body}');
    }

    final payload = jsonDecode(response.body) as List<dynamic>;
    return payload
        .map((item) => AgentProfile.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<List<AgentProfile>> exportAgentProfiles() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/agent-profiles/export'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to export agent profiles: ${response.body}');
    }

    final payload = jsonDecode(response.body) as List<dynamic>;
    return payload
        .map((item) => AgentProfile.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<SessionDetail> createSession({
    String? title,
    String? workspacePath,
    String? agentProfileId,
    bool turnSummariesEnabled = false,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/sessions'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'title': title,
        if (workspacePath != null) 'workspace_path': workspacePath,
        if (agentProfileId != null) 'agent_profile_id': agentProfileId,
        'turn_summaries_enabled': turnSummariesEnabled,
      }),
    );

    if (response.statusCode != 201) {
      throw Exception('Failed to create session: ${response.body}');
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<AgentProfile> createAgentProfile({
    required String name,
    required String description,
    required String colorHex,
    required AgentConfiguration configuration,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/agent-profiles'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'name': name,
        'description': description,
        'color_hex': colorHex,
        'configuration': configuration.toJson(),
      }),
    );

    if (response.statusCode != 201) {
      throw Exception('Failed to create agent profile: ${response.body}');
    }

    return AgentProfile.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<AgentProfile>> importAgentProfiles(
    List<AgentProfile> profiles,
  ) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/agent-profiles/import'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'profiles': profiles.map((profile) => profile.toJson()).toList(),
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to import agent profiles: ${response.body}');
    }

    final payload = jsonDecode(response.body) as List<dynamic>;
    return payload
        .map((item) => AgentProfile.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<SessionDetail> getSession(
    String sessionId, {
    String? before,
    int? limit,
    bool fullTranscript = false,
  }) async {
    final query = <String, String>{
      if (before != null) 'before': before,
      if (limit != null) 'limit': '$limit',
      'transcript': fullTranscript ? 'full' : 'window',
    };
    final uri = Uri.parse(
      '$baseUrl/sessions/$sessionId',
    ).replace(queryParameters: query.isEmpty ? null : query);
    final response = await _read(_client.get(uri));

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch session: ${response.body}');
    }

    if (response.bodyBytes.length > 65536) {
      return compute(_decodeSessionDetail, response.bodyBytes);
    }
    return _decodeSessionDetail(response.bodyBytes);
  }

  Future<SessionDetail> updateAutoMode(
    String sessionId, {
    required bool enabled,
    required int maxTurns,
    String? reviewerPrompt,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/sessions/$sessionId/auto-mode'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'enabled': enabled,
        'max_turns': maxTurns,
        'reviewer_prompt': reviewerPrompt,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to update auto mode: ${response.body}');
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<SessionDetail> updateAgentConfiguration(
    String sessionId, {
    required AgentConfiguration configuration,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/sessions/$sessionId/agents'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(configuration.toJson()),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to update agent configuration: ${response.body}');
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<DomainFactoryStart> startDomainFactoryMode(
    String sessionId, {
    String? workspacePath,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/sessions/$sessionId/domain-factory/start'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (workspacePath != null) 'workspace_path': workspacePath,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to start Domain Factory: ${response.body}');
    }

    return DomainFactoryStart.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<DomainFactoryIntake> submitDomainFactoryIntake(
    String sessionId, {
    required String brief,
    List<DomainFactoryMediaReference> mediaReferences =
        const <DomainFactoryMediaReference>[],
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/sessions/$sessionId/domain-factory/intake'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'brief': brief,
        'mediaReferences': mediaReferences
            .map((reference) => reference.toJson())
            .toList(growable: false),
      }),
    );

    if (response.statusCode != 200) {
      throw Exception(
          'Failed to submit Domain Factory intake: ${response.body}');
    }

    return DomainFactoryIntake.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<DomainFactoryImplementation> confirmDomainFactoryImplementation(
    String sessionId,
  ) async {
    final response = await _client.post(
      Uri.parse(
        '$baseUrl/sessions/$sessionId/domain-factory/implementation/confirm',
      ),
      headers: {'Content-Type': 'application/json'},
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to confirm Domain Factory implementation: ${response.body}',
      );
    }

    return DomainFactoryImplementation.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<DomainFactoryReleaseEvidence> persistDomainFactoryReleaseEvidence(
    String sessionId, {
    required Map<String, dynamic> evidence,
    int initialBuild = 1,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/sessions/$sessionId/domain-factory/release-evidence'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'evidence': evidence,
        'initialBuild': initialBuild,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to persist Domain Factory release evidence: ${response.body}',
      );
    }

    return DomainFactoryReleaseEvidence.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<SessionDetail> updateTurnSummaries(
    String sessionId, {
    required bool enabled,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/sessions/$sessionId/turn-summaries'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{'enabled': enabled}),
    );

    if (response.statusCode != 200) {
      throw Exception(
        'Failed to update turn summaries: ${_turnSummaryErrorDetail(response)}',
      );
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  String _turnSummaryErrorDetail(http.Response response) {
    final detail = _responseErrorDetail(response);
    if (response.statusCode == 404 && detail.toLowerCase() == 'not found') {
      return 'Turn summaries are not available on the connected backend. Pull the latest backend changes and restart it.';
    }
    return detail;
  }

  String _responseErrorDetail(http.Response response) {
    final body = response.body.trim();
    if (body.isEmpty) {
      return 'HTTP ${response.statusCode}';
    }
    try {
      final decoded = jsonDecode(body);
      if (decoded is Map<String, dynamic>) {
        final detail = decoded['detail'];
        if (detail is String && detail.trim().isNotEmpty) {
          return detail.trim();
        }
      }
    } catch (_) {
      // Fall back to the raw body for non-JSON responses.
    }
    return body;
  }

  Future<SessionDetail> setSessionArchived(
    String sessionId, {
    required bool archived,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/sessions/$sessionId/archive'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{'archived': archived}),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to update archive state: ${response.body}');
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<SessionDetail> renameSession(
    String sessionId, {
    required String title,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/sessions/$sessionId/title'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{'title': title}),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to rename chat: ${response.body}');
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<SessionDetail> generateSessionTitle(
    String sessionId, {
    String? instructions,
  }) async {
    final trimmedInstructions = instructions?.trim();
    final response = await _client.post(
      Uri.parse('$baseUrl/sessions/$sessionId/title/generate'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (trimmedInstructions != null && trimmedInstructions.isNotEmpty)
          'instructions': trimmedInstructions,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to generate chat title: ${response.body}');
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<SessionDetail> generateSessionTitleFromAudio(
    String sessionId,
    XFile audioFile, {
    String? instructions,
    String? language,
  }) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/sessions/$sessionId/title/generate/audio'),
    );
    final trimmedInstructions = instructions?.trim();
    if (trimmedInstructions != null && trimmedInstructions.isNotEmpty) {
      request.fields['instructions'] = trimmedInstructions;
    }
    if (language != null) {
      request.fields['language'] = language;
    }
    request.files.add(await _multipartFileFromXFile('audio', audioFile));

    final streamedResponse = await _client.send(request);
    final response = await http.Response.fromStream(streamedResponse);
    if (response.statusCode != 200) {
      throw Exception(
        'Failed to generate chat title from audio: ${response.body}',
      );
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<SessionDetail> applyAgentProfile(
    String sessionId, {
    required String profileId,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/sessions/$sessionId/agent-profile'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{'profile_id': profileId}),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to apply agent profile: ${response.body}');
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<Map<String, dynamic>?> getOutboxReceipt(String id) async {
    final response = await _client.get(Uri.parse('$baseUrl/message-outbox/$id'))
        .timeout(const Duration(seconds: 30));
    if (response.statusCode == 404) return null;
    return _outboxResponse(response);
  }

  Future<Map<String, dynamic>> submitOutbox(String id, Map<String, dynamic> payload,
      {XFile? audio}) async {
    final request = http.MultipartRequest('POST', Uri.parse('$baseUrl/message-outbox/$id'));
    request.fields['payload_json'] = jsonEncode(payload);
    if (audio != null) request.files.add(await _multipartFileFromXFile('audio', audio));
    // The limit covers the upload too: a hung server must not hold the lane.
    // Repeating is safe, the queue asks for the receipt first.
    final response = await _client.send(request).then(http.Response.fromStream)
        .timeout(Duration(minutes: audio == null ? 2 : 10));
    return _outboxResponse(response);
  }

  Future<Map<String, dynamic>> outboxAction(String id, String action) async {
    final response = await _client.post(Uri.parse('$baseUrl/message-outbox/$id/$action'))
        .timeout(const Duration(seconds: 30));
    return _outboxResponse(response);
  }

  Map<String, dynamic> _outboxResponse(http.Response response) {
    if (response.statusCode != 200 && response.statusCode != 202) {
      var message = 'No se pudo contactar la cola de envíos (${response.statusCode}).';
      if (response.statusCode == 404 || response.statusCode == 405) {
        message = 'Este servidor necesita actualizarse para recibir envíos en cola.';
      } else {
        try {
          final detail = (jsonDecode(response.body) as Map<String, dynamic>)['detail'];
          if (detail is String) message = detail;
        } catch (_) { /* Keep a safe error for non-JSON proxy responses. */ }
      }
      throw OutboxApiException(response.statusCode, message);
    }
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }

  Future<JobStatusResponse> sendMessage(
    String message, {
    String? sessionId,
    String? workspacePath,
    CodexRunOptions? codexRunOptions,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/message'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'message': message,
        if (sessionId != null) 'session_id': sessionId,
        if (workspacePath != null) 'workspace_path': workspacePath,
        if (codexRunOptions != null && !codexRunOptions.isEmpty)
          'codex_options': codexRunOptions.toJson(),
      }),
    );

    if (response.statusCode != 202) {
      throw Exception('Failed to create job: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return JobStatusResponse.fromJson(payload);
  }

  Future<JobStatusResponse> sendAudioMessage(
    XFile audioFile, {
    String? sessionId,
    String? workspacePath,
    String? message,
    String? language,
    CodexRunOptions? codexRunOptions,
  }) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/message/audio'),
    );
    if (sessionId != null) {
      request.fields['session_id'] = sessionId;
    }
    if (workspacePath != null) {
      request.fields['workspace_path'] = workspacePath;
    }
    final trimmedMessage = message?.trim();
    if (trimmedMessage != null && trimmedMessage.isNotEmpty) {
      request.fields['message'] = trimmedMessage;
    }
    if (language != null) {
      request.fields['language'] = language;
    }
    if (codexRunOptions != null && !codexRunOptions.isEmpty) {
      request.fields['codex_options_json'] = jsonEncode(
        codexRunOptions.toJson(),
      );
    }

    request.files.add(await _multipartFileFromXFile('audio', audioFile));

    final streamedResponse = await _client.send(request);
    final response = await http.Response.fromStream(streamedResponse);
    if (response.statusCode != 202) {
      throw Exception('Failed to upload audio message: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return JobStatusResponse.fromJson(payload);
  }

  Future<JobStatusResponse> sendImageMessage(
    XFile imageFile, {
    String? message,
    String? sessionId,
    String? workspacePath,
    CodexRunOptions? codexRunOptions,
  }) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/message/image'),
    );
    if (message != null && message.trim().isNotEmpty) {
      request.fields['message'] = message.trim();
    }
    if (sessionId != null) {
      request.fields['session_id'] = sessionId;
    }
    if (workspacePath != null) {
      request.fields['workspace_path'] = workspacePath;
    }
    if (codexRunOptions != null && !codexRunOptions.isEmpty) {
      request.fields['codex_options_json'] = jsonEncode(
        codexRunOptions.toJson(),
      );
    }

    request.files.add(await _multipartFileFromXFile('image', imageFile));

    final streamedResponse = await _client.send(request);
    final response = await http.Response.fromStream(streamedResponse);
    if (response.statusCode != 202) {
      throw Exception('Failed to upload image message: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return JobStatusResponse.fromJson(payload);
  }

  Future<List<FeedbackQueueItem>> listFeedbackQueue({
    bool includeImages = false,
  }) async {
    final uri = Uri.parse('$baseUrl/feedback-queue').replace(
      queryParameters: <String, String>{
        if (includeImages) 'include_images': 'true',
      },
    );
    final response = await _client.get(uri);

    if (response.statusCode != 200) {
      throw Exception('Failed to list feedback queue: ${response.body}');
    }

    final payload = jsonDecode(response.body) as List<dynamic>;
    return payload
        .map((item) => FeedbackQueueItem.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<FeedbackQueueItem> createFeedbackQueueItem({
    required String sourceApp,
    required String comment,
    String? sourceDisplayName,
    String? feedbackKind,
    Map<String, Object?> contextMetadata = const <String, Object?>{},
    Map<String, double> selectionBounds = const <String, double>{},
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/feedback-queue'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, Object?>{
        'sourceApp': sourceApp,
        if (sourceDisplayName != null && sourceDisplayName.trim().isNotEmpty)
          'sourceDisplayName': sourceDisplayName.trim(),
        'comment': comment.trim(),
        if (feedbackKind != null && feedbackKind.trim().isNotEmpty)
          'feedbackKind': feedbackKind.trim(),
        if (contextMetadata.isNotEmpty) 'contextMetadata': contextMetadata,
        if (selectionBounds.isNotEmpty) 'selectionBounds': selectionBounds,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to create feedback item: ${response.body}');
    }

    return FeedbackQueueItem.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<void> deleteFeedbackQueueItem(String id) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/feedback-queue/$id'),
    );
    if (response.statusCode != 204) {
      throw Exception('Failed to delete feedback item: ${response.body}');
    }
  }

  Future<void> clearFeedbackQueue() async {
    final response = await _client.delete(Uri.parse('$baseUrl/feedback-queue'));
    if (response.statusCode != 204) {
      throw Exception('Failed to clear feedback queue: ${response.body}');
    }
  }

  Future<JobStatusResponse> startFeedbackQueueSession(
    String id, {
    String? message,
    String? sessionId,
    String? workspacePath,
    FeedbackQueueTargetMode targetMode = FeedbackQueueTargetMode.generatorOnly,
    CodexRunOptions? codexRunOptions,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/feedback-queue/$id/start-session'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        if (message != null && message.trim().isNotEmpty)
          'message': message.trim(),
        if (sessionId != null) 'session_id': sessionId,
        if (workspacePath != null) 'workspace_path': workspacePath,
        'target_mode': targetMode.apiValue,
        if (codexRunOptions != null && !codexRunOptions.isEmpty)
          'codex_options': codexRunOptions.toJson(),
      }),
    );

    if (response.statusCode != 202) {
      throw Exception('Failed to start feedback session: ${response.body}');
    }

    return JobStatusResponse.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<JobStatusResponse> sendDocumentMessage(
    XFile documentFile, {
    String? message,
    String? sessionId,
    String? workspacePath,
    String? language,
    CodexRunOptions? codexRunOptions,
  }) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/message/document'),
    );
    if (message != null && message.trim().isNotEmpty) {
      request.fields['message'] = message.trim();
    }
    if (sessionId != null) {
      request.fields['session_id'] = sessionId;
    }
    if (workspacePath != null) {
      request.fields['workspace_path'] = workspacePath;
    }
    if (language != null) {
      request.fields['language'] = language;
    }
    if (codexRunOptions != null && !codexRunOptions.isEmpty) {
      request.fields['codex_options_json'] = jsonEncode(
        codexRunOptions.toJson(),
      );
    }

    request.files.add(await _multipartFileFromXFile('document', documentFile));

    final streamedResponse = await _client.send(request);
    final response = await http.Response.fromStream(streamedResponse);
    if (response.statusCode != 202) {
      throw Exception('Failed to upload document message: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return JobStatusResponse.fromJson(payload);
  }

  Future<JobStatusResponse> sendAttachmentsMessage(
    List<XFile> attachments, {
    String? message,
    String? sessionId,
    String? workspacePath,
    String? language,
    CodexRunOptions? codexRunOptions,
  }) async {
    if (attachments.isEmpty) {
      throw Exception('No attachments were provided.');
    }

    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/message/attachments'),
    );
    if (message != null && message.trim().isNotEmpty) {
      request.fields['message'] = message.trim();
    }
    if (sessionId != null) {
      request.fields['session_id'] = sessionId;
    }
    if (workspacePath != null) {
      request.fields['workspace_path'] = workspacePath;
    }
    if (language != null) {
      request.fields['language'] = language;
    }
    if (codexRunOptions != null && !codexRunOptions.isEmpty) {
      request.fields['codex_options_json'] = jsonEncode(
        codexRunOptions.toJson(),
      );
    }

    for (final attachment in attachments) {
      request.files.add(
        await _multipartFileFromXFile('attachments', attachment),
      );
    }

    final streamedResponse = await _client.send(request);
    final response = await http.Response.fromStream(streamedResponse);
    if (response.statusCode != 202) {
      throw Exception('Failed to upload attachments: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return JobStatusResponse.fromJson(payload);
  }

  Future<List<VoiceRole>> listVoiceRoles() async {
    final response = await _client.get(Uri.parse('$baseUrl/voice/roles'));
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch voice roles: ${response.body}');
    }
    final payload = jsonDecode(response.body) as List<dynamic>;
    return payload
        .map((item) => VoiceRole.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  /// Next unspoken notice of the Encargado's board, or null when none.
  /// Last lines of each role's chat (or only [roleId]'s). Null: this Bridge
  /// does not keep them (older backend).
  /// [rich]: with the live activity of each reply, like the agents' chat.
  Future<Map<String, List<VoiceHistoryItem>>?> listVoiceHistory(
      {String? roleId, bool rich = false}) async {
    final query = <String, String>{
      if (roleId != null) 'role': roleId,
      if (rich) 'rich': 'true',
    };
    final uri = Uri.parse('$baseUrl/voice/history')
        .replace(queryParameters: query.isEmpty ? null : query);
    final response = await _client.get(uri);
    if (response.statusCode == 404 || response.statusCode == 405) return null;
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch voice history: ${response.statusCode}');
    }
    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    final roles = payload['roles'] as Map<String, dynamic>? ??
        const <String, dynamic>{};
    return roles.map((role, items) => MapEntry(
        role,
        (items as List<dynamic>)
            .map((i) => VoiceHistoryItem.fromJson(i as Map<String, dynamic>))
            .toList()));
  }

  Future<Map<String, dynamic>?> nextVoiceNotice() async {
    final response =
        await _client.get(Uri.parse('$baseUrl/voice/notices/next'));
    if (response.statusCode == 204 || response.statusCode == 404) return null;
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch voice notice: ${response.statusCode}');
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  Future<void> ackVoiceNotice(String noticeId) async {
    await _client.post(Uri.parse(
        '$baseUrl/voice/notices/${Uri.encodeComponent(noticeId)}/ack'));
  }

  /// Pending execution results (unseen first); empty on older Bridges.
  Future<List<VoiceResult>> listVoiceResults() async {
    final response =
        await _client.get(Uri.parse('$baseUrl/voice/results?told=true'));
    if (response.statusCode == 404) return const <VoiceResult>[];
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch voice results: ${response.statusCode}');
    }
    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return ((payload['items'] as List<dynamic>?) ?? const <dynamic>[])
        .map((item) => VoiceResult.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  /// Reels saved on Instagram, not looked at yet. Empty where nobody watches.
  Future<ReelBoard> listReels() async {
    final response = await _client.get(Uri.parse('$baseUrl/voice/reels'));
    if (response.statusCode == 404) return const ReelBoard();
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch reels: ${response.statusCode}');
    }
    return ReelBoard.fromJson(
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>);
  }

  Future<VoiceTurn> openReel(String code,
      {String? output, bool rich = false}) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/voice/reels/${Uri.encodeComponent(code)}/analizar'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, Object>{
        if (output != null) 'output': output,
        if (rich) 'rich': true,
      }),
    );
    if (response.statusCode != 202) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
    return VoiceTurn.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
  }

  Future<void> retryReel(String code) async {
    final response = await _client.post(Uri.parse(
        '$baseUrl/voice/reels/${Uri.encodeComponent(code)}/reintentar'));
    if (response.statusCode ~/ 100 != 2) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
  }

  /// What waits for Bruno on every machine. Empty on older Bridges.
  Future<PermissionBoard> listPermissions() async {
    final response = await _client.get(Uri.parse('$baseUrl/voice/permissions'));
    if (response.statusCode == 404) return const PermissionBoard();
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch permissions: ${response.statusCode}');
    }
    return PermissionBoard.fromJson(
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>);
  }

  /// False: it was not waiting anymore.
  Future<bool> answerPermission(String id, InteractionDecision decision) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/voice/permissions/${Uri.encodeComponent(id)}'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(decision.toJson()),
    );
    if (response.statusCode == 200) return true;
    if (response.statusCode == 409 || response.statusCode == 404) return false;
    throw Exception('Failed to answer: ${response.statusCode}');
  }

  Future<VoiceNoticeMode?> getVoiceNoticeMode() async {
    final response = await _client.get(Uri.parse('$baseUrl/voice/settings'));
    if (response.statusCode != 200) return null;
    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return voiceNoticeModeFrom(payload['notice_mode'] as String?);
  }

  Future<void> setVoiceNoticeMode(VoiceNoticeMode mode) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/voice/settings'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, String>{'notice_mode': mode.name}),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to set notice mode: ${response.statusCode}');
    }
  }

  /// The role that launched the execution looks at its result with Bruno.
  Future<VoiceTurn> openVoiceResult(String resultId,
      {String? text, String? via, String? output, bool rich = false}) async {
    final response = await _client.post(
      Uri.parse(
          '$baseUrl/voice/results/${Uri.encodeComponent(resultId)}/open'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, Object>{
        if (text != null && text.trim().isNotEmpty) 'text': text.trim(),
        if (via != null) 'via': via,
        if (output != null) 'output': output,
        if (rich) 'rich': true,
      }),
    );
    if (response.statusCode != 202) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
    return VoiceTurn.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
  }

  /// Gone (404) is as good as archived; any other refusal is thrown.
  Future<void> markVoiceResultSeen(String resultId) async {
    final response = await _client.post(Uri.parse(
        '$baseUrl/voice/results/${Uri.encodeComponent(resultId)}/seen'));
    final status = response.statusCode;
    if (status ~/ 100 != 2 && status != 404) {
      throw VoiceTurnException(status, response.body);
    }
  }

  /// How much of the summary Bruno heard: what was cut stays pending.
  Future<void> reportVoiceHeard(String jobId, int letters, bool done) async {
    await _client.post(
      Uri.parse('$baseUrl/voice/jobs/${Uri.encodeComponent(jobId)}/heard'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, Object>{'letters': letters, 'done': done}),
    );
  }

  /// [knownActivities]: version already here, so they do not travel again.
  Future<Map<String, dynamic>> getVoiceJob(String jobId,
      {bool rich = false, String? knownActivities}) async {
    final query = <String, String>{
      if (rich) 'rich': 'true',
      if (rich && knownActivities != null) 'known_activities': knownActivities,
    };
    final response = await _client.get(
      Uri.parse('$baseUrl/voice/jobs/${Uri.encodeComponent(jobId)}')
          .replace(queryParameters: query.isEmpty ? null : query),
    );
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch voice job: ${response.statusCode}');
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  /// Live voice: null when this Bridge has no streaming (older backend).
  Future<String?> openVoiceStream() async {
    final response = await _client
        .post(Uri.parse('$baseUrl/voice/stream'))
        .timeout(const Duration(seconds: 15));
    if (response.statusCode == 404 || response.statusCode == 405) return null;
    if (response.statusCode != 201) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
    final json = jsonDecode(response.body) as Map<String, dynamic>;
    return json['stream_id'] as String?;
  }

  /// Uploads raw PCM16 mono 16 kHz; returns the partial transcript so far.
  Future<String?> appendVoiceStream(String streamId, Uint8List pcm) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/voice/stream/${Uri.encodeComponent(streamId)}/audio'),
      headers: const <String, String>{'Content-Type': 'application/octet-stream'},
      body: pcm,
    ).timeout(const Duration(seconds: 15));
    if (response.statusCode != 200) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
    final json = jsonDecode(response.body) as Map<String, dynamic>;
    return json['partial'] as String?;
  }

  Future<VoiceTurn> finishVoiceStream(String streamId, Uint8List pcm,
      {String? roleId,
      String? output,
      String? continues,
      int? voicedMs,
      bool ownChat = false,
      bool rich = false,
      String? clientId}) async {
    final query = <String, String>{
      if (roleId != null) 'role_id': roleId,
      if (output != null) 'output': output,
      if (continues != null) 'continues': continues,
      if (voicedMs != null) 'voiced_ms': '$voicedMs',
      if (ownChat) 'own_chat': 'true',
      if (rich) 'rich': 'true',
      if (clientId != null) 'client_id': clientId,
    };
    final uri = Uri.parse(
            '$baseUrl/voice/stream/${Uri.encodeComponent(streamId)}/finish')
        .replace(queryParameters: query.isEmpty ? null : query);
    final response = await _client.post(
      uri,
      headers: const <String, String>{'Content-Type': 'application/octet-stream'},
      body: pcm,
    ).timeout(const Duration(seconds: 90));
    if (response.statusCode != 202) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
    return VoiceTurn.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
  }

  /// Something Bruno said was discarded or lost on the phone: metrics only
  /// (durations, levels, reason), never audio or text.
  Future<void> reportVoiceDrop(Map<String, Object?> metrics) async {
    await _client.post(
      Uri.parse('$baseUrl/voice/drops'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(metrics),
    );
  }

  Future<void> cancelVoiceStream(String streamId) async {
    await _client.delete(
        Uri.parse('$baseUrl/voice/stream/${Uri.encodeComponent(streamId)}'));
  }

  Future<VoiceTurn> sendVoiceTextTurn(String text,
      {String? roleId,
      String? output,
      bool ownChat = false,
      bool rich = false,
      bool steer = false,
      String? clientId}) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/voice/turn/text'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, Object>{
        'text': text,
        if (roleId != null) 'role_id': roleId,
        if (output != null) 'output': output,
        if (ownChat) 'own_chat': true,
        if (rich) 'rich': true,
        if (steer) 'steer': true,
        if (clientId != null) 'client_id': clientId,
      }),
    );
    if (response.statusCode != 202) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
    return VoiceTurn.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
  }

  /// Photos, files and a voice note for the chat of a role.
  Future<VoiceTurn> sendVoiceAttachmentsTurn(List<XFile> files,
      {XFile? voiceNote,
      String? text,
      String? roleId,
      String? output,
      bool ownChat = false,
      bool rich = false,
      bool steer = false,
      String? clientId}) async {
    final request = http.MultipartRequest(
        'POST', Uri.parse('$baseUrl/voice/turn/attachments'));
    request.fields.addAll(<String, String>{
      if (text != null && text.trim().isNotEmpty) 'text': text.trim(),
      if (roleId != null) 'role_id': roleId,
      if (output != null) 'output': output,
      if (ownChat) 'own_chat': 'true',
      if (rich) 'rich': 'true',
      if (steer) 'steer': 'true',
      if (clientId != null) 'client_id': clientId,
    });
    for (final file in files) {
      request.files.add(await _multipartFileFromXFile('attachments', file));
    }
    if (voiceNote != null) {
      request.files.add(await _multipartFileFromXFile('voice_note', voiceNote,
          fallbackName: 'voice-note.m4a'));
    }
    final response =
        await http.Response.fromStream(await _client.send(request));
    if (response.statusCode != 202) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
    return VoiceTurn.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
  }

  Future<VoiceTurn> sendVoiceTurn(XFile audioFile,
      {String? roleId,
      String? output,
      String? continues,
      int? voicedMs,
      bool ownChat = false,
      bool rich = false,
      String? clientId}) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/voice/turn'),
    );
    if (continues != null) request.fields['continues'] = continues;
    if (voicedMs != null) request.fields['voiced_ms'] = '$voicedMs';
    if (ownChat) request.fields['own_chat'] = 'true';
    if (rich) request.fields['rich'] = 'true';
    if (clientId != null) request.fields['client_id'] = clientId;
    if (roleId != null) {
      request.fields['role_id'] = roleId;
    }
    if (output != null) {
      request.fields['output'] = output;
    }
    request.files.add(await _multipartFileFromXFile('audio', audioFile,
        fallbackName: 'voice-turn.wav'));
    final response = await _client.send(request).then(http.Response.fromStream)
        .timeout(const Duration(minutes: 3));
    if (response.statusCode != 202) {
      throw VoiceTurnException(response.statusCode, response.body);
    }
    return VoiceTurn.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
  }

  Future<JobStatusResponse> getJob(String jobId) async {
    final response = await _read(_client.get(Uri.parse('$baseUrl/response/$jobId')));

    if (response.statusCode != 200) {
      throw Exception('Failed to fetch job: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return JobStatusResponse.fromJson(payload);
  }

  Future<JobStatusResponse> cancelJob(String jobId) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/jobs/$jobId/cancel'),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to cancel job: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return JobStatusResponse.fromJson(payload);
  }

  /// Redirects a running job. Returns false when the backend cannot steer it.
  /// [submissionId] identifies the message if it must later go through the
  /// queue because this answer never arrived.
  Future<bool> steerJob(String jobId, String message,
      {String? submissionId}) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/jobs/$jobId/steer'),
      headers: const <String, String>{'Content-Type': 'application/json'},
      body: jsonEncode(<String, String>{
        'message': message,
        if (submissionId != null) 'client_submission_id': submissionId,
      }),
    ).timeout(const Duration(seconds: 30));
    if (response.statusCode == 200) return true;
    if (response.statusCode == 409 || response.statusCode == 404) return false;
    throw Exception('Failed to steer job: ${response.body}');
  }

  Future<JobStatusResponse> retryJob(String jobId) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/jobs/$jobId/retry'),
    );

    if (response.statusCode != 202) {
      throw Exception('Failed to retry job: ${response.body}');
    }

    final payload = jsonDecode(response.body) as Map<String, dynamic>;
    return JobStatusResponse.fromJson(payload);
  }

  Future<SessionDetail> recoverMessage(
    String sessionId,
    String messageId, {
    required MessageRecoveryAction action,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/sessions/$sessionId/messages/$messageId/recovery'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(<String, dynamic>{
        'action': action == MessageRecoveryAction.cancel ? 'cancel' : 'retry',
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Failed to recover message: ${response.body}');
    }

    return SessionDetail.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Uri _projectDocumentsUri(
    String path, {
    String? workspacePath,
    String? draftId,
    String? jobId,
    Map<String, String> extraQuery = const <String, String>{},
  }) {
    final query = <String, String>{};
    final trimmedWorkspace = workspacePath?.trim();
    final trimmedDraftId = draftId?.trim();
    final trimmedJobId = jobId?.trim();
    if (trimmedWorkspace != null && trimmedWorkspace.isNotEmpty) {
      query['workspacePath'] = trimmedWorkspace;
    }
    if (trimmedDraftId != null && trimmedDraftId.isNotEmpty) {
      query['draftId'] = trimmedDraftId;
    }
    if (trimmedJobId != null && trimmedJobId.isNotEmpty) {
      query['jobId'] = trimmedJobId;
    }
    query.addAll(extraQuery);
    return Uri.parse('$baseUrl$path').replace(queryParameters: query);
  }

  Map<String, dynamic> _projectDocumentsRequestBody({
    String? workspacePath,
    String? draftId,
    String? jobId,
    Map<String, dynamic> extra = const <String, dynamic>{},
  }) {
    final body = <String, dynamic>{};
    final trimmedWorkspace = workspacePath?.trim();
    final trimmedDraftId = draftId?.trim();
    final trimmedJobId = jobId?.trim();
    if (trimmedWorkspace != null && trimmedWorkspace.isNotEmpty) {
      body['workspacePath'] = trimmedWorkspace;
    }
    if (trimmedDraftId != null && trimmedDraftId.isNotEmpty) {
      body['draftId'] = trimmedDraftId;
    }
    if (trimmedJobId != null && trimmedJobId.isNotEmpty) {
      body['jobId'] = trimmedJobId;
    }
    body.addAll(extra);
    return body;
  }

  Future<http.MultipartFile> _multipartFileFromXFile(
    String field,
    XFile file, {
    String? fallbackName,
  }) async {
    final mimeType = file.mimeType?.trim();
    // XFile.fromData has no name on Android/iOS (dart:io ignores it): without
    // a filename the server takes the part for a text field, not a file.
    final filename = _filenameFromXFile(file) ?? fallbackName;
    final resolvedMimeType = _resolveMultipartMimeType(
      filename: filename,
      mimeType: mimeType,
    );
    final contentType = resolvedMimeType == null || resolvedMimeType.isEmpty
        ? null
        : MediaType.parse(resolvedMimeType);
    try {
      return http.MultipartFile(
        field,
        file.openRead(),
        await file.length(),
        filename: filename,
        contentType: contentType,
      );
    } catch (_) {
      return http.MultipartFile.fromBytes(
        field,
        await file.readAsBytes(),
        filename: filename,
        contentType: contentType,
      );
    }
  }

  String? _filenameFromXFile(XFile file) {
    final name = file.name.trim();
    if (name.isNotEmpty) {
      return name;
    }
    final path = file.path.trim();
    if (path.isEmpty) {
      return null;
    }
    final normalized = path.replaceAll('\\', '/');
    final segments = normalized
        .split('/')
        .where((segment) => segment.trim().isNotEmpty)
        .toList();
    return segments.isEmpty ? null : segments.last;
  }

  String? _mimeTypeFromFilename(String? filename) {
    final suffix = filename?.trim().toLowerCase().split('.').last;
    return switch (suffix) {
      'png' => 'image/png',
      'jpg' || 'jpeg' => 'image/jpeg',
      'webp' => 'image/webp',
      'gif' => 'image/gif',
      'm4a' => 'audio/mp4',
      'mp3' => 'audio/mpeg',
      'wav' => 'audio/wav',
      'webm' => 'audio/webm',
      'm4v' || 'mp4' => 'video/mp4',
      'mov' => 'video/quicktime',
      'avi' => 'video/x-msvideo',
      'mkv' => 'video/x-matroska',
      'mpeg' || 'mpg' => 'video/mpeg',
      'pdf' => 'application/pdf',
      'dxf' => 'image/vnd.dxf',
      'dwg' => 'image/vnd.dwg',
      'docx' =>
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      'pptx' =>
        'application/vnd.openxmlformats-officedocument.presentationml.presentation',
      'xlsx' =>
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      'zip' => 'application/zip',
      'csv' => 'text/csv',
      'txt' => 'text/plain',
      'md' => 'text/markdown',
      'json' => 'application/json',
      _ => null,
    };
  }

  String? _resolveMultipartMimeType({
    required String? filename,
    required String? mimeType,
  }) {
    final normalizedMimeType = mimeType?.trim().toLowerCase();
    final inferredMimeType = _mimeTypeFromFilename(filename);
    if (normalizedMimeType == null || normalizedMimeType.isEmpty) {
      return inferredMimeType;
    }
    final suffix = filename?.trim().toLowerCase().split('.').last;
    if (normalizedMimeType == 'audio/mp4' && suffix == 'mp4') {
      return 'video/mp4';
    }
    return mimeType;
  }
}

SessionDetail _decodeSessionDetail(Uint8List bytes) =>
    SessionDetail.fromJson(jsonDecode(utf8.decode(bytes)) as Map<String, dynamic>);

List<ChatSessionSummary> _decodeSessionSummaries(Uint8List bytes) {
  final payload = jsonDecode(utf8.decode(bytes)) as List<dynamic>;
  return payload.map((item) =>
      ChatSessionSummary.fromJson(item as Map<String, dynamic>)).toList();
}
