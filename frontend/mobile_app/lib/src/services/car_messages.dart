import 'dart:convert';
import 'dart:ui' show DartPluginRegistrant;

import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'team_bridges.dart';

/// Android Auto messaging: results and role replies arrive as a conversation
/// with the role (MessagingStyle), which the car reads aloud. «Responder» by
/// voice goes back to the Bridge as a message to that role; «Marcar como leído»
/// archives the result. Both actions run without opening the app.
const carReplyActionId = 'car_reply';
const carMarkReadActionId = 'car_mark_read';
const carReplyInputKey = 'car_reply_text';
const carChannelId = 'car_messages';
const carChannelName = 'Mensajes de los roles';
const _keptLines = 8;

/// One message in the conversation with a role.
class CarLine {
  const CarLine({required this.fromBruno, required this.text, required this.at});

  final bool fromBruno;
  final String text;
  final DateTime at;

  Map<String, dynamic> toJson() =>
      {'bruno': fromBruno, 'text': text, 'at': at.millisecondsSinceEpoch};

  static CarLine? fromJson(Object? value) {
    if (value is! Map) return null;
    final text = value['text'];
    final at = value['at'];
    if (text is! String || at is! int) return null;
    return CarLine(
        fromBruno: value['bruno'] == true,
        text: text,
        at: DateTime.fromMillisecondsSinceEpoch(at));
  }
}

/// What a car conversation needs to answer: which Bridge, which role, and the
/// pending result (if the message is an execution result).
class CarConversation {
  const CarConversation({
    required this.server,
    required this.roleId,
    required this.roleLabel,
    this.resultId,
    this.lines = const <CarLine>[],
  });

  final String server;
  final String roleId;
  final String roleLabel;
  final String? resultId;
  final List<CarLine> lines;

  int get notificationId => carNotificationId(roleId);

  CarConversation copyWith({List<CarLine>? lines, String? resultId, bool clearResult = false}) =>
      CarConversation(
        server: server,
        roleId: roleId,
        roleLabel: roleLabel,
        resultId: clearResult ? null : (resultId ?? this.resultId),
        lines: lines ?? this.lines,
      );

  CarConversation at(String url) => CarConversation(
        server: url,
        roleId: roleId,
        roleLabel: roleLabel,
        resultId: resultId,
        lines: lines,
      );

  Map<String, dynamic> toJson() => {
        'server': server,
        'role_id': roleId,
        'role_label': roleLabel,
        if (resultId != null) 'result_id': resultId,
        'lines': [for (final line in lines) line.toJson()],
      };

  static CarConversation? fromJson(Object? value) {
    if (value is! Map) return null;
    final server = value['server'];
    final roleId = value['role_id'];
    if (server is! String || roleId is! String) return null;
    final label = value['role_label'];
    final result = value['result_id'];
    return CarConversation(
      server: server,
      roleId: roleId,
      roleLabel: label is String && label.isNotEmpty ? label : roleId,
      resultId: result is String && result.isNotEmpty ? result : null,
      lines: [
        for (final raw in (value['lines'] as List?) ?? const [])
          if (CarLine.fromJson(raw) case final CarLine line) line,
      ],
    );
  }
}

int carNotificationId(String roleId) {
  var id = 7919;
  for (final unit in 'car:$roleId'.codeUnits) {
    id = ((id * 31) ^ unit) & 0x7fffffff;
  }
  return id;
}

/// The notification payload names the role (the rest lives in the store) and
/// keeps the chat target so a tap or «Escuchar»/«Leer» still opens it.
String carPayload(String roleId, {String? target}) => jsonEncode(
    {'type': 'car_message', 'role_id': roleId, if (target != null) 'target': target});

/// The chat target inside a car payload, if any.
String? carTargetFromPayload(String? payload) {
  try {
    final value = jsonDecode(payload ?? '');
    if (value is Map && value['type'] == 'car_message' && value['target'] is String) {
      return value['target'] as String;
    }
  } catch (_) {/* Not a car message. */}
  return null;
}

String? carRoleFromPayload(String? payload) {
  try {
    final value = jsonDecode(payload ?? '');
    if (value is Map && value['type'] == 'car_message' && value['role_id'] is String) {
      return value['role_id'] as String;
    }
  } catch (_) {/* Not a car message. */}
  return null;
}

