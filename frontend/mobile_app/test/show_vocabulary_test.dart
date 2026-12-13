import 'package:flutter_test/flutter_test.dart';
import 'package:codex_mobile_frontend/src/models/show_vocabulary.dart';

List<String> _titles(ShowSuggestions? s) =>
    s == null ? <String>[] : s.items.map((i) => i.title).toList();

String _apply(String text, ShowSuggestions s, int index) =>
    text.substring(0, s.replaceStart) + s.items[index].insertText;

void main() {
  test('sin «mostr…» no sugiere nada', () {
    expect(showSuggestionsFor(''), isNull);
    expect(showSuggestionsFor('hacé lo de extras'), isNull);
    expect(showSuggestionsFor('/mostrame'), isNull);
    expect(showSuggestionsFor('mos'), isNull);
  });

  test('«most» ofrece a quién, en cualquier parte del mensaje', () {
    final s = showSuggestionsFor('hacé lo de extras y most');
    expect(s!.kind, ShowSuggestionKind.audience);
    expect(_titles(s), <String>['Mostrame', 'Mostrale al cliente', 'Mostranos']);
    expect(_apply('hacé lo de extras y most', s, 1),
        'hacé lo de extras y mostrale al cliente ');
  });

  test('«mostran» filtra a «Mostranos»', () {
    expect(_titles(showSuggestionsFor('Mostran')), <String>['Mostranos']);
  });

  test('después de «mostrame » ofrece las formas, con «parte»', () {
    final s = showSuggestionsFor('mostrame ');
    expect(s!.kind, ShowSuggestionKind.form);
    expect(s.heading, '¿Cómo te lo muestro?');
    expect(_titles(s).first, 'Parte');
    expect(_titles(s).length, 10);
    expect(_apply('mostrame ', s, 2), 'mostrame video');
  });

  test('al cliente no se le ofrece «parte»; tutorial y novedad avisan el límite', () {
    final s = showSuggestionsFor('mostrale al cliente ');
    expect(_titles(s), isNot(contains('Parte')));
    final novedad = s!.items.firstWhere((i) => i.title == 'Novedad');
    expect(novedad.note, 'Sólo proyectos a medida');
    expect(_titles(showSuggestionsFor('mostranos ')), isNot(contains('Parte')));
  });

  test('«mostrale » sin «al cliente» lo completa al elegir', () {
    final s = showSuggestionsFor('mostrale ');
    expect(s!.heading, '¿Cómo se lo muestro al cliente?');
    expect(_apply('mostrale ', s, 0), 'mostrale al cliente guía');
  });

  test('la palabra en curso filtra y sin tilde también vale', () {
    expect(_titles(showSuggestionsFor('mostrame gu')), <String>['Guía']);
    expect(_titles(showSuggestionsFor('mostrame vi')), <String>['Video']);
    expect(showSuggestionsFor('mostrame video'), isNull);
    expect(showSuggestionsFor('mostrame xyz'), isNull);
  });

  test('se pueden sumar formas: sin repetir y unidas con «y»', () {
    final s = showSuggestionsFor('mostrame video ');
    expect(_titles(s), isNot(contains('Video')));
    expect(_apply('mostrame video ', s!, 0), 'mostrame video y parte');
    final t = showSuggestionsFor('mostrame video y parte, ');
    expect(_titles(t), isNot(contains('Video')));
    expect(_titles(t), isNot(contains('Parte')));
    expect(_apply('mostrame video y parte, ', t!, 0),
        'mostrame video y parte, guía');
  });

  test('«antes y después» se elige entero y cuenta como elegida', () {
    final s = showSuggestionsFor('mostrame ');
    final i = s!.items.indexWhere((x) => x.title == 'Antes y después');
    final text = _apply('mostrame ', s, i);
    expect(text, 'mostrame antes y después');
    expect(_titles(showSuggestionsFor('$text ')), isNot(contains('Antes y después')));
  });

  test('si sigue escribiendo otra cosa, desaparece', () {
    expect(showSuggestionsFor('mostrame video cuando termines '), isNull);
  });

  test('pedido combinado: a mí y al cliente en el mismo mensaje', () {
    const text = 'hacé X; mostrame parte, y mostrale al cliente ';
    final s = showSuggestionsFor(text);
    expect(s!.heading, '¿Cómo se lo muestro al cliente?');
    expect(_titles(s), isNot(contains('Parte')));
  });
}
