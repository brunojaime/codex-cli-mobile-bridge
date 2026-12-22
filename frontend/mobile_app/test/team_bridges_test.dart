// Un solo Equipo: siempre en la máquina que dice ser su casa, sin importar el
// servidor activo, y nunca en otra sin que Bruno la elija.
import 'dart:convert';

import 'package:codex_mobile_frontend/src/models/server_profile.dart';
import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/screens/team_screen.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/car_call.dart';
import 'package:codex_mobile_frontend/src/services/car_messages.dart';
import 'package:codex_mobile_frontend/src/services/delegated_notice_preference.dart';
import 'package:codex_mobile_frontend/src/services/team_bridges.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:codex_mobile_frontend/src/widgets/chat_composer.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'voice_mode_controller_test.dart' show FakeBackend, FakeMic, FakeSpeaker;

const mac = 'http://mac:8444', lenovo = 'http://lenovo:8000';
const lenovoDev = 'http://lenovo:8001', batata = 'http://batata:8000';

/// The machines of Bruno's network.
class Net {
  final Set<String> down = <String>{};
  bool macDeclares = true;
  final List<http.Request> requests = <http.Request>[];

  http.Client client() => MockClient((request) async {
        requests.add(request);
        final base = request.url.origin;
        if (down.contains(base)) throw http.ClientException('down');
        http.Response json(Object body) => http.Response(jsonEncode(body), 200);
        switch (request.url.path) {
          case '/voice/team':
            if (base == mac && macDeclares) {
              return json({'home': true, 'host': 'mac', 'label': 'Mac'});
            }
            if (base == lenovoDev) {
              return json({'home': false, 'host': 'lenovo', 'label': 'Lenovo'});
            }
            return http.Response('{"detail":"Not Found"}', 404);
          case '/health':
            return json({
              'features': {'voice_mode_v1': base != batata},
              'environment_identity': {
                'environment': base == lenovoDev ? 'dev' : 'prod'
              },
            });
        }
        return http.Response('{}', 202);
      });
}

ServerProfile _p(String name, String url) =>
    ServerProfile(id: name, name: name, baseUrl: url);

final _saved = <ServerProfile>[
  _p('Batata', batata),
  _p('Lenovo', lenovo),
  _p('Lenovo dev', lenovoDev),
  _p('Local', '$mac/'),
];

