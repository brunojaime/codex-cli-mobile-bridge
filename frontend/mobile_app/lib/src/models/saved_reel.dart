/// A reel Bruno saved on Instagram, to look at with the Ingeniera.
class SavedReel {
  const SavedReel({
    required this.code,
    required this.url,
    this.author = '',
    this.since,
    this.state = waiting,
    this.note = '',
    this.idea = '',
    this.busy = false,
  });

  factory SavedReel.fromJson(Map<String, dynamic> json) => SavedReel(
        code: json['code'] as String,
        url: json['url'] as String? ?? '',
        author: json['autor'] as String? ?? '',
        since: DateTime.tryParse(json['desde'] as String? ?? '')?.toLocal(),
        state: json['estado'] as String? ?? waiting,
        note: json['nota'] as String? ?? '',
        idea: json['idea'] as String? ?? '',
        busy: json['analizando'] == true,
      );

  static const String waiting = 'sin_analizar';
  static const String preparing = 'preparandose';
  static const String failed = 'no_se_pudo';
  static const String told = 'analizado';

  final String code;
  final String url;
  final String author;
  final DateTime? since;
  final String state;

  /// Why it could not be prepared.
  final String note;
  final String idea;

  /// The Ingeniera is on it right now.
  final bool busy;

  String get heading => author.isEmpty ? 'Reel' : '@$author';

  SavedReel copyWith({String? state, bool? busy}) => SavedReel(
      code: code,
      url: url,
      author: author,
      since: since,
      state: state ?? this.state,
      note: note,
      idea: idea,
      busy: busy ?? this.busy);
}

class ReelBoard {
  const ReelBoard(
      {this.waiting = const <SavedReel>[], this.told = const <SavedReel>[]});

  factory ReelBoard.fromJson(Map<String, dynamic> json) {
    List<SavedReel> read(String key) =>
        ((json[key] as List<dynamic>?) ?? const <dynamic>[])
            .map((r) => SavedReel.fromJson(r as Map<String, dynamic>))
            .toList();
    return ReelBoard(waiting: read('sin_analizar'), told: read('analizados'));
  }

  /// Not looked at yet, oldest first.
  final List<SavedReel> waiting;

  /// Already told, until Bruno decides or two days pass.
  final List<SavedReel> told;

  bool get isEmpty => waiting.isEmpty && told.isEmpty;

  ReelBoard update(String code, SavedReel Function(SavedReel) change) =>
      ReelBoard(
          waiting: waiting.map((r) => r.code == code ? change(r) : r).toList(),
          told: told);
}
