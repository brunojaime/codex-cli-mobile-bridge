# Modo voz: respuesta en vivo y audio en vivo (19/12/2026, app 1.0.0+201)

Pedido de Bruno: menos espera en el modo Boss.

## Qué cambió

1. **Acuse local.** Se quitó el acuse generado por Haiku. Al terminar de hablar el
   teléfono toca un sonido corto propio (dos notas, generado en la app, sin red
   ni modelo). El backend ya no llama a ningún modelo por turno; `quick_ready`
   queda en `true` y `quick_reply` en `null` para apps viejas.
2. **Respuesta frase por frase.** `GET /voice/jobs/{id}` devuelve `spoken_text`:
   todo lo que el agente escribió hasta ahora (bloques terminados + el texto
   parcial del bloque en curso, que viene de `--include-partial-messages`). Sólo
   crece al final, también entre llamadas a herramientas. La app sondea cada
   0,3 s, corta frases completas (`. ! ? … : ;` seguidos de espacio, o salto de
   línea), pide la voz de cada frase apenas llega (pre-síntesis) y las lee en
   orden. La interrupción por voz y el toque siguen cortando todo.
3. **Audio en vivo.** El micrófono graba PCM16 mono 16 kHz por stream. Al
   detectar voz la app abre `POST /voice/stream`, sube fragmentos cada 0,7 s
   (`POST /voice/stream/{id}/audio`, cuerpo binario) y muestra la
   transcripción parcial que devuelve el Bridge (Whisper en la GPU sobre lo
   acumulado). Al terminar manda sólo el último pedazo a
   `POST /voice/stream/{id}/finish?role_id=` que transcribe todo y crea el
   turno. Si algo del stream falla, sube la grabación completa como WAV al
   `POST /voice/turn` de siempre. `DELETE /voice/stream/{id}` descarta.
4. **Resúmenes con Sonnet 5.5.** `VOICE_MODE_SUMMARY_MODEL` (por defecto
   `claude-sonnet-5-5`; vacío lo apaga) resume los avisos de proyectos
   delegados y la charla al rotar la sesión. `VOICE_MODE_QUICK_MODEL` ya no
   existe (si quedó en un `.env` se ignora). El resumen de un aviso se calcula
   fuera del candado del tablero: los turnos no esperan al modelo y el aviso
   sale en la próxima vuelta del lazo (≤ 10 s).

## ¿Mandar el texto parcial al agente para que arranque antes?

Evaluado y no hecho. El agente actuaría sobre un pedido a medias («Tesorero,
contame…» sin el resto) y habría que cancelar y relanzar en cada cambio, con
costo y riesgo de que haga algo con media orden. La ganancia sería sólo la
transcripción final (~0,4 s medidos), porque el audio ya está en el Bridge
cuando Bruno termina de hablar.

## Medido en la Mac (backend aislado, Opus 5.5 real, audio real de 6 s)

- Parciales en pantalla desde ~1,7 s de habla, cada ~0,8 s.
- Fin del turno → turno creado: 0,41 s (antes: subida del archivo + 0,35 s).
- Turno creado → primeras palabras del agente: ~1,3 s; primera frase completa
  ~2 s (antes se esperaba la respuesta entera).

## Equipo: voz o texto, escuchar o leer (1.0.0+202)

La pantalla del modo voz pasa a ser «Equipo»: los mismos cuatro roles y las
mismas sesiones, con dos botones arriba:

- **Voz / Texto** (cómo habla Bruno). En Texto el micrófono queda apagado y
  aparece una caja para escribir (`POST /voice/turn/text`); nombrar al rol al
  principio lo elige igual que por voz.
- **Escuchar / Leer** (cómo responde el equipo). En Leer no se sintetiza nada:
  la respuesta se escribe en vivo y los avisos de trabajos se muestran y se
  marcan vistos. Es la misma preferencia que los botones Escuchar/Leer de las
  notificaciones. El Bridge recibe `output=read` y el agente puede responder un
  poco más largo (`READ_RULES`).

La charla escrita se ve siempre, en los cuatro modos. Se recuerda la última
elección. Al conectarse un audio Bluetooth (el auto, o auriculares) la
pantalla pasa sola a Voz + Escuchar.
