import 'dart:convert';

import 'package:codex_mobile_frontend/src/services/bridge_push_client.dart';
import 'package:codex_mobile_frontend/src/services/car_messages.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _RecordingNotifications implements FlutterLocalNotificationsPlugin {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);

  final shown = <(int, NotificationDetails?, String?)>[];
  final cancelled = <int>[];

  @override
  Future<void> show(int id, String? title, String? body,
      NotificationDetails? notificationDetails,
      {String? payload}) async {
    shown.add((id, notificationDetails, payload));
  }

  @override
  Future<void> cancel(int id, {String? tag}) async => cancelled.add(id);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() => SharedPreferences.setMockInitialValues(<String, Object>{}));

  test('execution results and car replies become role messages; other notices do not', () {
    final result = carMessageFromEvent({
      'title': 'Ingeniera · PATSA terminó',
      'body': 'Quedó en dev.',
      'delegated': true,
      'role_id': 'ingeniera',
      'role_label': 'Ingeniera',
      'result_id': 'r1',
    })!;
    expect(result.roleLabel, 'Ingeniera');
    expect(result.text, 'PATSA terminó. Quedó en dev.');
    expect(result.resultId, 'r1');
    expect(result.listenRead, isTrue);

    final reply = carMessageFromEvent({
      'title': 'Ingeniera',
      'body': 'Sí, ya está en prueba interna.',
      'car_message': true,
      'role_id': 'ingeniera',
      'role_label': 'Ingeniera',
    })!;
    expect(reply.text, 'Sí, ya está en prueba interna.');
    expect(reply.resultId, isNull);
    expect(reply.listenRead, isFalse);

    expect(carMessageFromEvent({'title': 'patsa', 'body': 'Trabajo finalizado'}), isNull);
    expect(carMessageFromEvent({'title': 'x', 'body': 'y', 'role_id': 'ingeniera'}), isNull);
  });

  test('messages of a role pile up in one conversation, per Bridge', () async {
    const store = CarConversationStore();
    await store.receive(server: 'http://mac:8000', roleId: 'tesorero', roleLabel: 'Tesorero', text: 'Uno', resultId: 'r1');
    final two = await store.receive(server: 'http://mac:8000', roleId: 'tesorero', roleLabel: 'Tesorero', text: 'Dos');
    expect(two.lines.map((l) => l.text), ['Uno', 'Dos']);
    expect(two.resultId, 'r1');
    final other = await store.receive(server: 'http://otro:8000', roleId: 'tesorero', roleLabel: 'Tesorero', text: 'Tres');
    expect(other.lines.map((l) => l.text), ['Tres']);
    for (var i = 0; i < 12; i++) {
      await store.receive(server: 'http://otro:8000', roleId: 'tesorero', roleLabel: 'Tesorero', text: 'm$i');
    }
    expect((await store.load('tesorero'))!.lines.length, 8);
  });

  test('the notification is what Android Auto needs: MessagingStyle, reply and mark as read', () {
    final conversation = CarConversation(
      server: 'http://mac:8000',
      roleId: 'ingeniera',
      roleLabel: 'Ingeniera',
      lines: [CarLine(fromBruno: false, text: 'Terminé.', at: DateTime(2026, 12, 20, 10))],
    );
    final details = carNotificationDetails(conversation);
    final style = details.styleInformation as MessagingStyleInformation;
    expect(style.person.name, 'Vos');
    expect(style.messages!.single.person!.name, 'Ingeniera');
    expect(style.messages!.single.text, 'Terminé.');
    expect(details.category, AndroidNotificationCategory.message);
    final reply = details.actions!.first;
    expect(reply.id, carReplyActionId);
    expect(reply.semanticAction, SemanticAction.reply);
    expect(reply.showsUserInterface, isFalse);
    expect(reply.inputs, hasLength(1));
    final read = details.actions!.last;
    expect(read.id, carMarkReadActionId);
    expect(read.semanticAction, SemanticAction.markAsRead);
    expect(read.showsUserInterface, isFalse);
    expect(read.inputs, isEmpty);
  });

  test('payload keeps the chat target for taps and «Escuchar» / «Leer»', () {
    final payload = carPayload('ingeniera', target: '{"server":"s"}');
    expect(carRoleFromPayload(payload), 'ingeniera');
    expect(carTargetFromPayload(payload), '{"server":"s"}');
    expect(carRoleFromPayload('{"server":"s"}'), isNull);
    expect(carNotificationId('ingeniera'), isNot(carNotificationId('tesorero')));
  });

  test('a spoken reply about a result opens it with the role, marked as from the car', () async {
    const store = CarConversationStore();
    await store.receive(
        server: 'http://mac:8000/', roleId: 'ingeniera', roleLabel: 'Ingeniera', text: 'Terminé', resultId: 'r1');
    final requests = <http.Request>[];
    final client = MockClient((request) async {
      requests.add(request);
      return http.Response('{}', 202);
    });
    final notifications = _RecordingNotifications();
    await handleCarAction(
      NotificationResponse(
        notificationResponseType: NotificationResponseType.selectedNotificationAction,
        actionId: carReplyActionId,
        input: 'Pasalo a QA',
        payload: carPayload('ingeniera', target: '{"t":1}'),
      ),
      plugin: notifications,
      client: client,
    );
    expect(requests.single.url.toString(), 'http://mac:8000/voice/results/r1/open');
    expect(jsonDecode(requests.single.body), {'text': 'Pasalo a QA', 'via': 'manual', 'origin': 'car'});
    final after = (await store.load('ingeniera'))!;
    expect(after.resultId, isNull);
    expect(after.lines.last.fromBruno, isTrue);
    expect(after.lines.last.text, 'Pasalo a QA');
    // Re-posted (silently) so the car and the shade stop waiting.
    expect(notifications.shown.single.$1, carNotificationId('ingeniera'));
    expect(notifications.shown.single.$3, carPayload('ingeniera', target: '{"t":1}'));

    // The next reply is an ordinary turn with that role.
    requests.clear();
    await handleCarAction(
      NotificationResponse(
        notificationResponseType: NotificationResponseType.selectedNotificationAction,
        actionId: carReplyActionId,
        input: '¿y lo otro?',
        payload: carPayload('ingeniera'),
      ),
      plugin: notifications,
      client: client,
    );
    expect(requests.single.url.path, '/voice/turn/text');
    expect(jsonDecode(requests.single.body), {'text': '¿y lo otro?', 'role_id': 'ingeniera', 'origin': 'car'});
  });

  test('if the Bridge cannot be reached the car hears it', () async {
    const store = CarConversationStore();
    await store.receive(server: 'http://mac:8000', roleId: 'tesorero', roleLabel: 'Tesorero', text: 'Hola');
    await handleCarAction(
      NotificationResponse(
        notificationResponseType: NotificationResponseType.selectedNotificationAction,
        actionId: carReplyActionId,
        input: 'dale',
        payload: carPayload('tesorero'),
      ),
      plugin: _RecordingNotifications(),
      client: MockClient((_) async => http.Response('down', 503)),
    );
    final after = (await store.load('tesorero'))!;
    expect(after.lines.last.fromBruno, isFalse);
    expect(after.lines.last.text, contains('No pude mandarlo'));
  });

  test('mark as read archives the result and clears the conversation', () async {
    const store = CarConversationStore();
    await store.receive(server: 'http://mac:8000', roleId: 'vendedora', roleLabel: 'Vendedora', text: 'Listo', resultId: 'r9');
    final requests = <http.Request>[];
    final notifications = _RecordingNotifications();
    await handleCarAction(
      NotificationResponse(
        notificationResponseType: NotificationResponseType.selectedNotificationAction,
        actionId: carMarkReadActionId,
        payload: carPayload('vendedora'),
      ),
      plugin: notifications,
      client: MockClient((request) async {
        requests.add(request);
        return http.Response('{}', 200);
      }),
    );
    expect(requests.single.url.path, '/voice/results/r9/seen');
    expect(await store.load('vendedora'), isNull);
    expect(notifications.cancelled, [carNotificationId('vendedora')]);
  });

  test('result text drops the role prefix of the title', () {
    expect(carResultText('Tesorero · Gestión necesita tu decisión', '¿Cobro hoy?', 'Tesorero'),
        'Gestión necesita tu decisión. ¿Cobro hoy?');
    expect(carResultText('', 'Solo cuerpo', 'Tesorero'), 'Solo cuerpo');
  });
}