/// Conversations per role, kept across processes (push isolate, action
/// receiver and the app share SharedPreferences).
class CarConversationStore {
  const CarConversationStore();

  static String _key(String roleId) => 'car.conversation.$roleId';

  Future<CarConversation?> load(String roleId) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.reload();
    final raw = prefs.getString(_key(roleId));
    if (raw == null) return null;
    try {
      return CarConversation.fromJson(jsonDecode(raw));
    } catch (_) {
      return null;
    }
  }

  Future<void> save(CarConversation conversation) async {
    final prefs = await SharedPreferences.getInstance();
    final lines = conversation.lines.length > _keptLines
        ? conversation.lines.sublist(conversation.lines.length - _keptLines)
        : conversation.lines;
    await prefs.setString(
        _key(conversation.roleId), jsonEncode(conversation.copyWith(lines: lines).toJson()));
  }

  Future<void> clear(String roleId) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_key(roleId));
  }

  /// A new message from the role: it joins the unread conversation.
  Future<CarConversation> receive({
    required String server,
    required String roleId,
    required String roleLabel,
    required String text,
    String? resultId,
    DateTime? at,
  }) async {
    final previous = await load(roleId);
    final lines = <CarLine>[
      if (previous != null && previous.server == server) ...previous.lines,
      CarLine(fromBruno: false, text: text, at: at ?? DateTime.now()),
    ];
    final conversation = CarConversation(
      server: server,
      roleId: roleId,
      roleLabel: roleLabel,
      resultId: resultId ?? (previous?.server == server ? previous?.resultId : null),
      lines: lines,
    );
    await save(conversation);
    return conversation;
  }
}

/// Text that Android Auto reads for an execution result («Terminó lo de PATSA…»).
String carResultText(String title, String body, String roleLabel) {
  var heading = title.trim();
  final prefix = '$roleLabel · ';
  if (heading.startsWith(prefix)) heading = heading.substring(prefix.length);
  final text = body.trim();
  if (heading.isEmpty) return text;
  if (text.isEmpty) return heading;
  return '$heading. $text';
}

AndroidNotificationDetails carNotificationDetails(CarConversation conversation,
    {List<AndroidNotificationAction> extraActions = const [], bool silent = false}) {
  const me = Person(name: 'Vos', key: 'bruno');
  final role = Person(name: conversation.roleLabel, key: 'role:${conversation.roleId}', important: true);
  return AndroidNotificationDetails(
    carChannelId,
    carChannelName,
    channelDescription: 'Resultados y respuestas de los roles, también en Android Auto.',
    importance: Importance.high,
    priority: Priority.high,
    category: AndroidNotificationCategory.message,
    autoCancel: true,
    // Re-posting after Bruno's own reply must not ring again.
    silent: silent,
    styleInformation: MessagingStyleInformation(
      me,
      conversationTitle: conversation.roleLabel,
      groupConversation: false,
      messages: [
        for (final line in conversation.lines)
          Message(line.text, line.at, line.fromBruno ? null : role),
      ],
    ),
    actions: <AndroidNotificationAction>[
      const AndroidNotificationAction(
        carReplyActionId,
        'Responder',
        showsUserInterface: false,
        cancelNotification: false,
        semanticAction: SemanticAction.reply,
        inputs: <AndroidNotificationActionInput>[
          AndroidNotificationActionInput(label: 'Tu respuesta'),
        ],
      ),
      ...extraActions,
      const AndroidNotificationAction(
        carMarkReadActionId,
        'Marcar como leído',
        showsUserInterface: false,
        cancelNotification: true,
        semanticAction: SemanticAction.markAsRead,
      ),
    ],
  );
}

Future<void> showCarConversation(
  FlutterLocalNotificationsPlugin plugin,
  CarConversation conversation, {
  List<AndroidNotificationAction> extraActions = const [],
  String? target,
  bool silent = false,
}) =>
    plugin.show(
      conversation.notificationId,
      conversation.roleLabel,
      conversation.lines.isEmpty ? '' : conversation.lines.last.text,
      NotificationDetails(
          android: carNotificationDetails(conversation,
              extraActions: extraActions, silent: silent)),
      payload: carPayload(conversation.roleId, target: target),
    );

