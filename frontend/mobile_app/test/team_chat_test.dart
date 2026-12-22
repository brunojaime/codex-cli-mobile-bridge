// Equipo con las burbujas y el cuadro de escritura del chat de agentes:
// adjuntos, notas de voz, indicaciones durante la tarea, enlaces e historial.
import 'dart:convert';
import 'dart:typed_data';

import 'package:codex_mobile_frontend/src/models/agent_activity.dart';
import 'package:codex_mobile_frontend/src/models/chat_message.dart';
import 'package:codex_mobile_frontend/src/models/voice_mode.dart';
import 'package:codex_mobile_frontend/src/screens/voice_mode_screen.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/audio_note_recorder.dart';
import 'package:codex_mobile_frontend/src/services/delegated_notice_preference.dart';
import 'package:codex_mobile_frontend/src/services/reply_speech_player.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_adapters.dart';
import 'package:codex_mobile_frontend/src/services/voice_mode_controller.dart';
import 'package:codex_mobile_frontend/src/widgets/chat_bubble.dart';
import 'package:codex_mobile_frontend/src/widgets/chat_composer.dart';
import 'package:codex_mobile_frontend/src/widgets/team_conversation.dart';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'voice_mode_controller_test.dart' show FakeBackend, FakeMic, FakeSpeaker;

const _new = <String>['attachments', 'steering', 'rich'];

List<VoiceRole> _team(List<String> features) => <VoiceRole>[
      VoiceRole(
          id: 'encargado',
          name: 'Encargado',
          voice: 'v1',
          colorHex: '#4F8DFD',
          summary: '',
          isDefault: true,
          features: features),
      VoiceRole(
          id: 'ingeniera',
          name: 'Ingeniera',
          voice: 'v3',
          colorHex: '#B57BFF',
          summary: '',
          features: features),
    ];

/// A Bridge with the chat of Equipo: a message for a role that is working
/// joins its task.
class ChatBackend extends FakeBackend {
  ChatBackend({this.features = _new});
  final List<String> features;
  final List<VoiceMessage> sent = <VoiceMessage>[];
  final List<String> stoppedJobs = <String>[];
  Object? failWith;
  int failures = 0;

  @override
  Future<List<VoiceRole>> roles() async => _team(features);

  @override
  Future<VoiceTurn> sendMessage(VoiceMessage message) async {
    if (features.isEmpty) return super.sendMessage(message);
    sent.add(message);
    await gate?.future;
    if (failures > 0) {
      failures--;
      throw failWith ?? Exception('network down');
    }
    final role = message.roleId ?? 'encargado';
    final running = jobs.entries
        .where((e) => e.key.startsWith(role) && !e.value.isTerminal)
        .firstOrNull;
    final joins = message.steer && message.files.isEmpty && running != null;
    if (!joins) turns++;
    final job = joins ? running.key : '$role-$turns';
    jobs.putIfAbsent(job, () => const VoiceJobState(status: 'running'));
    final said = message.voiceNote == null ? message.text : 'lo que dije';
    return VoiceTurn(
      roleId: role,
      roleName: role,
      roleSource: 'x',
      voice: 'v',
      colorHex: '#4F8DFD',
      transcript: said,
      message: message.files.isEmpty
          ? said
          : '$said\n\n[Attached files]\n- foto.png',
      sessionId: 'sesion-$role',
      jobId: job,
      steered: joins,
      messageId: 'msg${sent.length}',
      attachments: <ChatMessageAttachment>[
        for (var i = 0; i < message.files.length; i++)
          ChatMessageAttachment(
              id: '$job:image:$i',
              kind: 'image',
              jobId: job,
              index: i,
              downloadUrl: '/jobs/$job/attachments/$i'),
      ],
    );
  }

  @override
  Future<void> cancelTask(String jobId) async => stoppedJobs.add(jobId);

  void set(String job, String status, String text,
          {List<AgentActivity> activities = const <AgentActivity>[],
          String reply = '',
          List<String> options = const <String>[],
          String version = 'v'}) =>
      jobs[job] = VoiceJobState(
          status: status,
          spokenText: text,
          options: options,
          activity: 'Leyendo el informe',
          bubble: VoiceBubble(
              sessionId: 's',
              phase: 'Working',
              reply: reply,
              activities: activities,
              version: version));
}

VoiceModeController _controller(ChatBackend backend) => VoiceModeController(
      backend: backend,
      microphone: FakeMic(),
      speaker: FakeSpeaker(),
      pollInterval: const Duration(milliseconds: 10),
      noticeEvery: const Duration(milliseconds: 20),
    )..retryDelay = const Duration(milliseconds: 5);

