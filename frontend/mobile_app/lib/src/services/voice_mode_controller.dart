import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:cross_file/cross_file.dart';
import 'package:flutter/foundation.dart';

import '../models/pending_permission.dart';
import '../models/run_overview.dart';
import '../models/chat_message.dart';
import '../models/saved_reel.dart';
import '../models/voice_mode.dart';
import 'reply_speech_player.dart' show sanitizeTextForSpeech;
import 'voice_activity.dart';

/// What the voice screen is doing right now.
enum VoicePhase { starting, listening, sending, thinking, speaking, paused, error }

/// How Bruno talks to the team: by voice or typing.
enum VoiceInputMode { voice, text }

/// How the team answers: read aloud or only written on screen.
enum VoiceOutputMode { listen, read }

/// One line of the written conversation shown on the screen.
class VoiceLine {
  VoiceLine(
      {required this.speaker,
      required this.text,
      this.roleId,
      this.jobId,
      this.noticeId,
      this.key,
      DateTime? createdAt,
      this.sessionId})
      : createdAt = createdAt ?? DateTime.now();

  static int _created = 0;

  /// The same line on screen, whatever happens around it.
  final int id = _created++;

  /// «Vos» or the role name.
  final String speaker;
  final String? roleId;
  final String? jobId;

  /// «¿Querés que la veamos?» about this result (semiautomático).
  final String? noticeId;

  /// The turn or notice it belongs to: the same line kept by the Bridge has
  /// the same key, so it never shows twice. Null until the Bridge answers.
  String? key;
  String text;

  /// Quick answers the role proposed when it asked for a decision (shown as
  /// buttons under the reply). Emptied once Bruno answers in any way.
  List<String> options = const <String>[];

  /// What the bubble of the agents' chat also shows.
  DateTime createdAt;
  String? sessionId;
  List<ChatMessageAttachment> attachments = const <ChatMessageAttachment>[];

  /// Bruno's: on its way to the Bridge.
  bool sending = false;

  /// Bruno's: it joined the task in progress.
  bool steered = false;

  /// pending | running | completed | failed | cancelled of its task (null: no
  /// task to tell about).
  String? jobStatus;
  String? activity;
  VoiceBubble? bubble;

  bool get fromBruno => roleId == null;
  bool get working => jobStatus == 'pending' || jobStatus == 'running';
}

/// What Bruno writes, attaches or records in the chat of a role.
class VoiceMessage {
  const VoiceMessage({
    this.text = '',
    this.files = const <XFile>[],
    this.voiceNote,
    this.roleId,
    this.output,
    this.ownChat = false,
    this.steer = false,
    this.clientId,
  });

  final String text;
  final List<XFile> files;

  /// Bruno talking (the Bridge transcribes it), not one more file.
  final XFile? voiceNote;
  final String? roleId;
  final String? output;
  final bool ownChat;

  /// If the role is working, it joins that task; else it is the next turn.
  final bool steer;

  /// The same submission again (a retry) is not sent twice.
  final String? clientId;
}

/// The Bridge said no: trying again would be the same.
class VoiceMessageRejected implements Exception {
  const VoiceMessageRejected(this.reason);
  final String reason;
  @override
  String toString() => reason;
}

const String voiceAttachmentsUnsupported =
    'Este Bridge todavía no acepta adjuntos en Equipo. Hay que actualizarlo.';

/// Microphone access the controller needs: record to a file and report level.
abstract class VoiceMicrophone {
  Future<bool> hasPermission();

  /// [overPlayback]: record while the app itself is speaking (barge-in), with
  /// the echo-cancelled voice-communication source and without taking audio
  /// focus away from the player.
  Future<void> start({bool overPlayback = false});
  Future<XFile?> stop();
  Future<void> cancel();

  /// Current input level in dBFS (about -160 silence … 0 loud).
  Future<double> level();
  Future<void> dispose();

  /// Whether this recording also captures raw PCM16 mono 16 kHz that can be
  /// streamed to the Bridge while Bruno talks.
  bool get livePcm => false;

  /// PCM captured since the last call (also after [stop]). With [keepLast]
  /// only that much of the newest audio is returned (the rest is dropped from
  /// the stream, not from the file [stop] returns).
  Uint8List takePcm({Duration? keepLast}) => Uint8List(0);

  /// Voice detector of the current recording (human voice vs noise, with an
  /// adaptive noise floor). Null: only [level] is known (volume threshold).
  VoiceActivityTracker? get activity => null;
}

/// Instant local «recibido» when Bruno stops talking: no network, no model.
abstract class VoiceCue {
  Future<void> received();
  Future<void> dispose();
}

class SilentVoiceCue implements VoiceCue {
  const SilentVoiceCue();
  @override
  Future<void> received() async {}
  @override
  Future<void> dispose() async {}
}

/// Remembers the last reply of each role Bruno saw, so what arrived while the
/// app was closed is marked as new.
abstract class VoiceReadStore {
  Future<Map<String, String>> read();
  Future<void> write(Map<String, String> keys);
}

class MemoryVoiceReadStore implements VoiceReadStore {
  Map<String, String> keys = const <String, String>{};
  @override
  Future<Map<String, String>> read() async => keys;
  @override
  Future<void> write(Map<String, String> value) async => keys = value;
}

/// [archiving]: closed here, the Bridge does not know yet. [hidden]: closed for
/// good, never shown again on this phone.
enum VoiceClosedList { archiving, hidden }

/// What Bruno closed in «Pendientes»: outlives the app being closed.
abstract class VoiceClosedStore {
  Future<Set<String>> read(VoiceClosedList list);
  Future<void> add(VoiceClosedList list, Iterable<String> ids);
  Future<void> remove(VoiceClosedList list, Iterable<String> ids);
}

class MemoryVoiceClosedStore implements VoiceClosedStore {
  final Map<VoiceClosedList, Set<String>> ids = <VoiceClosedList, Set<String>>{
    for (final list in VoiceClosedList.values) list: <String>{}
  };
  @override
  Future<Set<String>> read(VoiceClosedList list) async =>
      Set<String>.of(ids[list]!);
  @override
  Future<void> add(VoiceClosedList list, Iterable<String> more) async =>
      ids[list]!.addAll(more);
  @override
  Future<void> remove(VoiceClosedList list, Iterable<String> gone) async =>
      ids[list]!.removeAll(gone.toList());
}

/// The Bridge refused to archive it: trying again is useless.
class VoiceArchiveRejected implements Exception {}

/// Something Bruno just closed and can still bring back.
class ClosedCard {
  const ClosedCard(this.label,
      {this.result, this.place = 0, this.informed = const <String>[]});
  final String label;

  /// A result and where it was in the list; null: the informed notices.
  final VoiceResult? result;
  final int place;
  final List<String> informed;
}

/// Server calls used by the voice mode.
abstract class VoiceBackend {
  Future<List<VoiceRole>> roles();
  /// [continues]: job of the previous turn, cut at a pause, that this one
  /// completes (the Bridge joins both and drops the first reply).
  /// [voicedMs]: human voice the phone measured (only a metric).
  /// [ownChat]: Bruno only sees the chat of [roleId]: his words never answer
  /// a question another role left open in its own chat.
  /// [clientId]: the same for every attempt of one recording, so the Bridge
  /// answers with the turn it already has instead of a second one.
  Future<VoiceTurn> sendTurn(XFile audio,
      {String? roleId,
      String? output,
      String? continues,
      int? voicedMs,
      bool ownChat = false,
      String? clientId});

  /// A typed message: same roles, sessions and delegation as a spoken one.
  Future<VoiceTurn> sendText(String text,
          {String? roleId, String? output, bool ownChat = false}) =>
      Future<VoiceTurn>.error(UnsupportedError('voice text turn'));

  /// The composer of a role's chat: text, photos, files and voice notes.
  Future<VoiceTurn> sendMessage(VoiceMessage message) =>
      message.files.isEmpty && message.voiceNote == null
          ? sendText(message.text,
              roleId: message.roleId,
              output: message.output,
              ownChat: message.ownChat)
          : Future<VoiceTurn>.error(
              const VoiceMessageRejected(voiceAttachmentsUnsupported));

  /// Stop a task in progress.
  Future<void> cancelTask(String jobId) =>
      Future<void>.error(UnsupportedError('cancel task'));

  /// The last lines of each role's chat (or only [roleId]'s), newest last.
  /// Null: this Bridge does not keep them.
  Future<Map<String, List<VoiceHistoryItem>>?> history({String? roleId}) async =>
      null;

  /// Returns (status, response, latestActivity) for a job.
  Future<VoiceJobState> job(String jobId);
  Future<List<int>> speech(String text, {required String voice});

  /// Live audio: open a stream (null when the Bridge does not support it),
  /// append PCM chunks (returns the partial transcript so far) and finish it,
  /// which transcribes the whole utterance and submits the turn.
  Future<String?> openStream() async => null;
  Future<String?> appendStream(String streamId, Uint8List pcm) async => null;
  Future<VoiceTurn> finishStream(String streamId, Uint8List pcm,
          {String? roleId,
          String? output,
          String? continues,
          int? voicedMs,
          bool ownChat = false,
          String? clientId}) =>
      Future<VoiceTurn>.error(UnsupportedError('voice stream'));
  Future<void> cancelStream(String streamId) async {}

  /// Something Bruno said was discarded or lost on the phone: metrics only.
  Future<void> reportDrop(Map<String, Object?> metrics) async {}

  /// Results of executions, announced one at a time.
  Future<VoiceNotice?> nextNotice();
  Future<void> ackNotice(String noticeId);

  /// How far Bruno heard a reply that asked for it ([VoiceJobState.trackHeard]).
  Future<void> reportHeard(String jobId, int letters, {bool done = false}) async {}

  /// Pending results (unseen first). Empty on Bridges without executions.
  Future<List<VoiceResult>> results() async => const <VoiceResult>[];

  /// What an agent asked and waits for Bruno, on every machine.
  Future<PermissionBoard> permissions() async => const PermissionBoard();
  Future<bool> answerPermission(String id, InteractionDecision decision) async =>
      false;

  /// How results reach Bruno (kept by the Bridge). Null: not supported.
  Future<VoiceNoticeMode?> noticeMode() async => null;
  Future<void> setNoticeMode(VoiceNoticeMode mode) async {}

  /// The role that launched the execution looks at its result with Bruno.
  Future<VoiceTurn> openResult(String resultId,
          {String? text, String? via, String? output}) =>
      Future<VoiceTurn>.error(UnsupportedError('voice results'));
  Future<void> markResultSeen(String resultId) async {}

  /// Reels saved on Instagram, to look at with the Ingeniera. Empty on
  /// Bridges that do not watch them.
  Future<ReelBoard> reels() async => const ReelBoard();
  Future<VoiceTurn> openReel(String code, {String? output}) =>
      Future<VoiceTurn>.error(UnsupportedError('reels'));
  Future<void> retryReel(String code) async {}
}

/// The Bridge heard only silence or noise: no turn was sent to the role.
class VoiceNothingHeard implements Exception {
  const VoiceNothingHeard();
  @override
  String toString() => 'VoiceNothingHeard';
}

