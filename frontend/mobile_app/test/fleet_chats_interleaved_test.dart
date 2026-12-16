import 'package:codex_mobile_frontend/src/models/chat_session_summary.dart';
import 'package:codex_mobile_frontend/src/models/fleet.dart';
import 'package:codex_mobile_frontend/src/models/project_chat_entry.dart';
import 'package:codex_mobile_frontend/src/models/workspace.dart';
import 'package:codex_mobile_frontend/src/screens/chat_screen.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/chat_notification_service.dart';
import 'package:codex_mobile_frontend/src/state/chat_controller.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

ChatSessionSummary _mac(int day) => ChatSessionSummary(
      id: 'mac-$day',
      title: 'Mac chat $day',
      workspacePath: '/Users/b/Projects/patsa',
      workspaceName: 'patsa',
      createdAt: DateTime.utc(2026, 11, 1),
      updatedAt: DateTime.utc(2026, 12, day),
      lastMessageAt: DateTime.utc(2026, 12, day),
    );

Map<String, dynamic> _overviewJson() => <String, dynamic>{
      'self': 'mac',
      'self_label': 'Mac',
      'hosts': [
        {'name': 'mac', 'label': 'Mac', 'reachable': true, 'is_self': true},
        {'name': 'lenovo', 'label': 'Lenovo', 'reachable': true},
      ],
      'sessions': [
        // Último mensaje el 10/12 aunque la última actualización sea vieja.
        {'host': 'lenovo', 'host_label': 'Lenovo', 'app_url': 'https://lenovo.ts.net',
         'id': 'lenovo-new', 'title': 'Ultimo de Lenovo',
         'workspace_path': '/home/b/Documents/Projects/patsa', 'workspace_name': 'patsa',
         'updated_at': '2026-12-02T10:00:00Z', 'last_message_at': '2026-12-10T10:00:00Z'},
        {'host': 'lenovo', 'host_label': 'Lenovo', 'app_url': 'https://lenovo.ts.net',
         'id': 'lenovo-mid', 'title': 'Lenovo intermedio',
         'workspace_path': '/home/b/Documents/Projects/patsa', 'workspace_name': 'patsa',
         'last_message_at': '2026-12-03T12:00:00Z'},
        {'host': 'lenovo', 'host_label': 'Lenovo', 'app_url': 'https://lenovo.ts.net',
         'id': 'lenovo-old', 'title': 'Lenovo viejo',
         'workspace_path': '/home/b/Documents/Projects/patsa', 'workspace_name': 'patsa',
         'updated_at': '2026-11-01T10:00:00Z'},
      ],
      'questions': [],
    };

class _Api extends ApiClient {
  _Api({required this.withFleet}) : super(baseUrl: 'http://localhost:8000');
  final bool withFleet;

  @override
  Future<List<ChatSessionSummary>> listSessions() async =>
      [for (var d = 1; d <= 6; d++) _mac(d)];

  @override
  Future<List<Workspace>> listWorkspaces() async =>
      const [Workspace(name: 'patsa', path: '/Users/b/Projects/patsa')];

  @override
  Future<FleetOverview?> fleetOverview({int limit = 40}) async =>
      withFleet ? FleetOverview.fromJson(_overviewJson()) : null;
}

Future<void> _pump(WidgetTester tester, {required bool withFleet}) async {
  SharedPreferences.setMockInitialValues(<String, Object>{});
  tester.view.physicalSize = const Size(1280, 2400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    apiClient: _Api(withFleet: withFleet),
    notificationService: const NoopChatNotificationService(),
  );
  await controller.refreshSessions();
  await controller.refreshWorkspaces();
  addTearDown(controller.dispose);
  await tester.pumpWidget(MaterialApp(
    home: ChatScreen(
      initialApiBaseUrl: 'http://localhost:8000',
      notificationService: const NoopChatNotificationService(),
      controllerOverride: controller,
      enableServerBootstrap: false,
      loadFleetWithControllerOverride: withFleet,
    ),
  ));
  await tester.pumpAndSettle();
  // Abre el proyecto (arranca plegado).
  await tester.tap(find.descendant(
      of: find.byType(ExpansionTile), matching: find.text('patsa')).first);
  await tester.pumpAndSettle();
}

double _y(WidgetTester tester, String text) =>
    tester.getTopLeft(find.text(text).first).dy;

void main() {
  test('merge interleaves machines by last written message', () {
    final remote = FleetOverview.fromJson(_overviewJson())
        .sessionsElsewhereByProject()['patsa']!;
    final merged = mergeProjectChatEntries(
        [for (var d = 6; d >= 1; d--) _mac(d)], remote);
    expect(merged.map((e) => e.id), [
      'lenovo-new', 'mac-6', 'mac-5', 'mac-4', 'lenovo-mid',
      'mac-3', 'mac-2', 'mac-1', 'lenovo-old',
    ]);
  });

  test('a chat present locally and remotely is shown once', () {
    final local = _mac(5);
    final dup = FleetSession(
        host: 'lenovo', hostLabel: 'Lenovo', appUrl: null, id: 'mac-5',
        title: 'dup', workspaceName: 'patsa', running: false,
        lastMessageAt: DateTime.utc(2026, 12, 20));
    final merged = mergeProjectChatEntries([local], [dup]);
    expect(merged.single.local, same(local));
  });

  testWidgets('newest Lenovo chat is on top of older Mac chats; paging is combined',
      (tester) async {
    await _pump(tester, withFleet: true);
    expect(find.text('Ultimo de Lenovo'), findsOneWidget);
    expect(_y(tester, 'Ultimo de Lenovo'), lessThan(_y(tester, 'Mac chat 6')));
    expect(_y(tester, 'Mac chat 6'), lessThan(_y(tester, 'Mac chat 4')));
    // 9 chats: se ven 5 y el resto queda detrás de «Show more», mezclado.
    expect(_y(tester, 'Mac chat 4'), lessThan(_y(tester, 'Lenovo intermedio')));
    expect(find.text('Mac chat 3'), findsNothing);
    expect(find.text('Lenovo viejo'), findsNothing);
    expect(find.text('Show 4 more'), findsOneWidget);
    await tester.ensureVisible(find.text('Show 4 more'));
    await tester.tap(find.text('Show 4 more'));
    await tester.pumpAndSettle();
    expect(_y(tester, 'Lenovo intermedio'), lessThan(_y(tester, 'Mac chat 3')));
    expect(_y(tester, 'Mac chat 3'), lessThan(_y(tester, 'Mac chat 2')));
    expect(_y(tester, 'Mac chat 1'), lessThan(_y(tester, 'Lenovo viejo')));
    expect(tester.takeException(), isNull);
  });

  testWidgets('without fleet the local list behaves as before', (tester) async {
    await _pump(tester, withFleet: false);
    expect(find.text('Ultimo de Lenovo'), findsNothing);
    expect(_y(tester, 'Mac chat 6'), lessThan(_y(tester, 'Mac chat 2')));
    expect(find.text('Mac chat 1'), findsNothing);
    expect(find.text('Show 1 more'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
