// Vocabulario «mostrar» (decisión de Bruno, 13/12/2026).
//
// Quién:  «mostrame» (a Bruno) · «mostrale al cliente» · «mostranos» (a los dos).
// Cómo:   una palabra por forma (parte, guía, video, …).
// Cuándo: dentro del pedido («hacé X y mostrame video») se hace al terminar;
//         sola («mostrale al cliente guía») se aplica a la última tarea.
//
// El composer muestra estas opciones mientras se escribe. Esta clase sólo
// decide qué sugerir y qué texto insertar; no envía nada.

class ShowAudience {
  const ShowAudience({
    required this.id,
    required this.phrase,
    required this.title,
    required this.description,
  });

  final String id;

  /// Texto que se inserta, p. ej. «mostrale al cliente».
  final String phrase;
  final String title;
  final String description;
}

class ShowForm {
  const ShowForm({
    required this.word,
    required this.title,
    required this.description,
    this.onlyCustomProjects = false,
    this.audiences = const <String>{'me', 'client', 'both'},
  });

  /// Palabra clave que se inserta.
  final String word;
  final String title;
  final String description;

  /// Novedades y tutoriales dentro de la app: sólo en proyectos a medida.
  final bool onlyCustomProjects;
  final Set<String> audiences;
}

const List<ShowAudience> showAudiences = <ShowAudience>[
  ShowAudience(
    id: 'me',
    phrase: 'mostrame',
    title: 'Mostrame',
    description: 'A vos',
  ),
  ShowAudience(
    id: 'client',
    phrase: 'mostrale al cliente',
    title: 'Mostrale al cliente',
    description: 'Lo deja listo; mandarlo o activarlo necesita tu OK',
  ),
  ShowAudience(
    id: 'both',
    phrase: 'mostranos',
    title: 'Mostranos',
    description: 'A vos y al cliente',
  ),
];

const List<ShowForm> showForms = <ShowForm>[
  ShowForm(
    word: 'parte',
    title: 'Parte',
    description: 'Resumen con capturas, GIF y link (sólo para vos)',
    audiences: <String>{'me'},
  ),
  ShowForm(
    word: 'guía',
    title: 'Guía',
    description: 'Paso a paso con capturas marcadas',
  ),
  ShowForm(
    word: 'video',
    title: 'Video',
    description: 'Grabación del recorrido real',
  ),
  ShowForm(
    word: 'tutorial',
    title: 'Tutorial',
    description: 'Dentro de la app, en la biblioteca de tutoriales',
    onlyCustomProjects: true,
  ),
  ShowForm(
    word: 'novedad',
    title: 'Novedad',
    description: 'Aviso al entrar a la app, con capturas recuadradas',
    onlyCustomProjects: true,
  ),
  ShowForm(
    word: 'probar',
    title: 'Probar',
    description: 'Link directo a la pantalla, con ingreso listo',
  ),
  ShowForm(
    word: 'recorrido',
    title: 'Recorrido',
    description: 'Guiado en vivo sobre los botones reales de la app',
  ),
  ShowForm(
    word: 'demo',
    title: 'Demo',
    description: 'Entrar con datos de ejemplo',
  ),
  ShowForm(
    word: 'whatsapp',
    title: 'WhatsApp',
    description: 'Resumen corto con GIF o link',
  ),
  ShowForm(
    word: 'antes y después',
    title: 'Antes y después',
    description: 'Dos capturas lado a lado',
  ),
];

enum ShowSuggestionKind { audience, form }

class ShowSuggestionItem {
  const ShowSuggestionItem({
    required this.title,
    required this.description,
    required this.insertText,
    this.note,
  });

  final String title;
  final String description;

  /// Texto que reemplaza [ShowSuggestions.replaceStart]..cursor.
  final String insertText;
  final String? note;
}

class ShowSuggestions {
  const ShowSuggestions({
    required this.kind,
    required this.replaceStart,
    required this.items,
    required this.heading,
  });

  final ShowSuggestionKind kind;

  /// Posición en el texto desde donde se reemplaza hasta el cursor.
  final int replaceStart;
  final List<ShowSuggestionItem> items;
  final String heading;
}

String _fold(String value) {
  const from = 'áéíóúüÁÉÍÓÚÜ';
  const to = 'aeiouuAEIOUU';
  final buffer = StringBuffer();
  for (final rune in value.runes) {
    final char = String.fromCharCode(rune);
    final index = from.indexOf(char);
    buffer.write(index >= 0 ? to[index] : char);
  }
  return buffer.toString().toLowerCase();
}

