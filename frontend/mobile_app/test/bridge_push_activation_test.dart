// ignore_for_file: depend_on_referenced_packages
import 'dart:convert';
import 'dart:io';

import 'package:firebase_core_platform_interface/test.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:codex_mobile_frontend/src/services/bridge_push_client.dart';

@pragma('vm:entry-point')
Future<void> _background(RemoteMessage message) async {}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('first activation persists flags and registers before sending a test',
      () async {
    final previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = null;
    addTearDown(() => HttpOverrides.global = previousHttpOverrides);
    setupFirebaseCoreMocks();
    FlutterSecureStorage.setMockInitialValues({});
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(
        const MethodChannel('plugins.flutter.io/firebase_messaging'),
        (call) async {
      switch (call.method) {
        case 'Messaging#requestPermission':
          return {'authorizationStatus': 1};
        case 'Messaging#setAutoInitEnabled':
          return {'isAutoInitEnabled': true};
        case 'Messaging#getToken':
          return {'token': 'synthetic-test-token'};
        default:
          return <String, dynamic>{};
      }
    });
    addTearDown(() => messenger.setMockMethodCallHandler(
        const MethodChannel('plugins.flutter.io/firebase_messaging'), null));
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(() => server.close(force: true));
    final requests = <String>[];
    server.listen((request) async {
      requests.add('${request.method} ${request.uri.path}');
      final body = await utf8.decoder.bind(request).join();
      var response = <String, dynamic>{'ok': true};
      if (request.uri.path.endsWith('/config')) {
        response = {
          'configured': true,
          'firebase_project_id': '123',
          'bridge_id': 'test-bridge'
        };
      } else {
        expect(request.headers.value('authorization'), startsWith('Bearer '));
        if (request.uri.path.endsWith('/devices')) {
          final device = jsonDecode(body) as Map<String, dynamic>;
          expect(device['token'], 'synthetic-test-token');
          expect(device['platform'], 'android');
        }
      }
      request.response.headers.contentType = ContentType.json;
      request.response.write(jsonEncode(response));
      await request.response.close();
    });
    final address = 'http://127.0.0.1:${server.port}';
    final client = BridgePushClient(display: (_) async {}, openPayload: (_) {});
    await client.enable(address);
    expect(client.enabledFor(address), isTrue);
    expect(client.ownsCompletions(address), isFalse);
    final saved = jsonDecode((await const FlutterSecureStorage()
        .read(key: 'codex_bridge_push_bindings_v1'))!);
    expect(saved[address]['enabled'], isTrue);
    expect(saved[address]['bridge_id'], 'test-bridge');
    expect(requests, [
      'GET /notifications/config',
      'POST /notifications/devices',
      'POST /notifications/devices/me/test',
    ]);
  });

  test('un aviso tocado con la app cerrada no la deja sin escuchar los siguientes',
      () async {
    final previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = null;
    addTearDown(() => HttpOverrides.global = previousHttpOverrides);
    setupFirebaseCoreMocks();
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(() => server.close(force: true));
    final address = 'http://127.0.0.1:${server.port}';
    server.listen((request) async {
      await utf8.decoder.bind(request).join();
      request.response.headers.contentType = ContentType.json;
      request.response.write(jsonEncode(request.uri.path.contains('/events/')
          ? {
              'session_id': 's', 'job_id': 'j', 'workspace_path': '/p',
              'title': 'Terminó', 'body': 'Listo',
            }
          : {'ok': true}));
      await request.response.close();
    });
    FlutterSecureStorage.setMockInitialValues({
      'codex_bridge_push_bindings_v1': jsonEncode({
        address: {
          'installation': 'i', 'credential': 'c', 'bridge_id': 'b', 'enabled': true,
        }
      })
    });
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    const channel = MethodChannel('plugins.flutter.io/firebase_messaging');
    messenger.setMockMethodCallHandler(channel, (call) async =>
        call.method == 'Messaging#getToken'
            ? {'token': 'synthetic-test-token'}
            : call.method == 'Messaging#getInitialMessage'
                ? null
                : <String, dynamic>{});
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    final shown = <String>[], opened = <String>[];
    final client = BridgePushClient(
        display: (n) async => shown.add(n.title), openPayload: opened.add);

    // The notice that launched the app is handled before it starts listening.
    await client.receive({'eventId': 'a' * 32, 'bridgeId': 'b'}, open: true);
    expect(opened, hasLength(1));
    await client.initialize(backgroundHandler: _background);

    await messenger.handlePlatformMessage(
        channel.name,
        channel.codec.encodeMethodCall(MethodCall('Messaging#onMessage', {
          'data': {'eventId': 'b' * 32, 'bridgeId': 'b'}
        })),
        (_) {});
    for (var i = 0; i < 100 && shown.isEmpty; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    expect(shown, ['Terminó']);
  });

  test(
    'a second bridge activates by itself after consent on the first',
    () async {
      final previousHttpOverrides = HttpOverrides.current;
      HttpOverrides.global = null;
      addTearDown(() => HttpOverrides.global = previousHttpOverrides);
      setupFirebaseCoreMocks();
      FlutterSecureStorage.setMockInitialValues({});
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      var permission = 1;
      final calls = <String>[];
      messenger.setMockMethodCallHandler(
        const MethodChannel('plugins.flutter.io/firebase_messaging'),
        (call) async {
          calls.add(call.method);
          switch (call.method) {
            case 'Messaging#requestPermission':
            case 'Messaging#getNotificationSettings':
              return {'authorizationStatus': permission};
            case 'Messaging#setAutoInitEnabled':
              return {'isAutoInitEnabled': true};
            case 'Messaging#getToken':
              return {'token': 'synthetic-test-token'};
            default:
              return <String, dynamic>{};
          }
        },
      );
      addTearDown(
        () => messenger.setMockMethodCallHandler(
          const MethodChannel('plugins.flutter.io/firebase_messaging'),
          null,
        ),
      );
      Future<(String, List<String>)> bridge(
        String id, {
        String project = '123',
        bool configured = true,
      }) async {
        final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
        addTearDown(() => server.close(force: true));
        final requests = <String>[];
        server.listen((request) async {
          requests.add('${request.method} ${request.uri.path}');
          await utf8.decoder.bind(request).join();
          request.response.headers.contentType = ContentType.json;
          request.response.write(
            jsonEncode(
              request.uri.path.endsWith('/config')
                  ? {
                      'configured': configured,
                      'firebase_project_id': project,
                      'bridge_id': id,
                    }
                  : {'ok': true},
            ),
          );
          await request.response.close();
        });
        return ('http://127.0.0.1:${server.port}', requests);
      }

      final (first, _) = await bridge('first');
      final (second, secondRequests) = await bridge('second');
      final (other, otherRequests) = await bridge('other', project: '999');
      final (declined, declinedRequests) = await bridge('declined');
      final (late, lateRequests) = await bridge('late');
      final client = BridgePushClient(
        display: (_) async {},
        openPayload: (_) {},
      );

      // No consent anywhere yet: nothing is contacted.
      expect(await client.adopt(second), isFalse);
      expect(secondRequests, isEmpty);

      await client.enable(first);
      await client.enable(declined);
      await client.disable(declined);
      declinedRequests.clear();
      calls.clear();

      expect(await client.adopt(second), isTrue);
      expect(client.enabledFor(second), isTrue);
      expect(client.ownsCompletions(second), isFalse);
      expect(calls, isNot(contains('Messaging#requestPermission')));
      expect(secondRequests, [
        'GET /notifications/config',
        'POST /notifications/devices',
        'POST /notifications/devices/me/test',
      ]);
      final saved = jsonDecode(
        (await const FlutterSecureStorage().read(
          key: 'codex_bridge_push_bindings_v1',
        ))!,
      );
      expect(saved[second]['bridge_id'], 'second');
      expect(saved[second]['credential'], isNot(saved[first]['credential']));
      expect(saved[second].containsKey('pending'), isFalse);

      // Another Firebase project is never joined.
      expect(await client.adopt(other), isFalse);
      expect(client.enabledFor(other), isFalse);
      expect(otherRequests, ['GET /notifications/config']);

      // Turned off here by the person: stays off.
      expect(await client.adopt(declined), isFalse);
      expect(declinedRequests, isEmpty);

      // Android permission withdrawn: no silent registration.
      permission = 0;
      expect(await client.adopt(late), isFalse);
      expect(lateRequests, isEmpty);
    },
  );
}