class VoiceJobState {
  const VoiceJobState({
    required this.status,
    this.response,
    this.activity,
    this.error,
    this.commentary = const <String>[],
    this.spokenText,
    this.options = const <String>[],
    this.bubble,
    this.trackHeard = false,
  });

  /// The summary of the whole team: the Bridge needs to know how much of it was
  /// heard, so what was cut stays pending.
  final bool trackHeard;

  /// Live activity for the bubble (null on older Bridges).
  final VoiceBubble? bubble;

  final String status;
  final String? response;
  final String? activity;
  final String? error;

  /// Texts the agent wrote so far (spoken as they arrive).
  final List<String> commentary;

  /// Everything the agent said so far, growing only at the end while it
  /// writes (null on Bridges without streaming): read sentence by sentence.
  final String? spokenText;

  /// Quick answers proposed by the role when it asks for a decision (only
  /// on completed replies; empty on older Bridges).
  final List<String> options;

  bool get isTerminal =>
      status == 'completed' || status == 'failed' || status == 'cancelled';
}

/// Plays one audio clip and completes when it ends (or is stopped).
abstract class VoiceSpeaker {
  Future<void> play(List<int> mp3Bytes);
  Future<void> stop();
  Future<void> dispose();
}

class VoiceVadSettings {
  const VoiceVadSettings({
    this.tick = const Duration(milliseconds: 100),
    this.speechThresholdDb = -38,
    this.minSpeech = const Duration(milliseconds: 300),
    this.endSilence = const Duration(milliseconds: 800),
    this.maxUtterance = const Duration(seconds: 90),
    this.idleRestart = const Duration(seconds: 45),
    this.bargeThresholdDb = -30,
    this.bargeMinSpeech = const Duration(milliseconds: 400),
    this.voiceEndSilence = const Duration(milliseconds: 550),
    this.continueWithin = const Duration(milliseconds: 3000),
  });

  final Duration tick;
  final double speechThresholdDb;
  final Duration minSpeech;
  final Duration endSilence;
  final Duration maxUtterance;
  final Duration idleRestart;

  /// Louder and longer than normal speech so the app's own voice (left over
  /// after echo cancellation) does not cut itself off.
  final double bargeThresholdDb;
  final Duration bargeMinSpeech;

  /// With the voice detector: pause after the last voice that ends the turn
  /// (the model itself adds ~0.1-0.2 s, so the turn leaves in under 1 s).
  final Duration voiceEndSilence;

  /// Bruno talks again this soon after a turn left (and before any of its
  /// reply was heard): it is the rest of the same sentence, cut at a pause.
  /// The pause that ends a turn ([voiceEndSilence]) stays short on purpose.
  final Duration continueWithin;
}

/// Bruno started a turn: a run of human voice, not a noise blip.
bool voiceTurnStarted(VoiceActivityTracker a, VoiceVadSettings vad) =>
    a.voiceRun >= vad.minSpeech || a.recentVoice >= vad.minSpeech;

/// Bruno stopped talking: no human voice for [VoiceVadSettings.voiceEndSilence]
/// (engine or room noise may go on; it is not voice).
bool voiceTurnEnded(VoiceActivityTracker a, VoiceVadSettings vad) =>
    a.voiced > Duration.zero && a.sinceVoice >= vad.voiceEndSilence;

/// One tick of barge-in over the app's own reply: human voice right now and
/// loud (what is left of the reply after echo cancellation is quieter). It
/// must hold for [VoiceVadSettings.bargeMinSpeech], tick after tick, exactly
/// like the volume rule before, so it never interrupts more than it did.
bool voiceBargeTick(VoiceActivityTracker a, VoiceVadSettings vad) =>
    a.talking && a.peakDb > vad.bargeThresholdDb;

class _PendingReply {
  _PendingReply(this.turn, this.sentAt, [this.seq = 0]);

  /// A task of an earlier visit Bruno just wrote to: what it had already said
  /// is not said again.
  bool resumed = false;

  /// Turn number (of its chat) when sent: buttons only if no newer turn
  /// started there since.
  final int seq;

  final VoiceTurn turn;
  final DateTime sentAt;
  bool announcedLong = false;
  int commentaryHeard = 0;
  final Set<String> spoken = <String>{};

  /// Characters of [VoiceJobState.spokenText] already queued to speak.
  int streamOffset = 0;
  int streamedSentences = 0;
}

/// Live upload of one utterance to the Bridge.
class _LiveStream {
  _LiveStream(this.gen, this.preRoll);

  /// Recording it belongs to: chunks of a newer recording never go here.
  final int gen;

  /// What was said before the voice was confirmed (the start of the phrase).
  Uint8List? preRoll;
  Future<String?>? opening;
  Future<void> upload = Future<void>.value();
  String? id;
  bool failed = false;
  bool dropped = false;
}

class _Utterance {
  _Utterance(this.role, this.text,
      {this.jobId, this.isAck = false, this.noticeId, this.firstAudio});

  final VoiceRole role;
  final String text;
  final String? jobId;
  final bool isAck;
  final String? noticeId;

  /// Synthesis started when the sentence arrived, while others still play.
  final Future<List<int>?>? firstAudio;
}

/// Complete sentences at the start of [text] and how many characters they
/// use. With [flush] (the agent finished) the rest counts as a sentence too.
(List<String>, int) takeSpeakableSentences(String text, {bool flush = false}) {
  final boundary = RegExp(r'[.!?…:;](?=\s)|\n');
  var end = 0;
  for (final match in boundary.allMatches(text)) {
    end = match.end;
  }
  if (flush) end = text.length;
  if (end == 0) return (const <String>[], 0);
  final sentences = text
      .substring(0, end)
      .split(RegExp(r'(?<=[.!?…:;])\s+|\n+'))
      .map((s) => s.trim())
      .where((s) => s.isNotEmpty)
      .toList();
  return (sentences, end);
}

String _speechKey(String text) =>
    text.toLowerCase().replaceAll(RegExp(r'[^a-z0-9áéíóúñü]+'), ' ').trim();

class VoiceModeController extends ChangeNotifier {
  VoiceModeController({
    required VoiceBackend backend,
    required VoiceMicrophone microphone,
    required VoiceSpeaker speaker,
    this.vad = const VoiceVadSettings(),
    this.pollInterval = const Duration(milliseconds: 300),
    this.streamEvery = const Duration(milliseconds: 700),
    VoiceCue cue = const SilentVoiceCue(),
    this.longTaskAfter = const Duration(seconds: 25),
    this.noticeEvery = const Duration(seconds: 5),
    this.announceNoticesOnStart = false,
    this.bargeIn = false,
    this.inputMode = VoiceInputMode.voice,
    this.outputMode = VoiceOutputMode.listen,
    this.initialRoleId,
    this.separateChats = true,
    this.readStore,
    VoiceClosedStore? closedStore,
    this.undoFor = const Duration(seconds: 7),
    bool startMuted = false,
  })  : muted = startMuted,
        _closedStore = closedStore ?? MemoryVoiceClosedStore(),
        _backend = backend,
        _microphone = microphone,
        _speaker = speaker,
        _cue = cue;

  final VoiceBackend _backend;
  final VoiceMicrophone _microphone;
  final VoiceSpeaker _speaker;
  final VoiceCue _cue;
  final VoiceVadSettings vad;
  final Duration pollInterval;

  /// How often live audio is uploaded while Bruno talks.
  final Duration streamEvery;
  final Duration longTaskAfter;
  final Duration noticeEvery;

  /// Opened from «Escuchar» on a notification: say the pending notice right
  /// away, before listening.
  final bool announceNoticesOnStart;

  /// Keep listening while speaking: when Bruno starts talking the reply stops
  /// and what he says becomes the next turn (like ChatGPT voice).
  final bool bargeIn;

  /// Role picked before starting (a call with «la Ingeniera» from the car).
  final String? initialRoleId;

  /// Equipo: one chat per role, kept by the Bridge. Off in the car call,
  /// which only has the current conversation.
  final bool separateChats;
  final VoiceReadStore? readStore;
  final VoiceClosedStore _closedStore;

  /// How long «Deshacer» stays after closing a card.
  final Duration undoFor;

  VoicePhase phase = VoicePhase.starting;
  List<VoiceRole> roles = const <VoiceRole>[];
  VoiceRole? activeRole;
  String? selectedRoleId;
  String? lastHeard;

  /// What Bruno is saying right now (live transcript), null when not talking.
  String? liveHeard;
  String? lastReply;
  String? statusText;
  double inputLevel = 0; // 0..1 for the orb animation
  /// Mic off: nothing is recorded until Bruno taps «Activar». Equipo opens
  /// muted from its button (he often only wants to look); car/notice open live.
  bool muted;
  VoiceInputMode inputMode;
  VoiceOutputMode outputMode;

  /// How results of executions reach Bruno.
  VoiceNoticeMode noticeMode = VoiceNoticeMode.semi;

  /// The Bridge supports executions and notice modes.
  bool resultsSupported = false;

  /// Pending results of executions (unseen first): the «Pendientes» list.
  List<VoiceResult> results = const <VoiceResult>[];

  /// What the summary already told lately (out of the count, still available).
  List<VoiceResult> toldResults = const <VoiceResult>[];

  /// The role the screen is on: the one Bruno picked, else who spoke last.
  String? get currentRoleId => selectedRoleId ?? activeRole?.id;

  /// Whose chat is on screen (another role may be talking meanwhile).
  VoiceRole? get currentRole =>
      roles.where((r) => r.id == currentRoleId).firstOrNull ?? activeRole;

  /// Permissions, questions and plans that wait for Bruno (oldest first).
  PermissionBoard permissions = const PermissionBoard();
  String? permissionsNote;

  /// Whether the last look worked; null before the first one.
  bool? permissionsKnown;
  int _permissionsAsk = 0;
  int _permissionsFrom = 0;
  final Set<String> _answeringPermissions = <String>{};
  bool isAnsweringPermission(String id) => _answeringPermissions.contains(id);

  Future<void> refreshPermissions() async {
    final asked = ++_permissionsAsk;
    try {
      final fresh = await _backend.permissions();
      await _closedReady;
      // An older look, or one from before the last tap, would bring back what was already answered.
      if (_disposed || asked < _permissionsFrom) return;
      _permissionsFrom = asked;
      permissions = fresh;
      permissionsKnown = true;
      if (fresh.waiting.isNotEmpty) resultsSupported = true;
      _notify();
    } catch (_) {
      // Keep what is on screen: not knowing is not «nothing waits».
      if (_disposed || asked < _permissionsFrom) return;
      permissionsKnown = false;
      _notify();
    }
  }

  /// Bruno's answer. The Bridge delivers it to the machine where it runs.
  Future<bool> answerPermission(
      PendingPermission item, InteractionDecision decision) async {
    if (_disposed || !_answeringPermissions.add(item.id)) return false;
    permissionsNote = null;
    _notify();
    var answered = false;
    try {
      answered = await _backend.answerPermission(item.id, decision);
      _permissionsFrom = ++_permissionsAsk;
      permissions = PermissionBoard(
          waiting: permissions.waiting.where((p) => p.id != item.id).toList(),
          informed: permissions.informed);
      if (!answered) permissionsNote = 'Ese pedido ya no esperaba respuesta.';
    } catch (_) {
      permissionsNote = 'No pude mandar la respuesta. Probá de nuevo.';
    } finally {
      _answeringPermissions.remove(item.id);
      _notify();
    }
    return answered;
  }