/// Sends Bruno's spoken reply to the role. An open result is looked at with
/// the role that launched it; otherwise it is a normal turn with that role.
Future<void> sendCarReply(http.Client client, CarConversation conversation, String text) async {
  final base = conversation.server.replaceAll(RegExp(r'/+$'), '');
  final resultId = conversation.resultId;
  final uri = resultId != null
      ? Uri.parse('$base/voice/results/${Uri.encodeComponent(resultId)}/open')
      : Uri.parse('$base/voice/turn/text');
  final body = resultId != null
      ? {'text': text, 'via': 'manual', 'origin': 'car'}
      : {'text': text, 'role_id': conversation.roleId, 'origin': 'car'};
  final response = await client
      .post(uri, headers: {'Content-Type': 'application/json'}, body: jsonEncode(body))
      .timeout(const Duration(seconds: 20));
  if (response.statusCode >= 400) {
    throw Exception('El Bridge respondió ${response.statusCode}.');
  }
}

/// «Marcar como leído»: the result leaves the role's pending list.
Future<void> markCarConversationRead(http.Client client, CarConversation conversation) async {
  final resultId = conversation.resultId;
  if (resultId == null) return;
  final base = conversation.server.replaceAll(RegExp(r'/+$'), '');
  await client
      .post(Uri.parse('$base/voice/results/${Uri.encodeComponent(resultId)}/seen'))
      .timeout(const Duration(seconds: 15));
}

/// Handles «Responder» / «Marcar como leído» from the car or the phone shade.
Future<void> handleCarAction(
  NotificationResponse response, {
  FlutterLocalNotificationsPlugin? plugin,
  http.Client? client,
  CarConversationStore store = const CarConversationStore(),
}) async {
  final roleId = carRoleFromPayload(response.payload);
  if (roleId == null) return;
  final conversation = await store.load(roleId);
  if (conversation == null) return;
  // Equipo lives on one machine, wherever this message came from: the answer
  // goes there (results keep the same id) and nowhere else.
  final home = await TeamMemory.home();
  final team = home == null ? conversation : conversation.at(home.url);
  final http.Client http0 = client ?? http.Client();
  final notifications = plugin ?? FlutterLocalNotificationsPlugin();
  try {
    if (response.actionId == carMarkReadActionId) {
      try {
        await markCarConversationRead(http0, team);
      } catch (_) {/* The result stays pending; the conversation still clears. */}
      await store.clear(roleId);
      await notifications.cancel(conversation.notificationId);
      return;
    }
    if (response.actionId != carReplyActionId) return;
    final text = (response.input ?? '').trim();
    final target = carTargetFromPayload(response.payload);
    if (text.isEmpty) {
      // Android needs the notification re-posted to stop the reply spinner.
      await showCarConversation(notifications, conversation, target: target, silent: true);
      return;
    }
    var updated = conversation.copyWith(lines: [
      ...conversation.lines,
      CarLine(fromBruno: true, text: text, at: DateTime.now()),
    ]);
    try {
      await sendCarReply(http0, team, text);
      // The result was opened with the role: replies go to the role from now on.
      updated = updated.copyWith(clearResult: true);
    } catch (_) {
      updated = updated.copyWith(lines: [
        ...updated.lines,
        CarLine(
            fromBruno: false,
            text: 'No pude mandarlo: '
                '${home == null ? 'no hay conexión con el Bridge' : 'la ${home.name} no lo recibió'}. '
                'Probá de nuevo en un rato, o abrí Equipo en el teléfono.',
            at: DateTime.now()),
      ]);
    }
    await store.save(updated);
    await showCarConversation(notifications, updated, target: target, silent: true);
  } finally {
    if (client == null) http0.close();
  }
}

/// Entry point for notification actions that do not open the app.
@pragma('vm:entry-point')
Future<void> carNotificationBackgroundResponse(NotificationResponse response) async {
  DartPluginRegistrant.ensureInitialized();
  final plugin = FlutterLocalNotificationsPlugin();
  await plugin.initialize(
    const InitializationSettings(android: AndroidInitializationSettings('@mipmap/ic_launcher')),
    onDidReceiveBackgroundNotificationResponse: carNotificationBackgroundResponse,
  );
  await handleCarAction(response, plugin: plugin);
}
