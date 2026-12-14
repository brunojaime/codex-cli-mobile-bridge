import 'package:codex_mobile_frontend/src/utils/text_search.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('encuentra nienfos-gestion con tildes, espacios y orden distinto', () {
    for (final query in [
      'gestion', 'gestión', 'GESTIÓN', 'nienfos gestión', 'Gestion Nienfos',
      'nienfos-gestion', 'nienfos_gestion', 'nienfosgestion', '  ', '',
    ]) {
      expect(matchesSearch(query, 'nienfos-gestion'), isTrue, reason: query);
    }
  });

  test('no encuentra lo que no corresponde', () {
    for (final query in ['gestiones', 'nienfos rd', 'patsa']) {
      expect(matchesSearch(query, 'nienfos-gestion'), isFalse, reason: query);
    }
  });

  test('normaliza igual que el backend', () {
    expect(searchKey('Peluquerías-Ñandú_2'), 'peluqueriasnandu2');
    expect(searchTerms(' Ñandú--gestión '), ['nandu', 'gestion']);
  });
}
