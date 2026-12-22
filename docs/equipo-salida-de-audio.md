# Equipo: el audio se queda en la salida elegida

App 1.0.0+217 (22/12/2026). Pedido de Bruno: con Altavoz elegido, a mitad de la
escucha pasaba a oírse bajo, como por el auricular.

## Causa (reproducida en Android 15, emulador con auricular agregado)

Android respeta la salida elegida (`setCommunicationDevice`) sólo mientras cree que la
app reproduce o graba. `audioplayers` arranca el `MediaPlayer` fijándole la velocidad
en vez de llamar a `start()`: el sistema recibe «stopped» en cada frase y nunca
«started». Con el micrófono apagado (Equipo abre silenciado, o escribiendo):

| Momento | Modo | Salida |
|---|---|---|
| Se abre Equipo | IN_COMMUNICATION | altavoz |
| ~6 s | NORMAL | altavoz |
| ~12 s, en plena respuesta | NORMAL | **auricular** |

Las respuestas siguientes salían enteras por el auricular. El volumen de voz no cambió
en ninguna medición: era la salida, no una bajada de volumen.

Segundo problema encontrado al medir: el grabador pedía su propio foco de audio y lo
perdía contra la respuesta de la propia app, así que se pausaba solo. El micrófono
quedaba mudo durante la respuesta (no se podía hablar encima) y también después.

## Arreglo

- `VoiceAudioRoute.hold/unhold`: mientras suena una respuesta hay una pista muda de voz
  que el sistema sí ve; si la salida se perdió antes, se repone antes de la primera
  frase (espera máxima 0,4 s; Bluetooth 1,5 s), y si el sistema la cambia en el medio se
  recupera (hasta 3 veces cada 10 s). Con la salida bien, cada frase no cambia nada.
  Se suelta 1,5 s después de la última frase.
- No actúa en la Llamada / Android Auto (rutea Telecom) ni durante una llamada de teléfono.
- En Equipo el grabador ya no pide foco propio (`AudioInterruptionMode.none`). La Llamada
  no cambia. La pausa del bip no cambia.

## Medir

`tool/audio_route_probe.dart` (Equipo real con Bridge simulado) y
`tool/audio_route_probe.py SALIDA ESCENARIO`. El emulador no trae auricular; para que se
comporte como un teléfono, y sólo hasta reiniciarlo: `adb root`, copiar
`/vendor/etc/primary_audio_policy_configuration.xml` agregando un `devicePort`
`AUDIO_DEVICE_OUT_EARPIECE` (en `attachedDevices`, `devicePorts` y una `route` desde
`primary output`), montarlo encima con `mount --bind` (contexto
`u:object_r:vendor_configs_file:s0`) y `setprop ctl.restart audioserver`.

Sin acreditar: teléfono real y Bluetooth real (el emulador no tiene).
