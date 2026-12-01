/// Flota de equipos (Mac, Lenovo, Batata): dónde corre cada chat y preguntas pendientes.
class FleetHost {
  const FleetHost({
    required this.name,
    required this.label,
    required this.appUrl,
    required this.reachable,
    required this.overloaded,
    required this.overloadedReasons,
    required this.isSelf,
    required this.confirm,
    this.availablePct,
    this.running = 0,
    this.pending = 0,
  });

  final String name;
  final String label;
  final String? appUrl;
  final bool reachable;
  final bool overloaded;
  final List<String> overloadedReasons;
  final bool isSelf;
  final bool confirm;
  final double? availablePct;
  final int running;
  final int pending;

  String get stateLabel {
    if (!reachable) return 'sin conexión';
    if (overloaded) return 'cargada';
    return 'ok';
  }

  factory FleetHost.fromJson(Map<String, dynamic> json) {
    final memory = json['memory'] as Map<String, dynamic>?;
    final jobs = json['jobs'] as Map<String, dynamic>?;
    return FleetHost(
      name: json['name'] as String,
      label: (json['label'] as String?) ?? json['name'] as String,
      appUrl: json['app_url'] as String?,
      reachable: json['reachable'] == true,
      overloaded: json['overloaded'] == true,
      overloadedReasons: ((json['overloaded_reasons'] as List?) ?? const [])
          .map((e) => '$e')
          .toList(),
      isSelf: json['is_self'] == true,
      confirm: json['confirm'] == true,
      availablePct: (memory?['available_pct'] as num?)?.toDouble(),
      running: (jobs?['running'] as num?)?.toInt() ?? 0,
      pending: (jobs?['pending'] as num?)?.toInt() ?? 0,
    );
  }
}

class FleetSession {
  const FleetSession({
    required this.host,
    required this.hostLabel,
    required this.appUrl,
    required this.id,
    required this.title,
    required this.workspaceName,
    required this.running,
    this.updatedAt,
    this.lastMessagePreview,
    this.placementReason,
  });

  final String host;
  final String hostLabel;
  final String? appUrl;
  final String id;
  final String title;
  final String workspaceName;
  final bool running;
  final DateTime? updatedAt;
  final String? lastMessagePreview;
  final String? placementReason;

  factory FleetSession.fromJson(Map<String, dynamic> json) {
    final placement = json['placement'] as Map<String, dynamic>?;
    return FleetSession(
      host: json['host'] as String,
      hostLabel: (json['host_label'] as String?) ?? json['host'] as String,
      appUrl: json['app_url'] as String?,
      id: json['id'] as String,
      title: (json['title'] as String?) ?? 'Chat',
      workspaceName: (json['workspace_name'] as String?) ?? '',
      running: json['running'] == true,
      updatedAt: DateTime.tryParse('${json['updated_at'] ?? ''}'),
      lastMessagePreview: json['last_message_preview'] as String?,
      placementReason: placement?['reason'] as String?,
    );
  }
}

class FleetPlacement {
  const FleetPlacement({
    required this.id,
    required this.status,
    this.questionText,
    this.questionHost,
    this.questionHostLabel,
    this.fallbackLabel,
    this.secondsLeft,
    this.resultHost,
    this.resultLabel,
    this.resultAppUrl,
    this.resultSessionId,
    this.reason,
    this.error,
    this.answerUrl,
    this.title,
  });

  final String id;
  final String status;
  final String? questionText;
  final String? questionHost;
  final String? questionHostLabel;
  final String? fallbackLabel;
  final int? secondsLeft;
  final String? resultHost;
  final String? resultLabel;
  final String? resultAppUrl;
  final String? resultSessionId;
  final String? reason;
  final String? error;

  /// URL del Bridge que hizo la pregunta (hay que responder ahí).
  final String? answerUrl;
  final String? title;

  bool get isQuestion => status == 'question';
  bool get isPlaced => status == 'placed';
  bool get isFailed => status == 'failed';

  factory FleetPlacement.fromJson(Map<String, dynamic> json) {
    final question = json['question'] as Map<String, dynamic>?;
    final result = json['result'] as Map<String, dynamic>?;
    final request = json['request'] as Map<String, dynamic>?;
    return FleetPlacement(
      id: json['id'] as String,
      status: (json['status'] as String?) ?? 'unknown',
      questionText: question?['text'] as String?,
      questionHost: question?['host'] as String?,
      questionHostLabel: question?['host_label'] as String?,
      fallbackLabel: question?['fallback_label'] as String?,
      secondsLeft: (question?['seconds_left'] as num?)?.toInt(),
      resultHost: result?['host'] as String?,
      resultLabel: result?['label'] as String?,
      resultAppUrl: result?['app_url'] as String?,
      resultSessionId: result?['session_id'] as String?,
      reason: result?['reason'] as String? ??
          (json['decision'] as Map<String, dynamic>?)?['reason'] as String?,
      error: json['error'] as String?,
      answerUrl: json['answer_url'] as String?,
      title: request?['title'] as String?,
    );
  }
}

class FleetOverview {
  const FleetOverview({
    required this.self,
    required this.selfLabel,
    required this.hosts,
    required this.sessions,
    required this.questions,
  });

  final String? self;
  final String selfLabel;
  final List<FleetHost> hosts;
  final List<FleetSession> sessions;
  final List<FleetPlacement> questions;

  /// Etiqueta del equipo donde corre el Bridge conectado.
  String get currentLabel => selfLabel;

  List<FleetSession> sessionsElsewhere() =>
      sessions.where((s) => s.host != self).toList();

  FleetSession? sessionById(String id) {
    for (final s in sessions) {
      if (s.id == id) return s;
    }
    return null;
  }

  factory FleetOverview.fromJson(Map<String, dynamic> json) {
    return FleetOverview(
      self: json['self'] as String?,
      selfLabel: (json['self_label'] as String?) ?? '',
      hosts: ((json['hosts'] as List?) ?? const [])
          .map((e) => FleetHost.fromJson(e as Map<String, dynamic>))
          .toList(),
      sessions: ((json['sessions'] as List?) ?? const [])
          .map((e) => FleetSession.fromJson(e as Map<String, dynamic>))
          .toList(),
      questions: ((json['questions'] as List?) ?? const [])
          .map((e) => FleetPlacement.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }
}
