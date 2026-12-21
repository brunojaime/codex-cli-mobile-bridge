/// Búsqueda tolerante compartida por las listas de proyectos y chats.
///
/// Ignora mayúsculas, tildes, espacios, guiones y guiones bajos, y busca cada
/// palabra por separado: «nienfos gestión» encuentra `nienfos-gestion`.
/// Es el mismo criterio que `backend/app/domain/text_search.py`.
library;

const Map<String, String> _accents = {
  'á': 'a', 'à': 'a', 'ä': 'a', 'â': 'a', 'ã': 'a', 'å': 'a',
  'é': 'e', 'è': 'e', 'ë': 'e', 'ê': 'e',
  'í': 'i', 'ì': 'i', 'ï': 'i', 'î': 'i',
  'ó': 'o', 'ò': 'o', 'ö': 'o', 'ô': 'o', 'õ': 'o',
  'ú': 'u', 'ù': 'u', 'ü': 'u', 'û': 'u',
  'ñ': 'n', 'ç': 'c',
};

final RegExp _nonAlnum = RegExp(r'[^0-9a-z]+');

String _fold(String text) {
  final lower = text.toLowerCase();
  final buffer = StringBuffer();
  for (final rune in lower.runes) {
    final char = String.fromCharCode(rune);
    buffer.write(_accents[char] ?? char);
  }
  return buffer.toString();
}

/// Texto compacto: sin tildes, en minúsculas, sólo letras y números.
String searchKey(String text) => _fold(text).replaceAll(_nonAlnum, '');

/// Palabras de la búsqueda en forma compacta.
List<String> searchTerms(String query) =>
    _fold(query).split(_nonAlnum).where((term) => term.isNotEmpty).toList();

/// `true` si cada palabra de [query] aparece en [text]; vacía coincide siempre.
bool matchesSearch(String query, String text) {
  final terms = searchTerms(query);
  if (terms.isEmpty) return true;
  final haystack = searchKey(text);
  return terms.every(haystack.contains);
}
