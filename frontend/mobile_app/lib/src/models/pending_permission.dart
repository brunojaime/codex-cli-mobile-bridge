import 'run_overview.dart';

/// Something an agent asked and only Bruno can answer (`GET /voice/permissions`), whatever machine it runs on.
class PendingPermission {
  const PendingPermission({
    required this.id,
    required this.project,
    required this.roleId,
    required this.description,
    required this.interaction,
    this.chat = '',
    this.originLabel,
    this.marks = const <String>[],
    this.waited = Duration.zero,
  });

  factory PendingPermission.fromJson(Map<String, dynamic> json) =>
      PendingPermission(
        id: (json['id'] ?? '').toString(),
        project: (json['project'] ?? '').toString(),
        roleId: (json['role'] ?? '').toString(),
        chat: (json['chat'] ?? '').toString(),
        originLabel: json['origin_label'] as String?,
        description: (json['description'] ?? '').toString(),
        marks: <String>[
          for (final mark in (json['marks'] as List?) ?? const <Object?>[])
            mark.toString()
        ],
        waited: Duration(
            seconds: (json['waiting_seconds'] as num?)?.toInt() ?? 0),
        interaction: PendingInteraction.fromJson(
            Map<String, dynamic>.from(json['interaction'] as Map)),
      );

  final String id;
  final String project;
  final String roleId;
  final String chat;
  final String? originLabel;
  final String description;

  /// Set by fixed rules («borra archivos», «producción»).
  final List<String> marks;
  final Duration waited;
  final PendingInteraction interaction;

  bool get isPermission => !interaction.isQuestion && !interaction.isPlan;

  String get waitedText {
    final minutes = waited.inMinutes;
    if (minutes < 1) return 'recién';
    if (minutes < 60) return 'hace $minutes min';
    return 'hace ${waited.inHours} h ${minutes % 60} min';
  }
}

class PermissionBoard {
  const PermissionBoard({this.waiting = const [], this.informed = const []});

  factory PermissionBoard.fromJson(Map<String, dynamic> json) {
    List<PendingPermission> list(String key) => <PendingPermission>[
          for (final item in (json[key] as List?) ?? const <Object?>[])
            PendingPermission.fromJson(Map<String, dynamic>.from(item as Map))
        ];
    return PermissionBoard(
        waiting: list('esperan'), informed: list('informados'));
  }

  /// Oldest first.
  final List<PendingPermission> waiting;

  /// Nobody answered and the agent went on without it. Nothing to do.
  final List<PendingPermission> informed;
}