  /// Pending results of one role only (each role sees and opens its own).
  List<VoiceResult> resultsFor(String? roleId) => roleId == null
      ? results
      : results.where((r) => r.roleId == roleId).toList();

  List<VoiceResult> toldFor(String? roleId) =>
      toldResults.where((r) => roleId == null || r.roleId == roleId).toList();

  /// Who looks at the reels with Bruno.
  static const String reelsRoleId = 'ingeniera';
  ReelBoard reels = const ReelBoard();
  String? reelsNote;
  int _reelsAsk = 0;
  int _reelsFrom = 0;

  /// The reels that wait in the Pendientes of [roleId].
  int reelsFor(String? roleId) =>
      roleId == null || roleId == reelsRoleId ? reels.waiting.length : 0;

  Future<void> refreshReels() async {
    final asked = ++_reelsAsk;
    try {
      final fresh = await _backend.reels();
      if (_disposed || asked < _reelsFrom) return;
      _reelsFrom = asked;
      final known = reels.told.map((r) => r.code).toSet();
      final news = fresh.told.any((r) => !known.contains(r.code));
      reels = fresh;
      if (!fresh.isEmpty) resultsSupported = true;
      _notify();
      // She told it on her own: it is already written in her chat.
      if (news && _reelsSeen) unawaited(refreshChat(reelsRoleId));
      _reelsSeen = true;
    } catch (_) {
      // Keep what is on screen: not knowing is not «none left».
    }
  }

  bool _reelsSeen = false;

  /// Bruno picked one: the Ingeniera looks at it now, in her chat.
  Future<void> openReel(SavedReel reel) async {
    if (_disposed) return;
    reelsNote = null;
    _reelsFrom = ++_reelsAsk;
    reels = reels.update(reel.code, (r) => r.copyWith(busy: true));
    final from = selectedRoleId;
    final line = VoiceLine(
        speaker: 'Vos', text: 'Veamos: el reel de ${reel.heading}');
    _addLine(line, reelsRoleId);
    phase = VoicePhase.sending;
    statusText = 'Mandando…';
    _notify();
    try {
      final turn = await _backend.openReel(reel.code, output: _output);
      _accept(turn, said: line, from: from);
    } catch (_) {
      _removeLine(line);
      statusText = reelsNote = 'No pude abrir el reel, probá de nuevo';
    }
    unawaited(refreshReels());
    await _listen();
  }

  Future<void> retryReel(SavedReel reel) async {
    if (_disposed) return;
    reelsNote = null;
    _reelsFrom = ++_reelsAsk;
    reels = reels.update(
        reel.code, (r) => r.copyWith(state: SavedReel.preparing));
    _notify();
    try {
      await _backend.retryReel(reel.code);
    } catch (_) {
      reelsNote = 'No pude reintentar, probá de nuevo';
    }
    await refreshReels();
  }

  /// Pending results per role, every known role listed (zero included).
  Map<String, int> get pendingByRole {
    final counts = <String, int>{for (final r in roles) r.id: 0};
    if (reels.waiting.isNotEmpty) counts[reelsRoleId] = reelsFor(reelsRoleId);
    for (final r in results) {
      counts[r.roleId] = (counts[r.roleId] ?? 0) + 1;
    }
    return counts;
  }

  /// The written conversation of each role (newest last), in every mode.
  final Map<String, List<VoiceLine>> _chats = <String, List<VoiceLine>>{};
  static const int _keptLines = 80;

  /// The chat on screen: only what Bruno and this role told each other.
  List<VoiceLine> get lines =>
      List<VoiceLine>.unmodifiable(_chat(currentRoleId));

  List<VoiceLine> _chat(String? roleId) =>
      _chats.putIfAbsent(_chatKey(roleId), () => <VoiceLine>[]);
  String _chatKey(String? roleId) => separateChats ? roleId ?? '' : '';

  /// Turns started in each chat.
  final Map<String, int> _turnSeq = <String, int>{};

  /// Roles with something new Bruno did not see yet (not the pending count).
  final Set<String> _unread = <String>{};
  bool hasUnread(String roleId) => _unread.contains(roleId);

  /// Last reply seen of each role; null until read from the phone.
  Map<String, String>? _readKeys;

  /// Roles still answering a turn of an earlier visit to the screen.
  final Set<String> _awaiting = <String>{};

  /// Their replies, brought half written.
  final Set<String> _halfWritten = <String>{};
  DateTime? _lastAwaitingCheck;
  final Map<String, VoiceLine> _replyLines = <String, VoiceLine>{};

  bool get reading => outputMode == VoiceOutputMode.read;
  bool get typing => inputMode == VoiceInputMode.text;
  String? get _output => reading ? 'read' : null;

  final List<_PendingReply> _pending = <_PendingReply>[];
  final List<_Utterance> _queue = <_Utterance>[];
  Timer? _vadTimer;
  Timer? _pollTimer;
  bool _recording = false;
  bool _speechDetected = false;
  Duration _speechTime = Duration.zero;
  Duration _silenceTime = Duration.zero;
  Duration _recordTime = Duration.zero;
  bool _disposed = false;
  bool _speaking = false;
  bool _interrupted = false;
  bool _polling = false;
  bool _checkingNotice = false;
  DateTime? _lastNoticeCheck;
  DateTime? _lastResultsCheck;
  bool _checkingResults = false;
  final Set<String> _noticesQueued = <String>{};

  // Live audio stream of the current utterance.
  bool _streamSupported = true;
  _LiveStream? _stream;
  Duration _sinceUpload = Duration.zero;

  /// Recording number: bumps each time the microphone is restarted after a
  /// turn, so a late chunk never takes audio of the next recording.
  int _micGen = 0;

  /// A turn is being closed (microphone stopping): nothing reopens it yet.
  bool _closing = false;

  /// Turns on their way to the Bridge (the microphone already listens again).
  int _inFlight = 0;

  /// Last turn sent, when it left and whether any of its reply was heard.
  Future<VoiceTurn?>? _lastSubmit;
  DateTime? _lastTurnEndedAt;
  bool _lastReplyStarted = false;

  /// The utterance being recorded completes the previous turn.
  bool _continues = false;

  /// A continuation is on its way: the previous reply must not start.
  int _holdSpeech = 0;

  /// Replies replaced by a continuation: never spoken nor shown.
  final Set<String> _superseded = <String>{};

  int get pendingCount => _pending.length;

  /// What the Bridge takes in these chats (nothing on older ones).
  bool supports(String feature) =>
      roles.any((r) => r.features.contains(feature));

  /// [roleId] is working on something right now.
  bool isWorking(String? roleId) =>
      _pending.any((p) => p.turn.roleId == roleId) ||
      _awaiting.contains(roleId);

  Future<void> start() async {
    unawaited(refreshPermissions()); // Also without microphone.
    try {
      roles = await _backend.roles();
      activeRole = roles.firstWhere((r) => r.isDefault, orElse: () => roles.first);
      final initial = initialRoleId;
      if (initial != null && roles.any((r) => r.id == initial)) {
        selectedRoleId = initial;
        activeRole = roles.firstWhere((r) => r.id == initial);
      }
    } catch (_) {
      _fail('No pude conectar con el Bridge.');
      return;
    }
    if (!await _microphone.hasPermission()) {
      _fail('Necesito permiso de micrófono.');
      return;
    }
    try {
      final mode = await _backend.noticeMode();
      if (mode != null) {
        noticeMode = mode;
        resultsSupported = true;
      }
    } catch (_) {}
    // Closed last time and never sent: before the Bridge asks about it again.
    await _closedReady;
    if (_archiving.isNotEmpty) {
      await _sendArchives()
          .timeout(const Duration(seconds: 3), onTimeout: () {});
    }
    if (_disposed) return;
    unawaited(refreshResults());
    if (separateChats) unawaited(_openChats());
    _pollTimer = Timer.periodic(pollInterval, (_) => unawaited(_pollJobs()));
    if (announceNoticesOnStart) {
      await _checkNotice();
      if (_queue.isNotEmpty) return; // _drainSpeech listens when it ends.
    }
    await _listen();
  }

  void selectRole(String? roleId) {
    // Letting go of a role keeps its chat on screen.
    final shown = roleId ?? selectedRoleId;
    selectedRoleId = roleId;
    if (shown != null) {
      activeRole = roles.firstWhere((r) => r.id == shown, orElse: () => activeRole!);
    }
    _notify();
    if (roleId != null) unawaited(refreshChat(roleId));
  }

  // -- the chat of each role ------------------------------------------------

  Future<void> _openChats() async {
    try {
      _readKeys = Map<String, String>.of(await readStore?.read() ?? const {});
    } catch (_) {
      _readKeys = <String, String>{};
    }
    await refreshChat();
  }

  /// Bring what the Bridge keeps of [roleId]'s chat (every role: null).
  Future<void> refreshChat([String? roleId]) async {
    if (!separateChats || _disposed) return;
    final Map<String, List<VoiceHistoryItem>>? chats;
    try {
      chats = await _backend.history(roleId: roleId);
    } catch (_) {
      return; // What is on screen stays; the next visit tries again.
    }
    if (chats == null || _disposed) return; // Older Bridge.
    chats.forEach(_mergeChat);
    _notify();
  }

  /// Put the kept lines in the chat without repeating (nor moving away) the
  /// ones that came live.
  void _mergeChat(String roleId, List<VoiceHistoryItem> items) {
    final chat = _chat(roleId);
    final live = <String, VoiceLine>{
      for (final line in chat)
        if (line.key != null) line.key!: line,
    };
    final speaker =
        roles.where((r) => r.id == roleId).firstOrNull?.name ?? roleId;
    final merged = <VoiceLine>[];
    var awaiting = false;
    VoiceHistoryItem? last;
    var lastIsFresh = false;
    for (final item in items) {
      final jobId = item.jobId;
      if (jobId != null && _superseded.contains(jobId)) continue;
      final waiting = _pending.any((p) => p.turn.jobId == jobId);
      if (item.pending && !waiting) awaiting = true;
      var line = live[item.key];
      if (line == null) {
        if (item.text.isEmpty && item.bubble == null) continue;
        line = VoiceLine(
          speaker: item.fromBruno ? 'Vos' : speaker,
          text: item.text,
          roleId: item.fromBruno ? null : roleId,
          jobId: jobId,
          noticeId: item.noticeId,
          key: item.key,
        );
      } else if (!item.fromBruno &&
          !waiting &&
          !_replyLines.containsKey(jobId) &&
          item.text.isNotEmpty) {
        line.text = item.text; // It was brought half written.
      }
      line
        ..createdAt = item.at ?? line.createdAt
        ..sessionId = item.sessionId ?? line.sessionId
        ..steered = item.steered || line.steered;
      if (item.attachments.isNotEmpty) line.attachments = item.attachments;
      if (!item.fromBruno && jobId != null && !waiting) {
        line
          ..jobStatus = item.status
          ..activity = null
          ..bubble = item.bubble ?? line.bubble;
      }
      final fresh = !live.containsKey(item.key) ||
          (_halfWritten.contains(item.key) && !item.pending);
      if (item.key != null) {
        item.pending && !waiting
            ? _halfWritten.add(item.key!)
            : _halfWritten.remove(item.key);
      }
      lastIsFresh = fresh;
      merged.add(line);
      last = item;
    }
    // Live lines the Bridge does not list go where they were.
    final known = merged.toSet();
    final first = chat.where(known.contains).firstOrNull;
    VoiceLine? before;
    for (final line in chat) {
      if (known.contains(line)) {
        before = line;
      } else if (before != null) {
        merged.insert(merged.indexOf(before) + 1, line);
        before = line;
      } else if (first != null) {
        merged.insert(merged.indexOf(first), line);
      } else {
        merged.add(line);
      }
    }
    // The question still open keeps its buttons, unless answered just now.
    final end = merged.lastOrNull;
    if (last != null &&
        end != null &&
        end.key != null &&
        end.key == last.key &&
        !end.fromBruno &&
        lastIsFresh) {
      end.options = last.noticeId != null
          ? const <String>[noticeYes, noticeNo]
          : List<String>.unmodifiable(last.options);
    }
    chat
      ..clear()
      ..addAll(merged);
    _trim(chat);
    awaiting ? _awaiting.add(roleId) : _awaiting.remove(roleId);
    _checkRead(roleId);
  }