Future<VoiceModeController> _open(ChatBackend backend,
    {VoiceOutputMode output = VoiceOutputMode.read}) async {
  final c = _controller(backend);
  await c.setInputMode(VoiceInputMode.text);
  await c.setOutputMode(output);
  await c.start();
  c.selectRole('ingeniera');
  await _settle();
  return c;
}

Future<void> _settle() => Future<void>.delayed(const Duration(milliseconds: 60));

List<String> _texts(VoiceModeController c) =>
    c.lines.map((l) => '${l.fromBruno ? 'Vos' : l.speaker}: ${l.text}').toList();

class FakeNotes implements AudioNoteRecorder {
  @override
  Future<void> start() async {}
  @override
  Future<XFile?> stop() async => XFile.fromData(
      Uint8List.fromList(const <int>[1, 2]),
      name: 'voice-note.m4a',
      path: 'voice-note.m4a');
  @override
  Future<void> cancel() async {}
  @override
  Future<void> cleanup(XFile file) async {}
  @override
  Future<void> dispose() async {}
}

Future<VoiceModeController> _screen(WidgetTester tester, ChatBackend backend,
    {Map<String, ComposerDraft>? drafts,
    void Function(String target, String? sessionId)? onLink}) async {
  late VoiceModeController c;
  await tester.pumpWidget(MaterialApp(
    home: VoiceModeScreen(
      keepScreenOn: false,
      noticePreference:
          MemoryDelegatedNoticePreference(DelegatedNoticeMode.text),
      inputModeStore: MemoryVoiceInputModeStore(VoiceInputMode.text),
      panelStore: MemoryVoiceControlsPanelStore(),
      bluetoothProbe: () async => false,
      audioRecorderFactory: FakeNotes.new,
      attachmentBaseUrl: 'http://bridge',
      drafts: drafts,
      onLinkTap: (target, session) async => onLink?.call(target, session),
      controllerFactory: () => c = _controller(backend),
    ),
  ));
  await tester.runAsync(_settle);
  c.selectRole('ingeniera');
  await tester.runAsync(_settle);
  await tester.pump(const Duration(milliseconds: 50));
  return c;
}

Future<void> _close(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(milliseconds: 50));
}