TeamBridges _bridges(Net net, {List<ServerProfile>? servers}) => TeamBridges(
    servers: () => servers ?? _saved,
    client: net.client,
    gap: const Duration(milliseconds: 1));

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  group('which machine', () {
    test('the one that says so, wherever it is in the list', () async {
      final net = Net();
      for (final servers in [_saved, _saved.reversed.toList()]) {
        final found = await _bridges(net, servers: servers).find();
        expect(found.home!.url, mac);
        expect(found.home!.name, 'Mac');
      }
      expect((await TeamMemory.home())!.url, mac);
    });

    test('a short cut is not the machine being off', () async {
      final net = Net()..down.add(mac);
      final client = net.client;
      var asked = 0;
      final bridges = TeamBridges(
          servers: () => _saved,
          gap: const Duration(milliseconds: 1),
          client: () => MockClient((r) async {
                if (r.url.origin == mac && ++asked == 3) net.down.clear();
                return http.Response.fromStream(await client().send(
                    http.Request(r.method, r.url)));
              }));
      expect((await bridges.find()).home!.url, mac);
    });

    test('when it does not answer nobody takes its place alone', () async {
      final net = Net();
      await _bridges(net).learn();
      expect((await TeamMemory.backup())!.name, 'Lenovo');
      net.down.add(mac);
      final found = await _bridges(net).find();
      expect(found.home, isNull);
      expect(found.homeName, 'Mac');
      // Neither the dev Bridge nor one without a team.
      expect(found.backups.map((b) => b.url), [lenovo]);
      expect((await TeamMemory.home())!.url, mac);
    });

    test('a home Bruno removed from the app is not used', () async {
      final net = Net();
      await _bridges(net).find();
      final found =
          await _bridges(net, servers: [_p('Lenovo', lenovo)]).find();
      expect(found.home, isNull);
      expect(found.homeName, isNull);
    });

    test('the Bridge remembered by older apps is forgotten', () async {
      SharedPreferences.setMockInitialValues(
          {'car.voice_bridge_url': lenovo});
      expect(await TeamMemory.home(), isNull);
      await _bridges(Net()).learn();
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('car.voice_bridge_url'), isNull);
      expect(prefs.getString('team.home_url'), mac);
    });
  });

  group('screen', () {
    late Net net;
    late Map<String, _Backend> backends;
    late Map<String, ComposerDraft> drafts;
    setUp(() {
      net = Net();
      backends = {};
      drafts = {};
    });

    Future<void> open(WidgetTester tester) async {
      tester.view.physicalSize = const Size(1080, 2200);
      tester.view.devicePixelRatio = 2.6;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(
          home: TeamScreen(
        bridges: _bridges(net),
        checkEvery: const Duration(seconds: 1),
        missingAfter: Duration.zero,
        builder: (_, place, header) => VoiceModeScreen(
          header: header,
          keepScreenOn: false,
          drafts: drafts,
          bluetoothProbe: () async => false,
          inputModeStore: MemoryVoiceInputModeStore(VoiceInputMode.text),
          noticePreference:
              MemoryDelegatedNoticePreference(DelegatedNoticeMode.text),
          controllerFactory: () => VoiceModeController(
            backend: backends[place.url] = _Backend(),
            microphone: FakeMic(),
            speaker: FakeSpeaker(),
          ),
        ),
      )));
      await tester.pump(const Duration(milliseconds: 50));
      await tester.pump(const Duration(milliseconds: 50));
      await tester.pump(const Duration(milliseconds: 50));
    }

    Future<void> seconds(WidgetTester tester, int n) async {
      for (var i = 0; i < n; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      await tester.pump(const Duration(milliseconds: 100));
    }

    Future<void> close(WidgetTester tester) async {
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 1));
    }

    String place(WidgetTester tester) => tester
        .widget<Text>(find.descendant(
            of: find.byKey(const ValueKey('team-place')),
            matching: find.byType(Text)))
        .data!;

    testWidgets('opens at home and says where', (tester) async {
      await open(tester);
      expect(place(tester), 'Mac');
      expect(backends.keys, [mac]);
      await close(tester);
    });

    testWidgets('home missing: tells, waits for a choice, sends nothing',
        (tester) async {
      await _bridges(net).learn();
      net.down.add(mac);
      await open(tester);
      expect(find.text('La Mac no responde'), findsOneWidget);
      expect(backends, isEmpty);
      await seconds(tester, 5);
      expect(backends, isEmpty);
      await tester.tap(find.byKey(const ValueKey('team-use-Lenovo')));
      await seconds(tester, 1);
      expect(place(tester), 'Lenovo · respaldo');
      expect(backends.keys, [lenovo]);
      // The home comes back: offered, never taken.
      net.down.clear();
      await seconds(tester, 4);
      expect(find.byKey(const ValueKey('team-back')), findsOneWidget);
      expect(place(tester), 'Lenovo · respaldo');
      await tester.tap(find.byKey(const ValueKey('team-return')));
      await seconds(tester, 1);
      expect(place(tester), 'Mac');
      await close(tester);
    });

    testWidgets('«Seguir acá» stays without asking again', (tester) async {
      await _bridges(net).learn();
      net.down.add(mac);
      await open(tester);
      await tester.tap(find.byKey(const ValueKey('team-use-Lenovo')));
      net.down.clear();
      await seconds(tester, 4);
      await tester.tap(find.byKey(const ValueKey('team-stay')));
      await seconds(tester, 6);
      expect(find.byKey(const ValueKey('team-back')), findsNothing);
      expect(place(tester), 'Lenovo · respaldo');
      await close(tester);
    });

    testWidgets('retry finds the home again', (tester) async {
      await _bridges(net).learn();
      net.down.add(mac);
      await open(tester);
      net.down.clear();
      await tester.tap(find.byKey(const ValueKey('team-retry')));
      await seconds(tester, 1);
      expect(place(tester), 'Mac');
      await close(tester);
    });

    testWidgets('no network at all does not offer another machine',
        (tester) async {
      await _bridges(net).learn();
      net.down.addAll([mac, lenovo, lenovoDev, batata]);
      await open(tester);
      expect(find.textContaining('Tampoco responde ninguna otra'),
          findsOneWidget);
      expect(find.byType(OutlinedButton), findsNothing);
      await close(tester);
    });

    testWidgets('lost in the middle: what was written stays and moves with him',
        (tester) async {
      await open(tester);
      final input = find.byKey(const ValueKey('voice-text-input'));
      await tester.enterText(input, 'mandalo a revisar');
      net.down.add(mac);
      // One miss is a network hiccup.
      await seconds(tester, 1);
      expect(find.byKey(const ValueKey('team-lost')), findsNothing);
      await seconds(tester, 4);
      expect(find.byKey(const ValueKey('team-lost')), findsOneWidget);
      expect(place(tester), 'Mac');
      await tester.tap(find.byKey(const ValueKey('voice-text-send')));
      await seconds(tester, 1);
      expect(find.text('mandalo a revisar'), findsOneWidget);
      expect(backends.keys, [mac]);
      await tester.tap(find.byKey(const ValueKey('team-use-Lenovo')));
      await seconds(tester, 2);
      expect(place(tester), 'Lenovo · respaldo');
      expect(
          tester
              .widget<EditableText>(find.descendant(
                  of: input, matching: find.byType(EditableText)))
              .controller
              .text,
          'mandalo a revisar');
      // Nothing went to the other machine by itself.
      expect(backends[lenovo]!.sentTexts, isEmpty);
      await close(tester);
    });

    testWidgets('a cut that ends by itself leaves no trace', (tester) async {
      await open(tester);
      net.down.add(mac);
      await seconds(tester, 5);
      expect(find.byKey(const ValueKey('team-lost')), findsOneWidget);
      net.down.clear();
      await seconds(tester, 2);
      expect(find.byKey(const ValueKey('team-lost')), findsNothing);
      expect(backends.keys, [mac]);
      await close(tester);
    });
  });

  group('car and call', () {
    test('the call never tries another machine', () async {
      TestWidgetsFlutterBinding.ensureInitialized();
      const channel = MethodChannel('test/team_call');
      final failed = <String>[];
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
        if (call.method == 'callArgs') {
          return {'bridge': mac, 'bridge_name': 'Mac', 'role_id': 'ingeniera'};
        }
        if (call.method == 'failed') failed.add(call.arguments as String);
        return null;
      });
      final asked = <String>[];
      await CarCallSession(
        channel: channel,
        reachable: (url) async {
          asked.add(url);
          return false;
        },
        controllerFactory: (_, __) => throw StateError('must not start'),
      ).run();
      expect(asked, [mac]);
      expect(failed.single, contains('La Mac no responde'));
    });

    test('an answer from the car goes to the home, whoever sent the notice',
        () async {
      await TeamMemory.save(
          const TeamPlace(url: mac, name: 'Mac', home: true));
      await const CarConversationStore().receive(
          server: lenovo,
          roleId: 'ingeniera',
          roleLabel: 'Ingeniera',
          text: 'Terminé',
          resultId: 'r1');
      final net = Net();
      NotificationResponse reply() => NotificationResponse(
          notificationResponseType:
              NotificationResponseType.selectedNotificationAction,
          actionId: carReplyActionId,
          input: 'dale',
          payload: carPayload('ingeniera'));
      await handleCarAction(reply(), plugin: _Quiet(), client: net.client());
      expect(net.requests.single.url.toString(), '$mac/voice/results/r1/open');
      // The home is off: it says so and nothing goes to the other one.
      net
        ..requests.clear()
        ..down.add(mac);
      await handleCarAction(reply(), plugin: _Quiet(), client: net.client());
      expect(net.requests.single.url.origin, mac);
      final after = (await const CarConversationStore().load('ingeniera'))!;
      expect(after.lines.last.text, contains('la Mac no lo recibió'));
      expect(after.lines.map((l) => l.text), contains('dale'));
    });
  });

  test('a result tells the machine it runs on', () {
    final result = VoiceResult.fromJson(
        {'id': 'a', 'kind': 'question', 'origin_label': 'Lenovo'});
    expect(result.originLabel, 'Lenovo');
    expect(result.statusLabel, 'Te preguntó');
  });
}

class _Backend extends FakeBackend {
  final List<String> sentTexts = <String>[];
  @override
  Future<VoiceTurn> sendText(String text,
      {String? roleId, String? output, bool ownChat = false}) async {
    sentTexts.add(text);
    throw Exception('network down');
  }
}

class _Quiet implements FlutterLocalNotificationsPlugin {
  @override
  dynamic noSuchMethod(Invocation invocation) => Future<void>.value();
}