  /// The last finished reply of [roleId] in its chat.
  String? _lastReplyKey(String roleId) {
    for (final line in _chat(roleId).reversed) {
      final key = line.key;
      if (key == null || line.fromBruno || line.jobId == null) continue;
      if (_halfWritten.contains(key)) continue;
      if (_pending.any((p) => p.turn.jobId == line.jobId)) continue;
      return key;
    }
    return null;
  }

  /// Mark a reply that arrived while Bruno was away (app closed, another
  /// device). The first time on this phone everything counts as seen.
  void _checkRead(String roleId) {
    final read = _readKeys;
    if (read == null || roleId == currentRoleId) return;
    final latest = _lastReplyKey(roleId) ?? '';
    if (!read.containsKey(roleId)) {
      read[roleId] = latest;
      _saveRead();
    } else if (latest.isNotEmpty && read[roleId] != latest) {
      _unread.add(roleId);
    }
  }

  /// The chat on screen has been seen.
  void _markSeen() {
    final roleId = currentRoleId;
    if (!separateChats || roleId == null) return;
    _unread.remove(roleId);
    final read = _readKeys;
    if (read == null) return;
    final latest = _lastReplyKey(roleId);
    if (latest == null || read[roleId] == latest) return;
    read[roleId] = latest;
    _saveRead();
  }

  void _saveRead() {
    final store = readStore;
    if (store == null) return;
    unawaited(store
        .write(Map<String, String>.of(_readKeys!))
        .catchError((Object _) {}));
  }

  /// Something new in the chat of a role that is not on screen.
  void _markNew(String roleId) {
    if (separateChats && roleId != currentRoleId) _unread.add(roleId);
  }

  /// A turn sent before (screen closed meanwhile) is still being answered:
  /// its reply is written in the chat when it is ready.
  Future<void> _checkAwaiting() async {
    if (_awaiting.isEmpty) return;
    final now = DateTime.now();
    if (_lastAwaitingCheck != null &&
        now.difference(_lastAwaitingCheck!) < noticeEvery) {
      return;
    }
    _lastAwaitingCheck = now;
    for (final roleId in _awaiting.toList()) {
      await refreshChat(roleId);
    }
  }

  /// A line of Bruno (or of the role) once the Bridge said whose turn it is:
  /// it goes to that role's chat, once.
  void _settleLine(VoiceLine line, String roleId, String key) {
    final chat = _chat(roleId);
    if (chat.any((l) => l.key == key && !identical(l, line))) {
      _removeLine(line); // The Bridge's copy got here first.
      return;
    }
    line.key = key;
    if (chat.contains(line)) return;
    _removeLine(line);
    _addLine(line, roleId);
  }

  void _removeLine(VoiceLine line) {
    for (final chat in _chats.values) {
      chat.remove(line);
    }
  }

  Future<void> setInputMode(VoiceInputMode mode) async {
    if (mode == inputMode) return;
    inputMode = mode;
    if (mode == VoiceInputMode.text) {
      await _stopListening(discard: true);
      if (!_speaking) {
        phase = _pending.isEmpty ? VoicePhase.paused : VoicePhase.thinking;
        statusText = _pending.isEmpty ? 'Escribí tu mensaje' : _thinkingText();
      }
      _notify();
    } else if (_speaking) {
      await _startBargeListening();
    } else {
      await _listen();
    }
  }

  Future<void> setOutputMode(VoiceOutputMode mode) async {
    if (mode == outputMode) return;
    outputMode = mode;
    if (mode == VoiceOutputMode.read) {
      // What was about to be said is already written: stop talking.
      for (final u in _queue) {
        final noticeId = u.noticeId;
        if (noticeId != null) {
          unawaited(_backend.ackNotice(noticeId).catchError((_) {}));
        }
      }
      _queue.clear();
      // The rest is on screen now: it counts as told.
      for (final jobId in _heard.keys.toList()) {
        _reportHeard(jobId, letters: _allHeard, done: true);
      }
      if (_speaking) {
        _interrupted = true;
        await _speaker.stop();
      }
    }
    _notify();
  }

  /// Letters of each summary already said aloud (only replies that ask for it).
  final Map<String, int> _heard = <String, int>{};
  static const int _allHeard = 100000;

  static int _lettersOf(String text) =>
      RegExp(r'[\p{L}\p{N}]', unicode: true).allMatches(text).length;

  void _reportHeard(String jobId, {required int letters, bool done = false}) {
    if (done) {
      _heard.remove(jobId);
    } else {
      _heard[jobId] = letters;
    }
    unawaited(
        _backend.reportHeard(jobId, letters, done: done).catchError((_) {}));
  }

  /// Automático, semiautomático o manual (kept by the Bridge).
  Future<void> setNoticeMode(VoiceNoticeMode mode) async {
    if (mode == noticeMode) return;
    final previous = noticeMode;
    noticeMode = mode;
    _notify();
    try {
      await _backend.setNoticeMode(mode);
    } catch (_) {
      noticeMode = previous;
      statusText = 'No pude cambiar el modo de avisos';
      _notify();
    }
  }

  /// Reload the pending list now (also every few seconds while open).
  Future<void> refreshResults() async {
    unawaited(refreshPermissions());
    unawaited(refreshReels());
    if (_checkingResults || _disposed) return;
    _checkingResults = true;
    _lastResultsCheck = DateTime.now();
    try {
      await _closedReady;
      final asked = ++_resultsAsk;
      final all = await _backend.results();
      // Closed here, maybe after this look left.
      final fresh = all.where((r) =>
          !_archiving.contains(r.id) && (_archivedAt[r.id] ?? 0) < asked);
      results = fresh.where((r) => !r.seen).toList();
      toldResults = fresh
          .where((r) => r.seen && r.toldAt != null && !_hidden.contains(r.id))
          .toList();
      unawaited(_sendArchives());
      if (all.isNotEmpty) resultsSupported = true;
      _notify();
    } catch (_) {
      // Older Bridges: no list.
    } finally {
      _checkingResults = false;
    }
  }

  /// Bruno opens a pending result from the list, optionally saying what to do.
  Future<void> openResult(VoiceResult result, {String? text}) async {
    if (_disposed) return;
    final asked = text?.trim() ?? '';
    results = results.where((r) => r.id != result.id).toList();
    final from = selectedRoleId;
    final line = VoiceLine(
        speaker: 'Vos',
        text: asked.isEmpty ? 'Ver: ${result.heading}' : asked);
    _addLine(line, result.roleId);
    phase = VoicePhase.sending;
    statusText = 'Mandando…';
    _notify();
    try {
      final turn = await _backend.openResult(result.id,
          text: asked.isEmpty ? null : asked, via: 'manual', output: _output);
      _accept(turn, said: line, from: from);
    } catch (_) {
      statusText = 'No pude abrirlo, probá de nuevo';
      unawaited(refreshResults());
    }
    await _listen();
  }

  // -- closing cards ----------------------------------------------------------
  // The Bridge cannot reopen what was archived, so it is told when «Deshacer»
  // is over. Meanwhile (or without connection) the phone remembers it: closing
  // the app or a failed call never loses it.

  final Set<String> _archiving = <String>{};
  final Set<String> _hidden = <String>{};
  late final Future<void> _closedReady = _readClosed();
  final List<ClosedCard> _undoable = <ClosedCard>[];
  Timer? _undoTimer;
  bool _sendingArchives = false;
  int _resultsAsk = 0;

  /// The last look at the list that may still bring an archived result.
  final Map<String, int> _archivedAt = <String, int>{};

  /// What «Deshacer» brings back now (null: nothing), and how many there are.
  ClosedCard? get lastClosed => _undoable.lastOrNull;
  int get undoableCount => _undoable.length;

  /// Closed cards that did not reach the Bridge; it keeps trying.
  int unsentArchives = 0;

  /// The Bridge refused to archive something and it is back on the list.
  String? archiveNote;

  /// Agents that went on without an answer, minus the ones Bruno dismissed.
  List<PendingPermission> get informed =>
      permissions.informed.where((p) => !_hidden.contains(p.id)).toList();

  Future<void> _readClosed() async {
    try {
      _archiving.addAll(await _closedStore.read(VoiceClosedList.archiving));
      _hidden.addAll(await _closedStore.read(VoiceClosedList.hidden));
    } catch (_) {}
  }

  void _remember(Future<void> change) => unawaited(change.catchError((_) {}));

  /// Archive a result without discussing it; «Deshacer» brings it back.
  void archiveResult(VoiceResult result) {
    final place = results.indexWhere((r) => r.id == result.id);
    if (_disposed || place < 0 || !_archiving.add(result.id)) return;
    results = results.where((r) => r.id != result.id).toList();
    _remember(_closedStore.add(VoiceClosedList.archiving, <String>[result.id]));
    _closed(ClosedCard(result.heading, result: result, place: place));
  }

  /// The notices that ask for nothing: these do not come back, new ones show.
  void dismissInformed() {
    final ids = informed.map((p) => p.id).toList();
    if (_disposed || ids.isEmpty) return;
    _hidden.addAll(ids);
    _remember(_closedStore.add(VoiceClosedList.hidden, ids));
    _closed(ClosedCard('Siguió sin tu respuesta', informed: ids));
  }

  void _closed(ClosedCard card) {
    archiveNote = null;
    _undoable.add(card);
    _waitUndo();
    _notify();
  }

  void _waitUndo() {
    _undoTimer?.cancel();
    if (_undoable.isEmpty) return;
    _undoTimer = Timer(undoFor, () {
      _undoable.clear();
      _notify();
      unawaited(_sendArchives());
    });
  }

  /// Bring back the last one closed. Tapping again, the one before.
  ClosedCard? undoClose() {
    if (_disposed || _undoable.isEmpty) return null;
    final card = _undoable.removeLast();
    final result = card.result;
    if (result == null) {
      _hidden.removeAll(card.informed);
      _remember(_closedStore.remove(VoiceClosedList.hidden, card.informed));
    } else {
      _archiving.remove(result.id);
      _remember(
          _closedStore.remove(VoiceClosedList.archiving, <String>[result.id]));
      results = <VoiceResult>[...results]
        ..insert(math.min(card.place, results.length), result);
    }
    _waitUndo();
    _notify();
    return card;
  }