// «mostrale» acepta «al cliente» opcional; si no lo escribió se completa.
final RegExp _audiencePattern = RegExp(
  r'(?:^|[\s,.;:¿¡(])(mostrame|mostranos|mostrale(?:\s+al\s+cliente)?)\s+',
  caseSensitive: false,
);

String _audienceIdFor(String verb) {
  final folded = _fold(verb);
  if (folded.startsWith('mostrame')) return 'me';
  if (folded.startsWith('mostranos')) return 'both';
  return 'client';
}

/// Sugerencias para el texto antes del cursor, o null si no corresponde.
ShowSuggestions? showSuggestionsFor(String textBeforeCursor) {
  final text = textBeforeCursor;
  if (text.isEmpty || text.startsWith('/')) return null;

  // 1) Elegir a quién: la palabra en curso es el comienzo de «mostr…».
  final wordMatch = RegExp(r'(\S+)$').firstMatch(text);
  if (wordMatch != null) {
    final word = _fold(wordMatch.group(1)!);
    if (word.length >= 4) {
      final matching = showAudiences
          .where((audience) => _fold(audience.phrase).startsWith(word))
          .toList();
      final exactVerb = matching.length == 1 &&
          _fold(matching.first.phrase.split(' ').first) == word;
      if (matching.isNotEmpty && !exactVerb) {
        return ShowSuggestions(
          kind: ShowSuggestionKind.audience,
          replaceStart: wordMatch.start,
          heading: '¿A quién se lo muestro?',
          items: matching
              .map(
                (audience) => ShowSuggestionItem(
                  title: audience.title,
                  description: audience.description,
                  insertText: '${audience.phrase} ',
                ),
              )
              .toList(),
        );
      }
    }
  }

  // 2) Elegir cómo: después de «mostrame » (y de formas ya elegidas, unidas
  //    por «, » o « y »), con la palabra en curso como filtro.
  final matches = _audiencePattern.allMatches(text).toList();
  if (matches.isEmpty) return null;
  final last = matches.last;
  final verb = last.group(1)!;
  final tail = text.substring(last.end);
  final audienceId = _audienceIdFor(verb);
  final needsClient =
      audienceId == 'client' && !_fold(verb).contains('cliente');

  // El resto tiene que ser: formas ya elegidas + separador + palabra parcial.
  final chosen = <String>{};
  var rest = tail;
  var partialStart = last.end;
  final formWords = showForms.map((form) => form.word).toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  while (true) {
    String? found;
    for (final word in formWords) {
      final folded = _fold(word);
      final candidate = _fold(rest);
      if (candidate.startsWith(folded)) {
        final after = rest.substring(word.length);
        final sep = RegExp(r'^(\s*,\s*|\s+y\s+|\s+)').firstMatch(after);
        if (sep != null && after.length >= sep.end) {
          found = word;
          chosen.add(folded);
          final consumed = word.length + sep.end;
          rest = rest.substring(consumed);
          partialStart += consumed;
          break;
        }
      }
    }
    if (found == null) break;
  }
  if (rest.contains(RegExp(r'\s'))) return null; // siguió escribiendo otra cosa
  final partial = _fold(rest);

  final options = showForms
      .where((form) => form.audiences.contains(audienceId))
      .where((form) => !chosen.contains(_fold(form.word)))
      .where((form) => partial.isEmpty || _fold(form.word).startsWith(partial))
      .toList();
  if (options.isEmpty) return null;
  // Palabra ya completa y única: no insistir.
  if (options.length == 1 && _fold(options.first.word) == partial) return null;

  final prefix = needsClient && chosen.isEmpty
      ? 'al cliente '
      : (chosen.isNotEmpty && !RegExp(r'(,\s*|\s+y\s+)$').hasMatch(text.substring(0, partialStart)) ? 'y ' : '');
  return ShowSuggestions(
    kind: ShowSuggestionKind.form,
    replaceStart: partialStart,
    heading: switch (audienceId) {
      'me' => '¿Cómo te lo muestro?',
      'client' => '¿Cómo se lo muestro al cliente?',
      _ => '¿Cómo se lo muestro a los dos?',
    },
    items: options
        .map(
          (form) => ShowSuggestionItem(
            title: form.title,
            description: form.description,
            insertText: '$prefix${form.word}',
            note: form.onlyCustomProjects ? 'Sólo proyectos a medida' : null,
          ),
        )
        .toList(),
  );
}
