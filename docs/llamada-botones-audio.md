# Llamada, Equipo y Android Auto: botones de respuesta, micrófono, salida de audio y «a veces no me escucha»

App 1.0.0+213 (21/12/2026). Pedido de Bruno después de probar la 212 en su teléfono.

## «A veces no me escucha»: causas encontradas (pruebas de Bruno del 21/12 en BridgeProd)

Los 12 audios por streaming de esa mañana llegaron al rol (ninguno descartado por el
filtro); hubo 1 subida de respaldo (`/voice/turn`) descartada con 422 sin rastro de por
qué (el log del filtro era INFO y no se veía). Lo que sí se perdía:

1. **El comienzo de cada frase.** Al confirmar la voz, la app «guardaba» lo grabado
   antes (`takePcm(keepLast: …)`) pero descartaba ese valor: el stream nunca llevaba lo
   dicho antes de la detección (≥0,3 s de voz más la latencia del modelo). Ej.: «último
   que…» sin el «Lo», «mandes pero…». Ahora va en el primer fragmento.
2. **Lo dicho justo después del bip.** Al cortar el turno el micrófono quedaba cerrado
   mientras se subía y transcribía (~1–2 s). Ahora se reabre al instante.
3. **Una frase cortada en una pausa** salía como dos turnos y el rol contestaba el pedazo.
   Sin cambiar la pausa corta del bip (decisión de Bruno), si vuelve a hablar dentro de
   3 s y antes de oír la respuesta, la app manda la continuación (`continues=<job>`); el
   Bridge une los textos en un solo pedido y cancela la respuesta al pedazo.
4. **Un corte de red** tiraba el audio («No te entendí, repetilo»): ahora se reintenta
   una vez con la grabación completa.
5. **Frases cortas reales** («Gracias», «Chau», «Nos vemos») se descartaban siempre como
   inventos de Whisper; ahora pasan si hubo voz clara (≥300 ms). Si el teléfono midió voz
   clara (≥500 ms) y el Bridge no la encuentra, se transcribe igual y sólo se descarta si
   el texto es ruido.

## Registro de descartes (sin audio ni texto)

- Bridge: `.data/logs/voice-drops.jsonl` y línea `voice drop …` (WARNING) en el log, con
  motivo (`no_voice`, `transcript_noise`, `audio_disagree_kept`), ruta, duración, voz
  detectada, nivel, pico y voz medida por el teléfono.
- Teléfono: `POST /voice/drops` con métricas (`lost_network`, `quiet_over_reply`,
  `muted_while_talking`, `no_recording`; modo `call`/`equipo`).

## Llamada (pantalla del teléfono)

- Silenciar es un ícono de micrófono (tachado y ámbar cuando está silenciado), con
  descripción para TalkBack; Colgar sigue con texto; ambos más arriba, respetando la barra
  de navegación (edge-to-edge con insets + 40 dp). Enviar no cambia.
- Opciones del rol (`[[opciones: …]]`, nunca leídas en voz alta) como botones; tocar uno
  equivale a decirlo (misma barrera de orden explícita).

## Android Auto

- Opciones como filas en una pantalla que se apila sobre la de la llamada (las primeras
  que permita `CONTENT_LIMIT_TYPE_LIST`, máx. 4). Se saca al responder o cambiar, así el
  cupo de 5 pasos de plantillas no se agota en una llamada larga.
- Audio: el grabador ya no prende/apaga Bluetooth SCO en cada turno (`manageBluetooth:
  false`); en una llamada eso podía sacar el audio del auto. Si el auto (Bluetooth o
  proyección) se conecta con la llamada en curso, la llamada pasa sola al auto. El
  micrófono de la llamada usa la fuente de comunicación, que sigue al dispositivo que
  elige Telecom (el del auto).

## Equipo (fuera de la Llamada)

- Enviar: botón chico verde, sólo ícono, en la fila de Silenciar, Llamada (azul) y Salir.
- Salida de audio: Altavoz / Auricular / Bluetooth (sólo si hay uno conectado). Por
  defecto altavoz, o Bluetooth si está conectado; se recuerda. Las respuestas suenan como
  comunicación de voz y la ruta se fija con `setCommunicationDevice` (Android 12+).
- Panel de opciones (voz/texto, escuchar/leer, avisos) siempre plegado al abrir.

## Pruebas

- `pytest tests/test_voice_drops_continuation.py tests/test_voice_speech_guard.py tests/test_voice_mode.py tests/test_voice_delegation.py tests/test_voice_decision_options.py`
- `flutter test test/voice_llamada_botones_test.dart test/voice_mode_controller_test.dart`