  Future<void> _sendArchives() async {
    if (_sendingArchives) return;
    _sendingArchives = true;
    final before = (unsentArchives, archiveNote);
    var failed = false;
    try {
      while (!failed) {
        final undoable = _undoable.map((c) => c.result?.id).toSet();
        final id =
            _archiving.where((id) => !undoable.contains(id)).firstOrNull;
        if (id == null) break;
        var archived = true;
        try {
          // A Bridge that hangs must not stop the ones that follow.
          await _backend
              .markResultSeen(id)
              .timeout(const Duration(seconds: 20));
        } on VoiceArchiveRejected {
          archived = false;
          archiveNote = 'No se pudo archivar. Volvió a la lista.';
        } catch (_) {
          failed = true;
          break;
        }
        _archiving.remove(id);
        _remember(_closedStore.remove(VoiceClosedList.archiving, <String>[id]));
        if (!archived) {
          unawaited(refreshResults());
          continue;
        }
        _archivedAt[id] = _resultsAsk;
        // Told by the summary too: it does not come back as «Ya te lo conté».
        _hidden.add(id);
        _remember(_closedStore.add(VoiceClosedList.hidden, <String>[id]));
      }
    } finally {
      _sendingArchives = false;
    }
    unsentArchives = failed
        ? _archiving.length - _undoable.where((c) => c.result != null).length
        : 0;
    if (before != (unsentArchives, archiveNote)) _notify();
  }

  /// The latest reply on screen that offers quick answers (null if none is
  /// open).
  VoiceLine? get decisionLine =>
      lines.where((l) => l.options.isNotEmpty).lastOrNull;

  /// Bruno taps a quick answer: exactly as if he said or typed that text, to
  /// the role that asked (the Bridge still checks it is an explicit order).
  Future<void> chooseOption(VoiceLine line, String option) async {
    if (_disposed || !line.options.contains(option)) return;
    final asking = line.roleId;
    final offered = line.options;
    _clearOptions(asking);
    if (_speaking) {
      _interrupted = true;
      _queue.clear();
      await _speaker.stop();
    }
    final noticeId = line.noticeId;
    if (noticeId != null && option == noticeYes) {
      // Same as saying «sí» to the offer, also after its few minutes.
      final from = selectedRoleId;
      final said = VoiceLine(speaker: 'Vos', text: option);
      _addLine(said, asking);
      phase = VoicePhase.sending;
      statusText = 'Mandando…';
      _notify();
      try {
        final turn = await _backend.openResult(noticeId,
            via: 'semi', output: _output);
        results = results.where((r) => r.id != noticeId).toList();
        _accept(turn, said: said, from: from);
      } catch (_) {
        statusText = 'No pude abrirlo, probá de nuevo';
        unawaited(refreshResults());
      }
      await _listen();
      return;
    }
    // An answer, never a remark on what the role is doing now.
    if (!await sendText(option,
            roleId: asking ?? selectedRoleId, steer: false) &&
        !_disposed) {
      line.options = offered; // It did not go: he can tap it again.
      _notify();
    }
  }

  /// Quick answers to «¿Querés que la veamos?».
  static const String noticeYes = 'Sí, veamos';
  static const String noticeNo = 'Ahora no';

  /// The open question of this chat is answered (others keep theirs).
  void _clearOptions(String? roleId) {
    for (final line in _chat(roleId)) {
      if (line.options.isNotEmpty) line.options = const <String>[];
    }
  }

  /// Submissions that failed: the same one again keeps its id, so if the
  /// Bridge had got it after all it is not repeated.
  final Map<String, String> _unsent = <String, String>{};
  final math.Random _random = math.Random();

  String _clientId(String what) => _unsent.putIfAbsent(what, _newClientId);

  String _newClientId() => 'equipo-${DateTime.now().microsecondsSinceEpoch}-'
      '${_random.nextInt(1 << 32)}';

  /// One automatic retry when this Bridge recognises a repeated submission.
  Future<VoiceTurn> _deliver(VoiceMessage message) async {
    try {
      return await _backend.sendMessage(message);
    } on VoiceMessageRejected {
      rethrow;
    } on VoiceNothingHeard {
      rethrow;
    } catch (_) {
      if (!supports('steering')) rethrow;
      await Future<void>.delayed(retryDelay);
      if (_disposed) rethrow;
      return _backend.sendMessage(message);
    }
  }

  /// Send photos, files or a voice note. Null when it went; otherwise why not
  /// (the composer keeps the draft).
  Future<String?> sendFiles(
      {String text = '',
      List<XFile> files = const <XFile>[],
      XFile? voiceNote}) async {
    if (_disposed) return 'Se cerró Equipo';
    final from = selectedRoleId;
    final ownChat = separateChats && from != null;
    final what = <String>[
      from ?? '',
      text.trim(),
      for (final file in files) '${file.path}/${file.name}',
      if (voiceNote != null) voiceNote.path,
    ].join('|');
    phase = VoicePhase.sending;
    statusText = 'Mandando…';
    _notify();
    String? problem;
    try {
      final turn = files.isEmpty &&
              voiceNote != null &&
              text.trim().isEmpty &&
              !supports('attachments')
          ? await _backend.sendTurn(voiceNote,
              roleId: from, output: _output, ownChat: ownChat)
          : await _deliver(VoiceMessage(
              text: text.trim(),
              files: files,
              voiceNote: voiceNote,
              roleId: from,
              output: _output,
              ownChat: ownChat,
              steer: separateChats,
              clientId: _clientId(what)));
      _unsent.remove(what);
      if (_disposed) return null;
      final said = files.isEmpty ? turn.transcript : turn.message;
      _accept(turn,
          said: VoiceLine(speaker: 'Vos', text: said.trim()), from: from);
    } on VoiceNothingHeard {
      _unsent.remove(what);
      problem = 'No escuché nada';
    } on VoiceMessageRejected catch (error) {
      _unsent.remove(what);
      problem = error.reason;
    } catch (_) {
      problem = 'No pude mandarlo, probá de nuevo';
    }
    if (_disposed) return problem;
    await _listen();
    if (problem != null) {
      statusText = problem;
      _notify();
    }
    return problem;
  }

  /// Bruno is recording a voice note: nobody talks over it.
  Future<void> beginNote() async {
    _holdSpeech++;
    if (_speaking) {
      _interrupted = true;
      _queue.clear();
      await _speaker.stop();
    }
  }

  void endNote() {
    if (_holdSpeech > 0) _holdSpeech--;
    if (!_disposed && _queue.isNotEmpty && !_speaking && !_speechDetected) {
      unawaited(_drainSpeech());
    }
  }

  final Set<String> _stopped = <String>{};

  /// «Cancelar» on the bubble of a task in progress.
  Future<void> cancelTask(String jobId) async {
    _stopped.add(jobId);
    try {
      await _backend.cancelTask(jobId);
    } catch (_) {
      _stopped.remove(jobId);
      statusText = 'No pude frenarlo, probá de nuevo';
      _notify();
    }
  }

  /// Send a typed message to the team. False when it did not go (the text
  /// goes back to the composer). [steer]: if the role is working, it joins
  /// the task in progress.
  Future<bool> sendText(String raw, {String? roleId, bool steer = true}) async {
    final text = raw.trim();
    if (text.isEmpty || _disposed) return false;
    phase = VoicePhase.sending;
    statusText = 'Mandando…';
    final from = selectedRoleId;
    final to = roleId ?? from;
    final line = VoiceLine(speaker: 'Vos', text: text)..sending = true;
    final what = '${to ?? ''}|$text';
    var sent = true;
    // On screen at once; if the Bridge gives it to another role it moves.
    _addLine(line, to ?? currentRoleId);
    _notify();
    try {
      final turn = await _deliver(VoiceMessage(
          text: text,
          roleId: to,
          output: _output,
          ownChat: separateChats && to != null,
          steer: steer && separateChats,
          clientId: _clientId(what)));
      _unsent.remove(what);
      if (_disposed) return true;
      _accept(turn, said: line, from: from);
    } catch (error) {
      sent = false;
      if (error is VoiceMessageRejected) _unsent.remove(what);
      if (_disposed) return false;
      _removeLine(line);
    }
    await _listen();
    if (!sent) {
      statusText = 'No pude mandarlo, probá de nuevo';
      _notify();
    }
    return sent;
  }

  void _addLine(VoiceLine line, String? roleId) {
    final chat = _chat(roleId)..add(line);
    _trim(chat);
  }

  void _trim(List<VoiceLine> chat) {
    if (chat.length > _keptLines) {
      chat.removeRange(0, chat.length - _keptLines);
    }
  }

  /// A turn was accepted by the Bridge: remember it and wait for the reply.
  /// [said] is Bruno's line of this turn (null: the role talks on its own)
  /// and [from] the role he had picked when he sent it.
  void _accept(VoiceTurn turn, {VoiceLine? said, String? from}) {
    if (turn.steered) {
      _acceptSteer(turn, said, from);
      return;
    }
    // Bruno answered (or a new turn started): the open question's buttons go.
    _clearOptions(turn.roleId);
    final chat = _chatKey(turn.roleId);
    final seq = (_turnSeq[chat] ?? 0) + 1;
    _turnSeq[chat] = seq;
    lastHeard = turn.transcript;
    activeRole = _roleFor(turn);
    if (said != null) {
      said
        ..sending = false
        ..sessionId = turn.sessionId
        ..attachments = turn.attachments;
      _settleLine(
          said, turn.roleId, voiceTurnKey(turn.jobId, fromBruno: true));
      // He named another role («Tesorero, …») or answered its question: his
      // words are in that chat, so the screen goes there with him.
      _followTurn(turn, from);
    }
    if (_pending.any((p) => p.turn.jobId == turn.jobId)) return;
    final pending = _PendingReply(turn, DateTime.now(), seq);
    _pending.add(pending);
    statusText = _thinkingText();
    if (separateChats && supports('rich')) {
      // Its bubble at once, with what it is doing.
      _writeReply(pending, activeRole!, '',
          state: const VoiceJobState(status: 'pending', bubble: VoiceBubble()));
    }
  }

  void _followTurn(VoiceTurn turn, String? from) {
    if (separateChats &&
        from != null &&
        from == selectedRoleId &&
        turn.roleId != from) {
      selectedRoleId = turn.roleId;
    }
  }

  /// What Bruno said joined the task in progress: its reply (one bubble) goes
  /// on below his words.
  void _acceptSteer(VoiceTurn turn, VoiceLine? said, String? from) {
    _clearOptions(turn.roleId);
    lastHeard = turn.transcript;
    activeRole = _roleFor(turn);
    if (said != null) {
      said
        ..sending = false
        ..steered = true
        ..sessionId = turn.sessionId;
      _settleLine(said, turn.roleId,
          'm:${turn.messageId ?? '${turn.jobId}-${said.id}'}');
      _followTurn(turn, from);
    }
    final chat = _chat(turn.roleId);
    final key = voiceTurnKey(turn.jobId, fromBruno: false);
    final reply = chat.where((l) => l.key == key).firstOrNull;
    if (reply != null) {
      chat
        ..remove(reply)
        ..add(reply);
    }
    if (!_pending.any((p) => p.turn.jobId == turn.jobId)) {
      // Asked in an earlier visit to the screen: wait for it here from now on.
      _pending.add(_PendingReply(
          turn, DateTime.now(), _turnSeq[_chatKey(turn.roleId)] ?? 0)
        ..resumed = true
        ..announcedLong = true);
      _awaiting.remove(turn.roleId);
    }
    statusText = _thinkingText();
  }

