# Llamada y modo voz: fin de habla por voz humana, «Enviar» y pantalla de llamada

App 1.0.0+212 (20/12/2026). Pedido de Bruno tras probar la Llamada en su teléfono:
al callarse no se mandaba lo dicho (había que tocar algo) y con silencio o ruido
llegaban frases inventadas («Gracias.»).

## Causa (reproducida)

El fin de habla se decidía por volumen: el pico de cada tramo de 100 ms por encima
de -38 dBFS contaba como voz. En la llamada (fuente `voiceCommunication` con ganancia
automática) y en el auto (motor), el ruido de fondo queda siempre por encima, así que
la charla nunca terminaba, o arrancaba con ruido y Whisper lo transcribía como
«Gracias.». Con los audios de prueba (`frontend/mobile_app/test/fixtures/voice_vad`,
voz sintética sobre motor y ambiente) el 100 % de los tramos de motor/ambiente pasaba
el umbral (`test/voice_activity_test.dart`, «the old volume threshold…»).

## Qué cambió

- **Detector de voz humana en el teléfono**: Silero VAD (red neuronal, 640 KB,
  `assets/vad/silero_vad.onnx`) con sherpa-onnx, cuadros de 32 ms. Un cuadro cuenta
  como voz si el modelo dice voz **y** está por encima del **piso de ruido
  adaptativo** (se aprende de lo que no es voz: baja rápido, sube lento). Motor o
  ambiente constantes nunca son voz ni impiden cortar.
  `lib/src/services/voice_activity.dart` (`VoiceActivityTracker`),
  `silero_speech_classifier*.dart`. Sin el modelo (web, falla de carga) queda sólo el
  piso de ruido con más margen.
- **Fin de habla**: 0,55 s sin voz humana (más ~0,1 s del modelo); en las pruebas el
  turno sale 0,6–0,95 s después de que termina la voz, también con motor y ambiente.
- **Interrupción por voz (barge-in)**: igual que antes (-30 dBFS sostenido 400 ms)
  y además tiene que ser voz humana: nunca interrumpe más que antes.
- **«Enviar»** (`VoiceModeController.sendNow`): manda ya lo dicho y el rol se pone a
  trabajar. Botón verde grande en Equipo (con micrófono activo), en la pantalla de
  llamada del celular, en la notificación de la llamada y en la pantalla de la app en
  Android Auto durante la llamada (la pantalla de llamada del auto es de Android: ahí
  Silenciar sigue mandando lo dicho).
- **Silenciar** sigue mandando lo dicho.
- **Pantalla de llamada en el celular** (`CallScreenActivity`, nativa): rol, estado,
  lo que dijiste y la última respuesta, Enviar, Silenciar/Activar y Colgar. Se abre al
  tocar «Llamada» en Equipo y al tocar la notificación; se cierra sola al colgar.
  Salir de la pantalla no corta la llamada. Misma conversación del rol que antes.
- **Bridge (backend)**: `voice_speech_guard.py`. Antes de transcribir un turno hablado
  revisa con Silero (el de faster-whisper) que haya voz humana; después descarta frases
  inventadas típicas («Gracias.», «¡Suscríbete al canal!», Amara.org…). Responde 422
  `no_speech` y la app muestra «No escuché nada» sin mandar nada al rol. Lo escrito a
  mano pasa siempre. `VOICE_MODE_SPEECH_GUARD=false` lo apaga.
- APK: librerías nativas sólo `arm64-v8a` y `x86_64` (teléfono y emulador).

## Pruebas

- `flutter test test/voice_activity_test.dart test/voice_mode_controller_test.dart`
  (modelo real sobre silencio, motor, ambiente y voz sobre cada uno; controlador,
  Enviar, Silenciar, «sólo ruido», sesión de llamada).
- `pytest tests/test_voice_speech_guard.py tests/test_voice_mode.py tests/test_voice_delegation.py`.
- Audios de prueba: `python3 frontend/mobile_app/tool/make_vad_fixtures.py` (macOS, `say`).

## Pendiente de probar en real

Teléfono real (llamada y Equipo) y auto (Android Auto con ruido de motor). En el
emulador no hay micrófono real (la Mac mini no tiene) ni Android Auto (DHU no anda).
Si corta en medio de una pausa larga al pensar, subir `voiceEndSilence`; si tarda en
cortar, bajarlo (`VoiceVadSettings`).
