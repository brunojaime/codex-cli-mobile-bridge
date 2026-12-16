import 'chat_session_summary.dart';
import 'fleet.dart';

/// Un chat de un proyecto, sea del equipo conectado ([local]) o de otro
/// equipo de la flota ([remote]).
class ProjectChatEntry {
  const ProjectChatEntry.local(ChatSessionSummary session)
      : local = session,
        remote = null;

  const ProjectChatEntry.remote(FleetSession session)
      : local = null,
        remote = session;

  final ChatSessionSummary? local;
  final FleetSession? remote;

  String get id => local?.id ?? remote!.id;

  DateTime get latestActivityAt =>
      local?.latestActivityAt ?? remote!.latestActivityAt;
}

/// Intercala los chats locales y los de otros equipos en una sola lista,
/// del último mensaje escrito al más viejo, sin importar el equipo.
/// Un chat que aparece en los dos lados se muestra una sola vez (el local).
List<ProjectChatEntry> mergeProjectChatEntries(
  List<ChatSessionSummary> localSessions,
  List<FleetSession> remoteSessions,
) {
  final localIds = {for (final s in localSessions) s.id};
  final entries = <ProjectChatEntry>[
    for (final s in localSessions) ProjectChatEntry.local(s),
    for (final r in remoteSessions)
      if (!localIds.contains(r.id)) ProjectChatEntry.remote(r),
  ];
  // Orden estable: ante empate conserva el orden de origen.
  final indexed = entries.asMap().entries.toList()
    ..sort((a, b) {
      final byTime =
          b.value.latestActivityAt.compareTo(a.value.latestActivityAt);
      return byTime != 0 ? byTime : a.key.compareTo(b.key);
    });
  return [for (final e in indexed) e.value];
}