  /// Keep the written reply of a job up to date (all the agent said so far).
  void _writeReply(_PendingReply pending, VoiceRole role, String text,
      {VoiceJobState? state}) {
    final clean = text.trim();
    final bubble = separateChats ? state?.bubble : null;
    if (clean.isEmpty && bubble == null) return;
    final jobId = pending.turn.jobId;
    final key = voiceTurnKey(jobId, fromBruno: false);
    var line = _replyLines[jobId] ??
        _chat(role.id).where((l) => l.key == key).firstOrNull;
    if (line == null) {
      line = VoiceLine(
          speaker: role.name,
          text: '',
          roleId: role.id,
          jobId: jobId,
          key: key,
          sessionId: pending.turn.sessionId);
      _addLine(line, role.id);
    }
    _replyLines[jobId] = line;
    if (state != null) {
      line
        ..jobStatus = state.status
        ..activity = state.activity
        ..bubble = bubble ?? line.bubble;
      final asked = voiceTurnKey(jobId, fromBruno: true);
      for (final said in _chat(role.id).where((l) => l.key == asked)) {
        said.jobStatus = state.isTerminal || !separateChats ? null : state.status;
      }
    }
    if (clean.isEmpty) return;
    if (line.text.isEmpty) _markNew(role.id);
    line.text = clean;
    if (reading) lastReply = clean;
  }

  /// Silence the mic without sending what was being said (e.g. role change).
  Future<void> mute() async {
    if (muted) return;
    muted = true;
    if (_recording && _speechDetected) _reportDrop('muted_while_talking');
    await _stopListening(discard: true);
    if (!_speaking) {
      phase = VoicePhase.paused;
      statusText = _pausedText();
    }
    _notify();
  }

  /// Open the mic (car mode): same as tapping «Activar».
  Future<void> unmute() async {
    if (!muted) return;
    if (phase == VoicePhase.starting) {
      muted = false; // start() opens the mic once the roles are loaded.
      return;
    }
    await toggleMute();
  }

  Future<void> toggleMute() async {
    muted = !muted;
    if (muted) {
      if (_recording && _speechDetected) {
        // Bruno ya habló: mandar lo dicho en vez de tirarlo (después queda en pausa).
        await _finishUtterance();
        return;
      }
      await _stopListening(discard: true);
      phase = VoicePhase.paused;
      statusText = _pausedText();
      _notify();
    } else if (_speaking) {
      await _startBargeListening();
    } else {
      await _listen();
    }
  }

  /// Tap anywhere: stop talking and listen; or resume when paused.
  Future<void> tap() async {
    if (_speaking) {
      _interrupted = true;
      _queue.clear();
      await _speaker.stop();
      return;
    }
    if (typing) return;
    // Muted: only «Activar» opens the mic (a tap may be just to look).
    if (muted) return;
    if (phase == VoicePhase.paused || phase == VoicePhase.error) {
      await _listen();
    }
  }

  // -- listening ----------------------------------------------------------

  Future<void> _listen() async {
    if (_disposed || _speaking || _closing) return;
    if (muted) {
      phase = VoicePhase.paused;
      statusText = _pausedText();
      _notify();
      return;
    }
    if (_queue.isNotEmpty) {
      unawaited(_drainSpeech());
      return;
    }
    if (typing) {
      phase = _pending.isEmpty ? VoicePhase.paused : VoicePhase.thinking;
      statusText = _pending.isEmpty ? 'Escribí tu mensaje' : _thinkingText();
      _notify();
      return;
    }
    if (!_recording) {
      try {
        await _microphone.start();
      } catch (_) {
        _fail('No pude abrir el micrófono.');
        return;
      }
      // Se cerró la pantalla mientras abría: no queda grabando.
      if (_disposed) {
        unawaited(_microphone.cancel());
        return;
      }
      _recording = true;
      _speechDetected = false;
      _speechTime = Duration.zero;
      _silenceTime = Duration.zero;
      _recordTime = Duration.zero;
      _vadTimer?.cancel();
      _vadTimer = Timer.periodic(vad.tick, (_) => unawaited(_onVadTick()));
    }
    _setListeningStatus();
    _notify();
  }

  void _setListeningStatus() {
    if (_inFlight > 0 && _pending.isEmpty) {
      phase = VoicePhase.sending;
      statusText = 'Mandando…';
      return;
    }
    phase = _pending.isEmpty ? VoicePhase.listening : VoicePhase.thinking;
    statusText = _pending.isEmpty
        ? (_heardNothing ? 'No escuché nada · te escucho' : 'Te escucho')
        : _thinkingText();
  }

  /// The last turn was only noise (nothing went to the role).
  bool _heardNothing = false;

  Future<void> _onVadTick() async {
    if (!_recording) return;
    final activity = _microphone.activity;
    if (activity != null) {
      await _onVoiceActivityTick(activity);
      return;
    }
    final db = await _microphone.level();
    if (!_recording) return;
    _recordTime += vad.tick;
    if (_speaking && !_speechDetected) {
      // Barge-in: only clear, sustained speech interrupts the reply.
      if (db > vad.bargeThresholdDb) {
        _speechTime += vad.tick;
        if (_speechTime >= vad.bargeMinSpeech) {
          _speechDetected = true;
          _continues = false;
          _silenceTime = Duration.zero;
          _openStream(_speechTime);
          await _interruptSpeech();
        }
      } else {
        _speechTime = Duration.zero;
      }
      return;
    }
    inputLevel = ((db + 60) / 60).clamp(0.0, 1.0);
    if (db > vad.speechThresholdDb) {
      _speechTime += vad.tick;
      _silenceTime = Duration.zero;
      if (_speechTime >= vad.minSpeech && !_speechDetected) {
        _speechDetected = true;
        _continues = _canContinue();
        _openStream(_speechTime);
      }
    } else {
      _silenceTime += vad.tick;
      if (!_speechDetected) _speechTime = Duration.zero;
    }
    if (_speechDetected &&
        (_silenceTime >= vad.endSilence || _recordTime >= vad.maxUtterance)) {
      await _finishUtterance();
      return;
    }
    if (_speechDetected) {
      _sinceUpload += vad.tick;
      if (_sinceUpload >= streamEvery) {
        _sinceUpload = Duration.zero;
        _uploadLive();
      }
    }
    if (!_speechDetected && _recordTime >= vad.idleRestart) {
      // Keep files small while nobody talks.
      await _stopListening(discard: true);
      await _listen();
      return;
    }
    _notify();
  }

  /// Same turn-taking with the voice detector: noise neither starts a turn
  /// nor keeps it from ending.
  Future<void> _onVoiceActivityTick(VoiceActivityTracker a) async {
    _recordTime += vad.tick;
    if (_speaking && !_speechDetected) {
      if (voiceBargeTick(a, vad)) {
        _speechTime += vad.tick;
        if (_speechTime >= vad.bargeMinSpeech) {
          _speechDetected = true;
          _continues = false;
          _silenceTime = Duration.zero;
          _openStream(_speechTime);
          await _interruptSpeech();
        }
      } else {
        _speechTime = Duration.zero;
      }
      return;
    }
    inputLevel = ((a.levelDb + 60) / 50).clamp(0.0, 1.0);
    if (!_speechDetected && voiceTurnStarted(a, vad)) {
      _speechDetected = true;
      _continues = _canContinue();
      // Choppy voice over loud noise may be recognised late: keep 1.5 s more.
      _openStream(const Duration(milliseconds: 1500));
    }
    if (_speechDetected &&
        (voiceTurnEnded(a, vad) || _recordTime >= vad.maxUtterance)) {
      await _finishUtterance();
      return;
    }
    if (_speechDetected) {
      _sinceUpload += vad.tick;
      if (_sinceUpload >= streamEvery) {
        _sinceUpload = Duration.zero;
        _uploadLive();
      }
    }
    if (!_speechDetected && _recordTime >= vad.idleRestart) {
      await _stopListening(discard: true);
      await _listen();
      return;
    }
    _notify();
  }

  /// «Enviar»: what Bruno said goes now and the role gets to work, without
  /// waiting for the pause. Also while the reply plays (it stops).
  Future<void> sendNow() async {
    if (_disposed || typing) return;
    if (muted || !_recording) {
      statusText = muted
          ? 'Micrófono apagado · tocá Activar para hablar'
          : 'No escuché nada para mandar';
      _notify();
      return;
    }
    if (!_speechDetected && (_speaking || _recordTime < vad.minSpeech)) {
      // While the role talks, the open mic only holds its own voice.
      statusText = 'No escuché nada para mandar';
      _notify();
      return;
    }
    if (_speaking) {
      _interrupted = true;
      _queue.clear();
      unawaited(_speaker.stop());
    }
    await _finishUtterance();
  }

  /// Bruno started talking over the reply: stop it and keep recording him.
  Future<void> _interruptSpeech() async {
    _interrupted = true;
    _queue.clear();
    phase = VoicePhase.listening;
    statusText = 'Te escucho';
    _notify();
    await _speaker.stop();
  }

  /// Open the microphone (fresh file) while the app is about to speak.
  Future<void> _startBargeListening() async {
    if (!bargeIn || muted || typing || _disposed || _speechDetected) return;
    if (_closing) return; // The microphone is being closed for the turn.
    if (_recording) {
      final heard = _microphone.activity?.voiced ?? Duration.zero;
      if (heard >= vad.minSpeech) {
        // Bruno spoke softly over the reply (not loud enough to cut it).
        _reportDrop('quiet_over_reply');
      }
      await _stopListening(discard: true);
    }
    try {
      await _microphone.start(overPlayback: true);
    } catch (_) {
      return; // Without barge-in the reply still plays; tap still works.
    }
    _recording = true;
    _speechDetected = false;
    _speechTime = Duration.zero;
    _silenceTime = Duration.zero;
    _recordTime = Duration.zero;
    _vadTimer?.cancel();
    _vadTimer = Timer.periodic(vad.tick, (_) => unawaited(_onVadTick()));
  }

  Future<void> _stopListening({required bool discard}) async {
    _vadTimer?.cancel();
    _vadTimer = null;
    if (!_recording) return;
    _recording = false;
    _speechDetected = false;
    inputLevel = 0;
    if (discard) {
      _dropStream();
      await _microphone.cancel();
    }
  }

  // -- live audio ---------------------------------------------------------

  /// Speech started: open a stream and send what was said so far — the
  /// start of the phrase too (the voice is confirmed only after a moment).
  void _openStream(Duration speechSoFar) {
    if (!_streamSupported || !_microphone.livePcm || _stream != null) return;
    _sinceUpload = Duration.zero;
    // Keep a little audio before the detected speech; drop older silence.
    final stream = _LiveStream(
        _micGen,
        _microphone.takePcm(
            keepLast: speechSoFar + const Duration(milliseconds: 600)));
    _stream = stream;
    final opening = _backend.openStream().then<String?>((id) {
      if (id == null) _streamSupported = false;
      return id;
    }, onError: (Object _) => null);
    stream.opening = opening;
    stream.upload = opening.then((id) async {
      stream.id = id;
      if (stream.dropped) {
        if (id != null) unawaited(_backend.cancelStream(id).catchError((_) {}));
        return;
      }
      if (id != null) await _sendChunk(stream);
    });
  }

