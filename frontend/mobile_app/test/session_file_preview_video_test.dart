import 'dart:async';

import 'package:codex_mobile_frontend/src/models/session_file.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/widgets/session_file_preview.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:video_player_platform_interface/video_player_platform_interface.dart';

class _FakeVideoPlatform extends VideoPlayerPlatform {
  _FakeVideoPlatform(this.size);
  final Size size;
  final _events = <int, StreamController<VideoEvent>>{};
  int _next = 0;

  @override
  Future<void> init() async {}

  @override
  Future<int?> create(DataSource dataSource) async => _start();

  @override
  Future<int?> createWithOptions(VideoCreationOptions options) async =>
      _start();

  int _start() {
    final id = _next++;
    final events = StreamController<VideoEvent>();
    _events[id] = events;
    events.add(VideoEvent(
        eventType: VideoEventType.initialized,
        duration: const Duration(seconds: 6),
        size: size));
    return id;
  }

  @override
  Stream<VideoEvent> videoEventsFor(int playerId) => _events[playerId]!.stream;

  @override
  Future<void> dispose(int playerId) async => _events.remove(playerId)?.close();

  @override
  Future<void> setLooping(int playerId, bool looping) async {}
  @override
  Future<void> play(int playerId) async {}
  @override
  Future<void> pause(int playerId) async {}
  @override
  Future<void> setVolume(int playerId, double volume) async {}
  @override
  Future<void> seekTo(int playerId, Duration position) async {}
  @override
  Future<void> setPlaybackSpeed(int playerId, double speed) async {}
  @override
  Future<Duration> getPosition(int playerId) async => Duration.zero;
  @override
  Widget buildView(int playerId) => const ColoredBox(color: Colors.blue);
  @override
  Widget buildViewWithOptions(VideoViewOptions options) =>
      const ColoredBox(color: Colors.blue);
  @override
  Future<void> setMixWithOthers(bool mixWithOthers) async {}
}

void main() {
  const screens = {
    'celular': Size(390, 844),
    'escritorio': Size(1366, 768),
    'escritorio grande': Size(1920, 1080),
  };
  const videos = {
    'horizontal': Size(1280, 720),
    'vertical': Size(720, 1280),
  };

  for (final screen in screens.entries) {
    for (final video in videos.entries) {
      testWidgets(
          'video ${video.key} y controles entran sin desplazar en ${screen.key}',
          (tester) async {
        VideoPlayerPlatform.instance = _FakeVideoPlatform(video.value);
        tester.view.physicalSize = screen.value;
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.reset);

        await tester.pumpWidget(MaterialApp(
          home: Scaffold(
            appBar: AppBar(title: const Text('video.mp4')),
            body: SessionFilePreview(
              file: SessionFile.fromJson(const {
                'name': 'video.mp4',
                'path': 'reports/video.mp4',
                'kind': 'binary',
                'content_type': 'video/mp4',
              }),
              apiClient: ApiClient(baseUrl: 'http://bridge.test'),
              sessionId: 'chat-1',
            ),
          ),
        ));
        await tester.pumpAndSettle();

        expect(find.byType(Scrollable), findsNothing);
        final frame =
            tester.getRect(find.byKey(const ValueKey('session-video-frame')));
        final controls = tester
            .getRect(find.byKey(const ValueKey('session-media-controls')));
        final play = tester.getRect(find.byTooltip('Reproducir'));
        // Whole video and every control are inside the visible screen.
        expect(frame.top, greaterThanOrEqualTo(0));
        expect(frame.left, greaterThanOrEqualTo(0));
        expect(frame.right, lessThanOrEqualTo(screen.value.width));
        expect(frame.bottom, lessThanOrEqualTo(controls.top));
        expect(controls.bottom, lessThanOrEqualTo(screen.value.height));
        expect(play.bottom, lessThanOrEqualTo(screen.value.height));
        // Proportion is preserved and the video uses the space it has.
        expect(frame.width / frame.height,
            moreOrLessEquals(video.value.aspectRatio, epsilon: 0.01));
        // It fills either the available width or the available height.
        expect(
            frame.width >= screen.value.width - 40 ||
                frame.height >= controls.top - 100,
            isTrue);
        expect(tester.takeException(), isNull);
      });
    }
  }
}
