/// Origen de los chats que abre una ejecución del equipo (Encargado,
/// Vendedora, Tesorero, Ingeniera). El backend lo manda en `origin_role`;
/// los chats viejos lo tenían en el título («Encargo · Ingeniera · …»).
library;

const String _legacyPrefix = 'Encargo · ';

const Map<String, String> executionOriginLabels = <String, String>{
  'encargado': 'Encargado',
  'vendedora': 'Vendedora',
  'tesorero': 'Tesorero',
  'ingeniera': 'Ingeniera',
};

final RegExp _filler = RegExp(
  r'^\s*(?:(?:nuevo\s+)?pedido\s+de\s+bruno\b[^:.\n]{0,40}[:.]|bruno\s+(?:pide|quiere)(?:\s+que)?\s*:?)\s*',
  caseSensitive: false,
);

/// Rol de origen: el metadato, o el que traía el título viejo.
String? executionOriginRole(String? originRole, String title) {
  if (originRole != null && executionOriginLabels.containsKey(originRole)) {
    return originRole;
  }
  if (!title.startsWith(_legacyPrefix)) return null;
  final rest = title.substring(_legacyPrefix.length);
  for (final entry in executionOriginLabels.entries) {
    if (rest.startsWith('${entry.value} · ')) return entry.key;
  }
  return 'encargado';
}

/// «vía Ingeniera»; null para los chats que abre Bruno.
String? executionOriginText(String? originRole, String title) {
  final role = executionOriginRole(originRole, title);
  return role == null ? null : 'vía ${executionOriginLabels[role]}';
}

/// Título sin el prefijo viejo ni «Pedido de Bruno…» (Bridges sin migrar).
String executionDisplayTitle(String title) {
  if (!title.startsWith(_legacyPrefix)) return title;
  var rest = title.substring(_legacyPrefix.length);
  for (final label in executionOriginLabels.values) {
    if (rest.startsWith('$label · ')) {
      rest = rest.substring(label.length + 3);
      break;
    }
  }
  rest = rest.replaceFirst(_filler, '').trim();
  if (rest.isEmpty) return title;
  return rest[0].toUpperCase() + rest.substring(1);
}