  void _uploadLive() {
    final stream = _stream;
    if (stream == null) return;
    stream.upload = stream.upload.then((_) async {
      if (stream.id != null && !stream.dropped) await _sendChunk(stream);
    });
  }

  Future<void> _sendChunk(_LiveStream stream) async {
    final id = stream.id;
    if (id == null || stream.failed) return;
    // A newer recording started (the turn already left): its audio is not ours.
    final fresh = stream.gen == _micGen ? _microphone.takePcm() : Uint8List(0);
    final pre = stream.preRoll;
    stream.preRoll = null;
    final pcm = pre == null || pre.isEmpty
        ? fresh
        : (BytesBuilder(copy: false)
              ..add(pre)
              ..add(fresh))
            .takeBytes();
    if (pcm.isEmpty) return;
    try {
      final partial = await _backend.appendStream(id, pcm);
      if (partial != null &&
          !isLikelyNoiseTranscript(partial) &&
          identical(stream, _stream)) {
        liveHeard = partial.trim();
        _notify();
      }
    } catch (_) {
      // Lost chunk: the stream no longer matches the recording.
      stream.failed = true;
    }
  }

  void _dropStream() {
    final stream = _stream;
    _stream = null;
    liveHeard = null;
    if (stream == null) return;
    stream.dropped = true;
    final id = stream.id;
    if (id != null) unawaited(_backend.cancelStream(id).catchError((_) {}));
  }

  /// Send the turn: the end of the live stream, or the whole file.
  Future<VoiceTurn> _submit(XFile file, Uint8List tail, _LiveStream? stream,
      {String? roleId,
      String? continues,
      int? voicedMs,
      String? clientId}) async {
    final id = stream?.opening == null ? null : await stream!.opening;
    if (stream != null) await stream.upload;
    if (id != null && stream != null && !stream.failed) {
      final pre = stream.preRoll;
      final last = pre == null || pre.isEmpty
          ? tail
          : (BytesBuilder(copy: false)
                ..add(pre)
                ..add(tail))
              .takeBytes();
      try {
        return await _backend.finishStream(id, last,
            roleId: roleId,
            output: _output,
            continues: continues,
            voicedMs: voicedMs,
            ownChat: _ownChat(roleId),
            clientId: clientId);
      } on VoiceNothingHeard {
        rethrow; // The whole file would only be noise too.
      } catch (_) {
        // Fall back to uploading the whole recording.
      }
    } else if (id != null) {
      unawaited(_backend.cancelStream(id).catchError((_) {}));
    }
    return _backend.sendTurn(file,
        roleId: roleId,
        output: _output,
        continues: continues,
        voicedMs: voicedMs,
        ownChat: _ownChat(roleId),
        clientId: clientId);
  }

  /// Reading, Bruno only knows what is on screen. Listening, he may be
  /// answering a notice another role just said aloud.
  bool _ownChat(String? roleId) => separateChats && reading && roleId != null;

  /// Wait before the one retry of a turn that did not reach the Bridge.
  Duration retryDelay = const Duration(milliseconds: 800);

  /// Bruno can continue the last turn: it left a moment ago and none of its
  /// reply was heard yet (a pause cut the sentence; the rest goes with it).
  bool _canContinue() {
    final ended = _lastTurnEndedAt;
    if (ended == null || _lastSubmit == null || _lastReplyStarted) return false;
    return DateTime.now().difference(ended) <= vad.continueWithin;
  }

  /// Close the utterance and send it; the microphone listens again at once,
  /// so what Bruno says right after the beep is not lost.
  Future<void> _finishUtterance() async {
    if (_closing) return;
    _closing = true;
    final continues = _continues;
    _continues = false;
    final voicedMs = _microphone.activity?.voiced.inMilliseconds;
    final recordedMs = _recordTime.inMilliseconds;
    _vadTimer?.cancel();
    _vadTimer = null;
    _recording = false;
    _speechDetected = false;
    inputLevel = 0;
    // Instant local «recibido»: Bruno knows he was heard before any network.
    unawaited(_cue.received().catchError((_) {}));
    XFile? file;
    try {
      file = await _microphone.stop();
    } catch (_) {
      file = null;
    }
    // Everything recorded so far belongs to this turn; later audio does not.
    final tail = _microphone.takePcm();
    _micGen++;
    final stream = _stream;
    _stream = null;
    _closing = false;
    if (file == null || _disposed) {
      if (stream != null) {
        stream.dropped = true;
        final id = stream.id;
        if (id != null) unawaited(_backend.cancelStream(id).catchError((_) {}));
      }
      liveHeard = null;
      if (file == null && (voicedMs ?? 0) >= vad.minSpeech.inMilliseconds) {
        _reportDrop('no_recording', recordedMs: recordedMs, voicedMs: voicedMs);
      }
      await _listen();
      return;
    }
    final previous = continues ? _lastSubmit : null;
    if (previous != null) _holdSpeech++;
    _inFlight++;
    phase = VoicePhase.sending;
    statusText = 'Mandando…';
    _notify();
    final submit = _sendTurn(file, tail, stream, previous,
        voicedMs: voicedMs, recordedMs: recordedMs);
    _lastSubmit = submit;
    _lastTurnEndedAt = DateTime.now();
    _lastReplyStarted = false;
    await _listen();
    await submit;
  }

  Future<VoiceTurn?> _sendTurn(XFile file, Uint8List tail, _LiveStream? stream,
      Future<VoiceTurn?>? previous,
      {int? voicedMs, required int recordedMs}) async {
    String? continuesJob;
    // The role on screen when he stopped talking, even if he changes it now.
    final from = selectedRoleId;
    final clientId = _newClientId();
    try {
      if (previous != null) continuesJob = (await previous)?.jobId;
      _heardNothing = false;
      VoiceTurn turn;
      try {
        turn = await _submit(file, tail, stream,
            roleId: from,
            continues: continuesJob,
            voicedMs: voicedMs,
            clientId: clientId);
      } on VoiceNothingHeard {
        rethrow;
      } catch (_) {
        // One retry with the whole recording (network hiccup, phone locked):
        // what Bruno said is not thrown away at the first failure.
        await Future<void>.delayed(retryDelay);
        if (_disposed) return null;
        turn = await _backend.sendTurn(file,
            roleId: from,
            output: _output,
            continues: continuesJob,
            voicedMs: voicedMs,
            ownChat: _ownChat(from),
            clientId: clientId);
      }
      if (_disposed) return turn;
      final replaced = turn.replacesJobId;
      if (replaced != null) _supersede(replaced);
      liveHeard = null;
      final said = VoiceLine(speaker: 'Vos', text: turn.transcript);
      _accept(turn, said: said, from: from);
      return turn;
    } on VoiceNothingHeard {
      // Only silence or noise (or a phrase made up from it): nothing is sent.
      // The Bridge logs its metrics.
      liveHeard = null;
      _heardNothing = true;
      statusText = 'No escuché nada';
      return null;
    } catch (_) {
      liveHeard = null;
      statusText = 'No te entendí, repetilo';
      _reportDrop('lost_network', recordedMs: recordedMs, voicedMs: voicedMs);
      return null;
    } finally {
      _inFlight--;
      if (previous != null) _holdSpeech--;
      if (!_disposed) {
        if (_recording && !_speechDetected && !_speaking) {
          final text = statusText;
          _setListeningStatus();
          if (_heardNothing || text == 'No te entendí, repetilo') {
            statusText = text;
          }
        } else if (!_recording && !_speaking && muted) {
          phase = VoicePhase.paused;
          statusText = _pausedText();
        }
        if (_queue.isNotEmpty && !_speaking && !_speechDetected) {
          unawaited(_drainSpeech());
        }
        _notify();
      }
    }
  }

  /// A continuation replaced this turn: its reply (and the cut line) go.
  void _supersede(String jobId) {
    _superseded.add(jobId);
    _pending.removeWhere((p) => p.turn.jobId == jobId);
    _queue.removeWhere((u) => u.jobId == jobId);
    _replyLines.remove(jobId);
    final keys = <String>{
      voiceTurnKey(jobId, fromBruno: true),
      voiceTurnKey(jobId, fromBruno: false),
    };
    for (final chat in _chats.values) {
      chat.removeWhere((l) => keys.contains(l.key));
    }
  }

  /// Metrics of something Bruno said that did not become a turn (no audio,
  /// no text): the Bridge keeps them to find out why «it did not hear me».
  void _reportDrop(String reason, {int? recordedMs, int? voicedMs}) {
    final a = _microphone.activity;
    final metrics = <String, Object?>{
      'reason': reason,
      'recorded_ms': recordedMs ?? _recordTime.inMilliseconds,
      'voiced_ms': voicedMs ?? a?.voiced.inMilliseconds,
      if (a != null) 'level_db': double.parse(a.levelDb.toStringAsFixed(1)),
      if (a != null)
        'noise_floor_db': double.parse(a.noiseFloorDb.toStringAsFixed(1)),
      if (dropMode != null) 'mode': dropMode,
    };
    unawaited(_backend.reportDrop(metrics).catchError((_) {}));
  }

  /// «call» or «equipo» in the drop metrics.
  String? dropMode;

  VoiceRole _roleFor(VoiceTurn turn) {
    return roles.firstWhere(
      (r) => r.id == turn.roleId,
      orElse: () => VoiceRole(
        id: turn.roleId,
        name: turn.roleName,
        voice: turn.voice,
        colorHex: turn.colorHex,
        summary: '',
      ),
    );
  }

  String _pausedText() => typing
      ? (_pending.isEmpty ? 'Escribí tu mensaje' : _thinkingText())
      : _pending.isEmpty
      ? 'Micrófono apagado · tocá Activar para hablar'
      : 'Micrófono apagado · ${_thinkingText()}';

  String _thinkingText() {
    final names = _pending.map((p) => p.turn.roleName).toSet().join(', ');
    return '$names en eso…';
  }

  // -- replies ------------------------------------------------------------

