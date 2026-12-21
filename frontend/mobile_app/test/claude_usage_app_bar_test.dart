import 'dart:convert';
import 'dart:io';

import 'package:codex_mobile_frontend/src/models/server_health.dart';
import 'package:codex_mobile_frontend/src/screens/chat_screen.dart';
import 'package:codex_mobile_frontend/src/services/chat_notification_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  for (final width in <double>[360, 412]) {
    testWidgets('barra del celular (${width.toInt()} dp): uso y PROD sin pisarse', (tester) async {
      if (const bool.fromEnvironment('USAGE_SHOT')) {
        for (final e in {'Roboto': ['Roboto-Regular.ttf', 'Roboto-Medium.ttf', 'Roboto-Bold.ttf'], 'MaterialIcons': ['MaterialIcons-Regular.otf']}.entries) {
          final l = FontLoader(e.key);
          for (final f in e.value) {
            l.addFont(Future.value(ByteData.view(File('/opt/homebrew/share/flutter/bin/cache/artifacts/material_fonts/$f').readAsBytesSync().buffer)));
          }
          await l.load();
        }
      }
      tester.view.physicalSize = Size(width * 3, 900 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      SharedPreferences.setMockInitialValues(<String, Object>{});
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          const MethodChannel('com.llfbandit.record/messages'), (_) async => null);
      final client = MockClient((_) async => http.Response(jsonEncode({
            'actualizado': DateTime.now().toIso8601String(),
            'barras': [
              {'clave': 'w', 'nombre': 'Semana, todos los modelos', 'porcentaje': 28},
            ],
          }), 200));
      await tester.pumpWidget(MaterialApp(
        theme: ThemeData(brightness: Brightness.dark, fontFamily: 'Roboto'),
        home: ChatScreen(
          initialApiBaseUrl: 'https://bridge.example.invalid',
          notificationService: const NoopChatNotificationService(),
          enableServerBootstrap: false,
          initialServerHealthOverride: _health(environment: 'prod'),
          claudeUsageHttpClient: client,
        ),
      ));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('claude-usage-button')), findsOneWidget);
      expect(find.text('28'), findsOneWidget);
      expect(find.text('PROD'), findsOneWidget);
      // El indicador de entorno debe quedar entero a la izquierda del de uso.
      final prod = tester.getRect(find.byKey(const ValueKey<String>('environment-identity-badge')));
      final usage = tester.getRect(find.byKey(const ValueKey('claude-usage-button')));
      expect(prod.right <= usage.left, isTrue, reason: 'PROD $prod pisa uso $usage');
      if (const bool.fromEnvironment('USAGE_SHOT')) {
        await expectLater(find.byType(AppBar), matchesGoldenFile('/tmp/usage-cap/shot/barra-${width.toInt()}.png'));
      }
    });
  }
}

ServerHealth _health({
  required String environment,
  String? stageId,
  String? branch,
  String backendUrl = 'https://bridge.example.invalid',
  String appChannel = 'prod',
  String appLabel = 'Codex Mobile Bridge',
  String updaterChannel = 'prod',
  String color = '#55D6BE',
  Map<String, dynamic>? stageRuntime,
}) {
  return ServerHealth.fromJson(
    <String, dynamic>{
      'server_name': environment,
      'backend_mode': 'local',
      'projects_root': '/projects',
      'audio_transcription_backend': 'disabled',
      'audio_transcription_resolved_backend': 'disabled',
      'audio_transcription_ready': false,
      'speech_synthesis_backend': 'disabled',
      'speech_synthesis_ready': false,
      'tailscale_installed': false,
      'tailscale_online': false,
      'environment_identity': <String, dynamic>{
        'environment': environment,
        'mode': stageId == null ? 'normal' : 'stage',
        'stage_id': stageId,
        'branch': branch,
        'backend_url': backendUrl,
        'app_channel': appChannel,
        'app_label': appLabel,
        'updater_channel': updaterChannel,
        'color': color,
        'allowed_capabilities': <String>[],
        'denied_capabilities': <String>[],
        if (stageRuntime != null) 'stage_runtime': stageRuntime,
      },
    },
  );
}
