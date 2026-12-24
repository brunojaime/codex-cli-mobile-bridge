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

## Frases que nadie dijo, con el micrófono abierto (24/12/2026)

Con Bruno callado llegaron al rol «Así veamos.» y un texto roto terminado en «antically».

- **Causa**: el teléfono creyó oír voz, el Bridge no encontró nada (0 ms) y transcribía igual; sólo frenaba una lista de
  frases conocidas. Con ruido Whisper inventa también frases que no están en ninguna lista. Los registros lo confirman para
  el segundo mensaje. Del primero no quedaron números: el Bridge encontró al menos 200 ms de algo parecido a una voz.
- **No fue el altavoz**: el aviso leído antes del primero termina en «…envié mensajes» y se transcribe así, nunca como
  «Así veamos»; durante el segundo no sonaba nada.
- **Ahora** se mira la seguridad que informa el propio Whisper. Si el Bridge no encontró voz, tiene que estar seguro
  (`avg_logprob` ≥ -0,9 y temperatura ≤ 0,4). Si la encontró, sólo se descarta cuando falló en todos los intentos. Un texto
  corto con caracteres rotos se descarta siempre. La app muestra «No escuché nada» y sigue escuchando.
- **Queda anotado** en `voice-drops.jsonl` (sin texto ni audio) lo descartado (`transcript_unsure`, `transcript_broken`) y
  lo que pasó con menos de 0,6 s de voz (`brief_kept`), para poder ubicar la causa si vuelve a pasar.

Sólo con la transcripción de la Mac (`mlx_whisper`), que es la que informa esa seguridad; las demás siguen como antes, salvo
el texto roto.

Medido con un Bridge aislado y la transcripción real, mandando los audios como el teléfono (ruido de fondo y frases de hasta
2 s, sacados de notas de voz reales, con el teléfono diciendo que oyó 864 ms de voz en cada ruido):

| | Antes | Ahora |
|---|---|---|
| 46 ruidos: frases inventadas que llegaron al rol | 5 | 0 |
| 36 frases reales: llegaron al rol | 30 de 30 probadas | 35 de 36 |

La que falta es «Volvamos al estado.», que antes llegaba como «Molamba talented». Límites: el ruido no es el de aquella
charla, cuyo audio no se guardó, y un murmullo o la voz de otra persona cerca sigue contando como voz.

## «Gracias.» que nadie dijo (24/12/2026, segunda vuelta)

A las 15:31 llegaron dos «Gracias.» con Bruno callado, ya con lo anterior instalado.

- **No fue un envío repetido**: fueron dos grabaciones distintas, de 0,3 y 0,7 s de voz según el teléfono.
- **Causa**: Whisper escribe «Gracias.» hasta con silencio total, y dice estar seguro. Por eso la seguridad no sirve para esta
  frase. Lo único que la frenaba era tener menos de 0,3 s de voz, y un murmullo los supera. Además ese caso no se anotaba.
- **Ahora**, si el turno es sólo una frase corta de ésas («Gracias», «Muchas gracias», «Chau»…), se transcribe otra vez el
  mismo audio repetido, con 1 s de pausa. Si se dijo, sale dos veces; si es inventada, no. Sólo esos turnos tardan más
  (medio segundo, aproximadamente). Si la comprobación no se puede hacer, la frase pasa como antes.
- **Queda anotado** en `voice-drops.jsonl`: `phrase_invented`, `phrase_confirmed` o `phrase_unchecked`, con sus números.

Medido con la transcripción de la Mac. Los falsos son pedazos de notas de voz reales, bajos, lejanos, deformados o al revés,
donde el Bridge oye 0,2 s de voz o más y Whisper escribe una de esas frases. Los verdaderos son voces humanas de Wikimedia Commons y
voces sintéticas, con y sin ruido.

| | Antes | Ahora |
|---|---|---|
| Frases inventadas que llegan al rol | 32 de 39 | 0 de 39 |
| Frases dichas de verdad que llegan | 30 de 30 | 30 de 30 |

Pegar las dos copias sin pausa perdía «Muchas gracias» de dos personas. Límites: el audio de aquellos dos turnos no se
guardó, y si otra persona dice «gracias» cerca del teléfono sigue siendo un «gracias» de verdad.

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

## Smart Turn, medido y descartado (24/12/2026)

[Smart Turn v3.2](https://github.com/pipecat-ai/smart-turn) (8,7 MB, BSD-2) escucha la entonación y dice si la persona
terminó. Se midió con 72 notas de voz reales: mismo Silero y mismas reglas que la app, y Smart Turn consultado a los 0,55 s
de silencio, con tope de 2 s si dice «sigue». Un corte equivocado es una pausa de la nota donde el turno se habría mandado.

| Qué decide | 15 pausas al pensar | 91 pausas a mitad de frase | Las 175 pausas | Demora media agregada |
|---|---|---|---|---|
| Hoy: Silero 0,55 s | 15 | 91 | 175 | — |
| Smart Turn (umbral 0,5) | 7 | 49 | 122 | +72 ms (+33 ms en los 15 finales) |
| Silero 0,65 s, sin modelo | 8 | 69 | 126 | +100 ms |
| Silero 0,70 s, sin modelo | 7 | 66 | 119 | +150 ms |

- **En los 30 audios pedidos cumple justo** (15 → 7), **pero no se sostiene** en todas las pausas: baja 30 % (entre 23 % y
  38 %). Elegir el umbral con unas notas y probarlo en otras llega a 36 %, con +105 ms.
- **Casi lo mismo da esperar 0,1 s más.** Smart Turn sólo se destaca en frases cortadas al medio. Si la frase quedó
  completa y Bruno sigue con otra, no ayuda: 33 de 39 cortadas igual.
- **La app ya repara la mayoría**: si Bruno sigue hablando dentro de los 3 s y la respuesta no empezó, une las dos partes
  (`continueWithin`). Por duración, 170 de las 175 pausas entran en ese margen. Es una cuenta, no una prueba en el teléfono.
- **Consultarlo a los 0,2 s** (respuesta más rápida) empeora: 434 cortes, porque también corta pausas mínimas.
- La versión grande (32 MB) da 110 cortes; tampoco llega a la mitad.
- Costo de cálculo: 33 ms por consulta en la Mac, un núcleo. No se midió en un teléfono.

Límites: son notas dictadas, no charlas con el Equipo, y casi todas de una sola persona. En 34 de los 72 finales la grabación
termina casi con la voz, y el silencio se completó con ruido de fondo de la misma nota. Las etiquetas las puso el agente
leyendo la transcripción.

No se cambió nada de la app ni la pausa de 0,55 s. **Volver a mirar** si sale una versión con precisión publicada en español.
Para repetirlo: `frontend/mobile_app/tool/turn_end/`.