  /// Speak finished delegated work when nothing else is going on.
  Future<void> _checkNotice() async {
    if (_checkingNotice || _disposed || _speaking || _speechDetected) return;
    if (_pending.isNotEmpty || _queue.isNotEmpty) return;
    final now = DateTime.now();
    if (_lastNoticeCheck != null &&
        now.difference(_lastNoticeCheck!) < noticeEvery) {
      return;
    }
    _lastNoticeCheck = now;
    _checkingNotice = true;
    try {
      final notice = await _backend.nextNotice();
      if (notice == null ||
          notice.speech.trim().isEmpty ||
          _noticesQueued.contains(notice.id)) {
        return;
      }
      _noticesQueued.add(notice.id);
      // The role that launched the execution says it; the Encargado otherwise.
      final speaker = roles.firstWhere((r) => r.id == notice.roleId,
          orElse: () => roles.firstWhere((r) => r.isDefault,
              orElse: () => activeRole ?? roles.first));
      if (notice.mode == VoiceNoticeMode.auto) {
        // Automático: the role looks at it right away and tells what it found.
        await _backend.ackNotice(notice.id).catchError((_) {});
        final turn = await _backend.openResult(notice.id,
            via: 'auto', output: _output);
        results = results.where((r) => r.id != notice.id).toList();
        _accept(turn);
        _notify();
        return;
      }
      final noticeLine = VoiceLine(
          speaker: speaker.name,
          text: notice.speech.trim(),
          roleId: speaker.id,
          noticeId: notice.mode == VoiceNoticeMode.semi ? notice.id : null,
          key: voiceNoticeKey(notice.id));
      if (notice.mode == VoiceNoticeMode.semi) {
        _clearOptions(speaker.id);
        noticeLine.options = const <String>[noticeYes, noticeNo];
      }
      _addLine(noticeLine, speaker.id);
      // The screen shows who brings it (unless Bruno picked a role himself).
      if (selectedRoleId == null) activeRole = speaker;
      _markNew(speaker.id);
      _queue.add(_Utterance(speaker, notice.speech.trim(),
          noticeId: notice.id));
      if (!_speaking && !_speechDetected) unawaited(_drainSpeech());
    } catch (_) {
      // Older Bridges have no board: stay quiet.
    } finally {
      _checkingNotice = false;
    }
  }

  Future<void> _pollJobs() async {
    final now = DateTime.now();
    if (_lastResultsCheck == null ||
        now.difference(_lastResultsCheck!) >= noticeEvery) {
      unawaited(refreshResults());
    }
    unawaited(_checkAwaiting());
    if (_pending.isEmpty) {
      await _checkNotice();
      return;
    }
    if (_polling || _disposed) return;
    _polling = true;
    try {
      for (final pending in List<_PendingReply>.from(_pending)) {
        final VoiceJobState state;
        if (_superseded.contains(pending.turn.jobId)) continue;
        try {
          state = await _backend.job(pending.turn.jobId);
        } catch (_) {
          continue;
        }
        // Replaced by a continuation meanwhile: its reply never goes.
        if (!_pending.contains(pending)) continue;
        final role = _roleFor(pending.turn);
        if (pending.resumed) {
          pending
            ..resumed = false
            ..streamOffset = state.spokenText?.length ?? 0
            ..commentaryHeard = state.commentary.length;
          if (state.isTerminal) pending.streamedSentences = 1;
        }
        if (state.isTerminal) {
          _pending.remove(pending);
          _finish(pending, role, state);
          continue;
        }
        if (state.spokenText != null) {
          _writeReply(pending, role, state.spokenText!, state: state);
          _streamSentences(pending, role, state.spokenText!, flush: false);
        } else if (state.commentary.length > pending.commentaryHeard) {
          for (final text in state.commentary.skip(pending.commentaryHeard)) {
            _enqueue(pending, role, text);
          }
          pending.commentaryHeard = state.commentary.length;
        }
        if (state.activity != null && !_speaking) {
          statusText = '${pending.turn.roleName}: ${state.activity}';
        }
        if (!reading &&
            !pending.announcedLong &&
            pending.commentaryHeard == 0 &&
            pending.streamedSentences == 0 &&
            DateTime.now().difference(pending.sentAt) >= longTaskAfter) {
          pending.announcedLong = true;
          _queue.add(_Utterance(role, 'Esto lleva un rato. Te aviso cuando termine.',
              jobId: pending.turn.jobId, isAck: true));
        }
      }
      if (_queue.isNotEmpty && !_speaking && !_speechDetected) {
        unawaited(_drainSpeech());
      } else if (phase != VoicePhase.speaking) {
        _notify();
      }
    } finally {
      _polling = false;
    }
  }

  void _enqueue(_PendingReply pending, VoiceRole role, String raw) {
    final text = sanitizeTextForSpeech(raw).trim();
    final key = _speechKey(text);
    if (text.isEmpty || pending.spoken.contains(key)) return;
    pending.spoken.add(key);
    _queue.add(_Utterance(role, text, jobId: pending.turn.jobId));
  }

  /// Queue the new complete sentences of the agent's live text, starting
  /// their synthesis right away so they play back to back.
  void _streamSentences(_PendingReply pending, VoiceRole role, String text,
      {required bool flush}) {
    if (pending.streamOffset > text.length) return;
    final fresh = text.substring(pending.streamOffset);
    final (sentences, used) = takeSpeakableSentences(fresh, flush: flush);
    pending.streamOffset += used;
    for (final raw in sentences) {
      final spoken = sanitizeTextForSpeech(raw).trim();
      if (spoken.isEmpty || !RegExp(r'[0-9A-Za-zÁÉÍÓÚÑáéíóúñü]').hasMatch(spoken)) {
        continue;
      }
      pending.streamedSentences++;
      pending.spoken.add(_speechKey(spoken));
      _queue.removeWhere((u) => u.isAck && u.jobId == pending.turn.jobId);
      _queue.add(_Utterance(role, spoken,
          jobId: pending.turn.jobId, firstAudio: _prefetch(spoken, role)));
    }
  }

  Future<List<int>?> _prefetch(String text, VoiceRole role) {
    if (reading) return Future<List<int>?>.value(null);
    final chunks = splitIntoSpeechChunks(text);
    if (chunks.isEmpty) return Future<List<int>?>.value(null);
    return _backend
        .speech(chunks.first, voice: role.voice)
        .then<List<int>?>((audio) => audio, onError: (Object _) => null);
  }

  void _finish(_PendingReply pending, VoiceRole role, VoiceJobState state) {
    final jobId = pending.turn.jobId;
    // The real answer is here: a pending «esto lleva un rato» only delays it.
    _queue.removeWhere((u) => u.isAck && u.jobId == jobId);
    _writeReply(
        pending,
        role,
        state: state,
        state.status == 'cancelled'
            ? 'Se frenó antes de terminar.'
        : state.status != 'completed'
            ? 'No pude terminarlo. ${state.error ?? ''}'
            : (state.spokenText?.trim().isNotEmpty ?? false)
                ? state.spokenText!
                : (state.response ?? 'Listo.'));
    _markNew(role.id);
    // The role asked for a decision: quick answers under its reply, unless
    // Bruno already said something else after this question.
    final line = _replyLines[jobId];
    if (state.status == 'completed' &&
        state.options.length >= 2 &&
        line != null &&
        pending.seq == _turnSeq[_chatKey(role.id)]) {
      _clearOptions(role.id);
      line.options = List<String>.unmodifiable(state.options.take(4));
    }
    if (state.trackHeard && state.status == 'completed' && !reading) {
      _heard[jobId] = 0;
    }
    if (state.spokenText != null && state.status == 'completed') {
      _streamSentences(pending, role, state.spokenText!, flush: true);
      if (pending.streamedSentences == 0) {
        _queue.add(_Utterance(role, 'Listo.', jobId: jobId));
      }
      return;
    }
    if (_stopped.remove(jobId)) return; // Bruno did it: nothing to tell.
    if (state.status != 'completed') {
      _queue.add(_Utterance(
          role, 'No pude terminarlo. ${state.error ?? ''}'.trim(),
          jobId: jobId));
      return;
    }
    final before = pending.spoken.length;
    for (final text in state.commentary.skip(pending.commentaryHeard)) {
      _enqueue(pending, role, text);
    }
    final response = state.response ?? '';
    final responseKey = _speechKey(sanitizeTextForSpeech(response));
    // Claude's final answer repeats text already spoken while it worked.
    if (!pending.spoken.join(' ').contains(responseKey)) {
      _enqueue(pending, role, response);
    }
    if (pending.spoken.length == before && before == 0) {
      _queue.add(_Utterance(role, 'Listo.', jobId: jobId));
    }
  }

  Future<void> _drainSpeech() async {
    // A continuation is on its way: the previous reply may be replaced.
    if (_holdSpeech > 0) return;
    if (reading) {
      // Nothing is said aloud: mark it shown and keep the microphone as is.
      while (_queue.isNotEmpty) {
        final next = _queue.removeAt(0);
        if (next.jobId != null) _lastReplyStarted = true;
        if (!next.isAck) lastReply = next.text;
        final noticeId = next.noticeId;
        if (noticeId != null) {
          unawaited(_backend.ackNotice(noticeId).catchError((_) {}));
        }
      }
      if (!_recording) {
        await _listen();
      } else {
        _notify();
      }
      return;
    }
    if (_speaking || _disposed || _speechDetected) return;
    await _stopListening(discard: true);
    while (_queue.isNotEmpty && !_disposed) {
      final next = _queue.removeAt(0);
      if (next.jobId != null) _lastReplyStarted = true;
      // A fresh recording per utterance keeps leftover echo out of the turn.
      await _startBargeListening();
      await _say(next.role, next.text, firstAudio: next.firstAudio);
      final noticeId = next.noticeId;
      if (noticeId != null) {
        // Heard (or skipped with a tap): the next notice comes after it.
        unawaited(_backend.ackNotice(noticeId).catchError((_) {}));
      }
      final jobId = next.jobId;
      final heard = _heard[jobId];
      if (jobId != null && heard != null) {
        // A sentence cut in the middle was not heard.
        _reportHeard(jobId,
            letters: heard + (_interrupted ? 0 : _lettersOf(next.text)),
            done: _interrupted || !_queue.any((u) => u.jobId == jobId));
      }
      if (_interrupted) {
        _queue.clear();
        break;
      }
    }
    await _listen();
  }

  Future<void> _say(VoiceRole role, String text,
      {Future<List<int>?>? firstAudio}) async {
    activeRole = role;
    lastReply = text;
    phase = VoicePhase.speaking;
    statusText = role.name;
    _speaking = true;
    _interrupted = false;
    _notify();
    try {
      final chunks = splitIntoSpeechChunks(text);
      Future<List<int>>? next = chunks.isEmpty
          ? null
          : firstAudio != null
              ? firstAudio.then((audio) =>
                  audio ?? _backend.speech(chunks.first, voice: role.voice))
              : _backend.speech(chunks.first, voice: role.voice);
      for (var i = 0; i < chunks.length && !_interrupted && !_disposed; i++) {
        final audio = await next!;
        next = i + 1 < chunks.length
            ? _backend.speech(chunks[i + 1], voice: role.voice)
            : null;
        if (_interrupted) break;
        await _speaker.play(audio);
      }
    } catch (_) {
      statusText = 'No pude leer la respuesta; quedó escrita';
    } finally {
      _speaking = false;
    }
  }

  void _fail(String message) {
    phase = VoicePhase.error;
    statusText = message;
    _notify();
  }

  void _notify() {
    if (_disposed) return;
    _markSeen();
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _vadTimer?.cancel();
    _pollTimer?.cancel();
    // Nobody can undo it anymore: tell the Bridge now.
    _undoTimer?.cancel();
    _undoable.clear();
    if (_archiving.isNotEmpty) unawaited(_sendArchives());
    unawaited(_speaker.stop());
    _dropStream();
    unawaited(_cue.dispose());
    if (_recording) unawaited(_microphone.cancel());
    unawaited(_microphone.dispose());
    unawaited(_speaker.dispose());
    super.dispose();
  }
}
