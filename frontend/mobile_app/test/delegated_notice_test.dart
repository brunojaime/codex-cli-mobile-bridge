import 'dart:convert';

import 'package:codex_mobile_frontend/src/services/chat_notification_service.dart';
import 'package:codex_mobile_frontend/src/services/chat_notification_service_io.dart';
import 'package:codex_mobile_frontend/src/services/delegated_notice_preference.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

const delegated = ChatNotificationTarget(
    server: 'https://bridge.example.com',
    sessionId: 'child-1',
    jobId: 'job-1',
    workspacePath: '/projects/patsa',
    messageId: 'm1',
    delegated: true,
    roleId: 'vendedora');

const ordinary = ChatNotificationTarget(
    server: 'https://bridge.example.com',
    sessionId: 'chat-1',
    jobId: 'job-2',
    workspacePath: '/projects/patsa');

void main() {
  test('the pressed button wins; a plain tap follows the saved preference', () {
    expect(resolveDelegatedNoticeOpen(delegatedListenActionId, DelegatedNoticeMode.text),
        DelegatedNoticeMode.voice);
    expect(resolveDelegatedNoticeOpen(delegatedReadActionId, DelegatedNoticeMode.voice),
        DelegatedNoticeMode.text);
    expect(resolveDelegatedNoticeOpen(null, DelegatedNoticeMode.voice),
        DelegatedNoticeMode.voice);
    expect(resolveDelegatedNoticeOpen(null, DelegatedNoticeMode.text),
        DelegatedNoticeMode.text);
  });

  test('Escuchar and Leer are remembered until changed', () async {
    final preference = MemoryDelegatedNoticePreference();
    expect(await routeDelegatedNotice(delegated, null, preference),
        DelegatedNoticeMode.text); // default keeps today's behavior
    expect(await routeDelegatedNotice(delegated, delegatedListenActionId, preference),
        DelegatedNoticeMode.voice);
    expect(preference.mode, DelegatedNoticeMode.voice);
    expect(await routeDelegatedNotice(delegated, null, preference),
        DelegatedNoticeMode.voice);
    expect(await routeDelegatedNotice(delegated, delegatedReadActionId, preference),
        DelegatedNoticeMode.text);
    expect(await routeDelegatedNotice(delegated, null, preference),
        DelegatedNoticeMode.text);
  });

  test('ordinary chat notices keep their behavior and touch no preference', () async {
    final preference = MemoryDelegatedNoticePreference(DelegatedNoticeMode.voice);
    expect(await routeDelegatedNotice(ordinary, delegatedReadActionId, preference), isNull);
    expect(preference.mode, DelegatedNoticeMode.voice);
    final payload = jsonDecode(ordinary.payload) as Map<String, dynamic>;
    expect(payload.containsKey('delegated'), isFalse);
    expect(payload.containsKey('role_id'), isFalse);
    expect(ChatNotificationTarget.parse(ordinary.payload)!.delegated, isFalse);
  });

  test('delegated payload round trips with the owning role', () {
    final parsed = ChatNotificationTarget.parse(delegated.payload)!;
    expect(parsed.delegated, isTrue);
    expect(parsed.roleId, 'vendedora');
    expect(parsed.sessionId, 'child-1');
    expect(parsed.notificationId, delegated.notificationId);
  });

  test('the Android notice carries Escuchar and Leer, both opening the app', () {
    expect(delegatedNoticeActions.map((a) => a.id),
        <String>[delegatedListenActionId, delegatedReadActionId]);
    expect(delegatedNoticeActions.map((a) => a.title), <String>['Escuchar', 'Leer']);
    expect(delegatedNoticeActions.every((a) => a.showsUserInterface), isTrue);
  });

  test('the preference survives in shared preferences', () async {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    const store = SharedPrefsDelegatedNoticePreference();
    expect(await store.read(), DelegatedNoticeMode.text);
    await store.write(DelegatedNoticeMode.voice);
    expect(await const SharedPrefsDelegatedNoticePreference().read(),
        DelegatedNoticeMode.voice);
  });
}