void main() {
  group('indicación durante la tarea', () {
    test('joins the task: one reply, below what was added', () async {
      final backend = ChatBackend();
      final c = await _open(backend);
      await c.sendText('hacé el informe');
      backend.set('ingeniera-1', 'running', 'Empiezo.', reply: 'Empiezo.');
      await _settle();
      await c.sendText('mejor con tabla');
      expect(backend.sent.last.steer, isTrue);
      expect(c.pendingCount, 1);
      expect(_texts(c), <String>[
        'Vos: hacé el informe',
        'Vos: mejor con tabla',
        'Ingeniera: Empiezo.',
      ]);
      expect(voiceLineMessage(c.lines[1]).reasonCode,
          ChatMessageReasonCode.steeredIntoRunningTurn);
      backend.set('ingeniera-1', 'completed', 'Empiezo.\n\n¿La mando?',
          reply: '¿La mando?', options: <String>['Sí', 'No']);
      await _settle();
      expect(c.lines, hasLength(3));
      expect(c.lines.last.options, <String>['Sí', 'No'],
          reason: 'adding something does not hide the final question');
      c.dispose();
    });

    test('typing with the microphone off: it invites to write', () async {
      final backend = ChatBackend();
      final c = await _open(backend);
      await c.setInputMode(VoiceInputMode.text);
      if (!c.muted) await c.toggleMute();
      await c.sendText('hola');
      backend.set('ingeniera-1', 'completed', 'Hola.', reply: 'Hola.');
      await _settle();
      expect(c.muted, isTrue);
      expect(c.statusText, 'Escribí tu mensaje');
      c.dispose();
    });

    test('a button is an answer: it never joins the task', () async {
      final backend = ChatBackend();
      final c = await _open(backend);
      await c.sendText('¿qué hago?');
      backend.set('ingeniera-1', 'completed', '¿La mando?',
          options: <String>['Sí', 'No']);
      await _settle();
      await c.chooseOption(c.lines.last, 'Sí');
      expect(backend.sent.last.text, 'Sí');
      expect(backend.sent.last.steer, isFalse);
      c.dispose();
    });

    test('a button that did not go can be tapped again', () async {
      final backend = ChatBackend();
      final c = await _open(backend);
      await c.sendText('¿qué hago?');
      backend.set('ingeniera-1', 'completed', '¿La mando?',
          options: <String>['Sí', 'No']);
      await _settle();
      backend.failures = 2;
      await c.chooseOption(c.lines.last, 'Sí');
      expect(c.lines.last.options, <String>['Sí', 'No']);
      c.dispose();
    });

    test('a task of an earlier visit: it is followed, nothing is said twice',
        () async {
      final backend = ChatBackend()
        ..kept = <String, List<VoiceHistoryItem>>{
          'ingeniera': const <VoiceHistoryItem>[
            VoiceHistoryItem(
                fromBruno: true, text: 'hacelo', jobId: 'ingeniera-0'),
            VoiceHistoryItem(
                fromBruno: false,
                text: 'Ya empecé.',
                jobId: 'ingeniera-0',
                status: 'pending'),
          ],
        }
        ..set('ingeniera-0', 'running', 'Ya empecé.', reply: 'Ya empecé.');
      final c = await _open(backend, output: VoiceOutputMode.listen);
      expect(c.isWorking('ingeniera'), isTrue);
      await c.sendText('y sumá el total');
      expect(c.pendingCount, 1);
      await _settle();
      backend.set('ingeniera-0', 'completed', 'Ya empecé.\nSumé el total.',
          reply: 'Sumé el total.');
      await _settle();
      expect(backend.spoken.map((s) => s.$2), <String>['Sumé el total.']);
      expect(c.lines.where((l) => !l.fromBruno), hasLength(1));
      c.dispose();
    });
  });

  group('no se pierde ni se duplica', () {
    test('the retry is the same submission, also when Bruno sends it again',
        () async {
      final backend = ChatBackend()..failures = 2;
      final c = await _open(backend);
      expect(await c.sendText('dale'), isFalse);
      expect(c.lines, isEmpty);
      expect(await c.sendText('dale'), isTrue);
      expect(backend.sent, hasLength(3));
      expect(backend.sent.map((m) => m.clientId).toSet(), hasLength(1));
      await c.sendText('dale');
      expect(backend.sent.last.clientId, isNot(backend.sent.first.clientId),
          reason: 'said again on purpose');
      c.dispose();
    });

    test('what the Bridge rejects is not insisted on', () async {
      final backend = ChatBackend()
        ..failures = 1
        ..failWith = const VoiceMessageRejected('Pesa demasiado');
      final c = await _open(backend);
      expect(await c.sendFiles(files: <XFile>[XFile('a.zip')]),
          'Pesa demasiado');
      expect(backend.sent, hasLength(1));
      expect(c.lines, isEmpty);
      c.dispose();
    });

    test('older Bridge: text as always, files say why not', () async {
      final backend = ChatBackend(features: const <String>[]);
      final c = await _open(backend);
      expect(await c.sendText('hola'), isTrue);
      expect(backend.texts, <String>['hola']);
      expect(await c.sendFiles(files: <XFile>[XFile('a.png')]),
          voiceAttachmentsUnsupported);
      expect(await c.sendFiles(voiceNote: XFile('nota.m4a')), isNull,
          reason: 'the voice turn it always had');
      c.dispose();
    });
  });

  test('live bubble: what it does while it works, then the answer', () async {
    final backend = ChatBackend();
    final c = await _open(backend);
    await c.sendText('mirá patsa');
    expect(c.lines, hasLength(2), reason: 'its bubble is there at once');
    const step = AgentActivity(
        id: 'a', kind: 'commentary', title: 'Estoy mirando.', status: 'completed');
    backend.set('ingeniera-1', 'running', 'Estoy mirando.',
        activities: <AgentActivity>[step]);
    await _settle();
    var message = voiceLineMessage(c.lines.last);
    expect(message.isPendingLike, isTrue);
    expect(message.activities.single.title, 'Estoy mirando.');
    expect(message.text, '', reason: 'already told in the activity');
    expect(voiceLineMessage(c.lines.first).jobStatus, 'running');
    await c.cancelTask('ingeniera-1');
    expect(backend.stoppedJobs, <String>['ingeniera-1']);
    backend.set('ingeniera-1', 'cancelled', '', activities: <AgentActivity>[step]);
    await _settle();
    message = voiceLineMessage(c.lines.last);
    expect(message.status, ChatMessageStatus.cancelled);
    expect(message.text, 'Se frenó antes de terminar.');
    c.dispose();
  });

  test('history: time, photos, additions and session come from the Bridge', () {
    final item = VoiceHistoryItem.fromJson(<String, dynamic>{
      'from_bruno': true,
      'text': 'mirá',
      'at': '2026-12-22T15:04:00+00:00',
      'message_id': 'm1',
      'session_id': 's1',
      'steered': true,
      'attachments': <Map<String, dynamic>>[
        <String, dynamic>{'id': 'x', 'kind': 'image', 'job_id': 'j', 'index': 0, 'download_url': '/x'},
      ],
    });
    expect(item.key, 'm:m1');
    expect(item.steered, isTrue);
    expect(item.at!.toUtc(), DateTime.utc(2026, 12, 22, 15, 4));
    expect(item.attachments.single.isImage, isTrue);
    expect(item.bubble, isNull);
  });

  group('pantalla', () {
    testWidgets('a report with a table: painted and its link opens',
        (tester) async {
      final links = <(String, String?)>[];
      final backend = ChatBackend()
        ..kept = <String, List<VoiceHistoryItem>>{
          'ingeniera': <VoiceHistoryItem>[
            const VoiceHistoryItem(
                fromBruno: true, text: '¿cómo quedó?', jobId: 'v'),
            const VoiceHistoryItem(
                fromBruno: false,
                jobId: 'v',
                sessionId: 'sesion-vieja',
                text: '**Listo.**\n\n| Tema | Estado |\n|---|---|\n'
                    '| Fotos | bien |\n\n[Informe](/w/informe.md)'),
          ],
        };
      await _screen(tester, backend,
          onLink: (target, session) => links.add((target, session)));
      expect(find.byType(ChatBubble), findsNWidgets(2));
      expect(find.textContaining('**'), findsNothing);
      expect(find.textContaining('|---|'), findsNothing);
      expect(find.text('Estado', findRichText: true), findsWidgets);
      await tester.tap(find.textContaining('Informe', findRichText: true).last);
      await tester.pump();
      expect(links, <(String, String?)>[('/w/informe.md', 'sesion-vieja')]);
      await _close(tester);
    });

    testWidgets('what could not be sent comes back to the composer; each role '
        'keeps its own draft', (tester) async {
      final drafts = <String, ComposerDraft>{};
      final backend = ChatBackend()..failures = 2;
      final c = await _screen(tester, backend, drafts: drafts);
      final input = find.byKey(const ValueKey('voice-text-input'));
      expect(find.byType(ChatComposer), findsOneWidget);
      await tester.enterText(input, 'fijate esto');
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('voice-text-send')));
      await tester.runAsync(_settle);
      await tester.pump(const Duration(milliseconds: 50));
      String text() => tester.widget<TextField>(input).controller!.text;
      expect(text(), 'fijate esto');
      expect(find.textContaining('No pude mandarlo'), findsWidgets);
      c.selectRole('encargado');
      await tester.pump(const Duration(milliseconds: 50));
      expect(text(), '');
      await tester.enterText(input, '/algo para el encargado');
      expect(find.text('No matching commands'), findsNothing);
      c.selectRole('ingeniera');
      await tester.pump(const Duration(milliseconds: 50));
      expect(text(), 'fijate esto');
      expect(drafts['encargado']!.text, '/algo para el encargado');
      await _close(tester);
    });

    testWidgets('sending brings the chat back to the end', (tester) async {
      final backend = ChatBackend();
      final c = await _screen(tester, backend);
      for (var i = 0; i < 12; i++) {
        await tester.runAsync(() => c.sendText('mensaje $i'));
      }
      await tester.pump(const Duration(milliseconds: 50));
      final list = find.byKey(const ValueKey('voice-conversation'));
      await tester.drag(list, const Offset(0, 300));
      await tester.pump(const Duration(milliseconds: 50));
      double offset() =>
          tester.widget<ListView>(list).controller!.position.pixels;
      expect(offset(), greaterThan(100));
      await tester.runAsync(() => c.sendText('el último'));
      for (var i = 0; i < 10; i++) {
        await tester.pump(const Duration(milliseconds: 50));
      }
      expect(offset(), 0);
      expect(find.textContaining('el último', findRichText: true),
          findsWidgets);
      await _close(tester);
    });

    testWidgets('a voice note goes as Bruno talking; if it fails it stays and '
        'the retry is still his voice', (tester) async {
      final backend = ChatBackend()..failures = 2;
      await _screen(tester, backend);
      Future<void> tap(Finder what) async {
        await tester.tap(what);
        await tester.runAsync(_settle);
        await tester.pump(const Duration(milliseconds: 50));
      }

      await tap(find.byIcon(Icons.mic_rounded));
      await tap(find.byIcon(Icons.send_rounded));
      expect(find.textContaining('voice-note.m4a'), findsWidgets);
      expect(backend.sent, hasLength(2));
      await tap(find.byKey(const ValueKey('voice-text-send')));
      expect(backend.sent, hasLength(3));
      for (final message in backend.sent) {
        expect(message.voiceNote, isNotNull);
        expect(message.files, isEmpty);
        expect(message.clientId, backend.sent.first.clientId);
      }
      expect(find.text('lo que dije', findRichText: true), findsWidgets);
      expect(find.textContaining('voice-note.m4a'), findsNothing);
      await _close(tester);
    });

    testWidgets('older Bridge: the clip explains it', (tester) async {
      await _screen(tester, ChatBackend(features: const <String>[]));
      await tester.tap(find.byIcon(Icons.attach_file_rounded));
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.text(voiceAttachmentsUnsupported), findsOneWidget);
      await _close(tester);
    });
  });

  group('API', () {
    Map<String, Object?> turn() => <String, Object?>{
          'role_id': 'ingeniera', 'role_name': 'Ingeniera', 'voice': 'v',
          'session_id': 's', 'job_id': 'j', 'steered': true, 'message_id': 'm',
        };

    test('photos and the note go up apart, with the same id', () async {
      late http.Request request;
      final client = MockClient((r) async {
        request = r;
        return http.Response(jsonEncode(turn()), 202);
      });
      final backend = ApiVoiceBackend(
          ApiClient(baseUrl: 'http://bridge', client: client), rich: true);
      final sent = await backend.sendMessage(VoiceMessage(
        text: 'mirá',
        files: <XFile>[
          XFile.fromData(Uint8List(3), name: 'foto.png', path: 'foto.png'),
        ],
        voiceNote: XFile.fromData(Uint8List(3), name: 'n.m4a', path: 'n.m4a'),
        roleId: 'ingeniera',
        steer: true,
        clientId: 'c1',
      ));
      expect(sent.steered, isTrue);
      expect(request.url.path, '/voice/turn/attachments');
      final body = latin1.decode(request.bodyBytes);
      expect(body, contains('name="attachments"; filename="foto.png"'));
      expect(body, contains('name="voice_note"; filename='));
      for (final field in <String>['client_id', 'rich', 'steer', 'role_id']) {
        expect(body, contains('name="$field"'));
      }
    });

    test('an older Bridge without that route: a clear reason', () {
      final backend = ApiVoiceBackend(ApiClient(
          baseUrl: 'http://bridge',
          client: MockClient((_) async => http.Response('{}', 404))));
      expect(
          backend.sendMessage(VoiceMessage(files: <XFile>[
            XFile.fromData(Uint8List(1), name: 'a', path: 'a'),
          ])),
          throwsA(isA<VoiceMessageRejected>().having(
              (e) => e.reason, 'reason', voiceAttachmentsUnsupported)));
    });

    test('activities already here do not travel again; the call asks nothing',
        () async {
      final asked = <Uri>[];
      final client = MockClient((r) async {
        asked.add(r.url);
        return http.Response(
            jsonEncode(<String, Object?>{
              'status': 'running',
              'activities_version': 'v1',
              'activities': asked.length == 1
                  ? <Object>[
                      <String, Object>{'id': 'a', 'title': 'Leo', 'kind': 'tool'},
                    ]
                  : null,
            }),
            200);
      });
      final api = ApiClient(baseUrl: 'http://bridge', client: client);
      final backend = ApiVoiceBackend(api, rich: true);
      await backend.job('j');
      final second = await backend.job('j');
      expect(asked.last.queryParameters['known_activities'], 'v1');
      expect(second.bubble!.activities.single.title, 'Leo');
      await ApiVoiceBackend(api).job('j');
      expect(asked.last.query, isEmpty);
    });
  });

  test('aloud: the words, not the marks', () {
    expect(
        sanitizeTextForSpeech('## Listo\n- **Fotos**: _bien_\n- [x] `api`\n> ojo'),
        'Listo Fotos: bien api ojo');
    expect(sanitizeTextForSpeech('| Tema | Estado |\n|:---|---|\n| Fotos | bien |'),
        'Tema, Estado. Fotos, bien.');
    expect(sanitizeTextForSpeech('Mirá [el informe](/a/b_c.md) o https://x.com/a_b.'),
        'Mirá el informe o el enlace');
    expect(sanitizeTextForSpeech('5*3 en mi_archivo - y listo'),
        '5*3 en mi_archivo - y listo');
  });
}
