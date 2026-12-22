/// What is said aloud: the words, never the marks of the format (headings,
/// bold, bullets, tables, links).
String sanitizeTextForSpeech(String text) {
  return text
      .replaceAll(RegExp(r'```[\s\S]*?```'), ' ')
      .replaceAllMapped(
        RegExp(r'!?\[([^\]]+)\]\([^)]+\)'),
        (match) => match.group(1) ?? '',
      )
      .replaceAll(RegExp(r'<?https?://[^\s>)]+>?'), 'el enlace')
      .split('\n')
      .map(_speakableLine)
      .join('\n')
      .replaceAll(RegExp(r'\*\*|__|~~'), '')
      // *cursiva* and _cursiva_, but not 5*3 nor nombre_de_archivo.
      .replaceAll(RegExp(r'(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)'), '')
      .replaceAll('`', '')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim();
}

String _speakableLine(String raw) {
  final line = raw
      .replaceFirst(RegExp(r'^\s*(>\s?)+'), '')
      .replaceFirst(RegExp(r'^\s*#{1,6}\s+'), '')
      .replaceFirst(RegExp(r'^\s*[-*+•]\s+(\[[ xX]\]\s+)?'), '');
  // Table frame («|---|:--:|») or a rule («---»).
  if (RegExp(r'^\s*[|:\-\s*_]*$').hasMatch(line)) return '';
  if (!line.trimLeft().startsWith('|')) return line;
  final cells = line
      .split('|')
      .map((cell) => cell.trim())
      .where((cell) => cell.isNotEmpty)
      .join(', ');
  return RegExp(r'[.!?…:]$').hasMatch(cells) ? cells : '$cells.';
}

abstract class ReplySpeechPlayer {
  Future<void> setPlaybackSpeed(double speed);

  Future<bool> speak(String rawText);

  Future<void> stop();

  Future<void> dispose();
}
