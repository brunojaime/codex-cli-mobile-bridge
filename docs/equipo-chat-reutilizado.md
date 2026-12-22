# Equipo con el chat de los agentes (22/12/2026, app 1.0.0+215)

> Qué máquina atiende: [equipo-unico.md](equipo-unico.md).

Pedido de Bruno: que la charla de Equipo se vea y funcione como el chat normal de
los agentes, **reutilizando** sus piezas. Lo propio de Equipo sigue igual: cuatro
roles con una charla cada uno, botones de respuesta, pendientes y avisos, Voz/Texto,
Escuchar/Leer, abre silenciado y nada se ejecuta sin orden explícita. La llamada y
Android Auto no cambian. Base: [una charla por rol](equipo-charla-por-rol.md).

## Piezas compartidas (app)

| Pieza | Archivo | Quién la usa |
|---|---|---|
| Burbuja (Markdown, enlaces, fotos, hora, actividad) | `widgets/chat_bubble.dart` | los dos chats |
| Cuadro de escritura (texto, fotos, archivos, pegar, nota de voz) | `widgets/chat_composer.dart` | los dos chats |
| Recorte y dibujo sobre una foto | `widgets/image_attachment_editor.dart` | el cuadro de escritura |
| Lista de Equipo: burbuja + botones | `widgets/team_conversation.dart` | Equipo |

El cuadro salió de `chat_screen.dart` moviendo el código, sin copias. Sus parámetros
nuevos (`hintText`, `slashCommandsEnabled`, `activeJobLabel`,
`attachmentsUnavailableText`, claves) valen por defecto lo que hacía antes. Un cambio
en el cuadro o en la burbuja alcanza a las dos pantallas: probar ambas.

## Escribirle a un rol que está trabajando

- Lo escrito y las notas de voz del cuadro van con `steer`: si el rol tiene una tarea
  **ejecutándose**, entra en ella (`steer_job`) y la respuesta es una sola, con el
  mismo `job_id`, debajo de lo agregado. Si no se puede, sale como turno siguiente.
- Nunca se inyectan: los adjuntos (van como turno siguiente, igual que en el chat de
  agentes), los botones de respuesta, el «sí/no» a la oferta de un aviso, la
  continuación de una frase cortada ni lo dicho a otro rol nombrándolo.
- La barrera de ejecutar (409) mira lo último que dijo Bruno **desde que llega**: un
  «sí, mandalo» agregado cuenta como orden; un «pará» o «no», también. El nombre de un
  archivo («mandalo.pdf») no es una orden.
- `client_id` identifica el envío. El reintento, automático o a mano, devuelve el mismo
  turno. Si no salió, el texto o los adjuntos vuelven al cuadro.

## API

- `GET /voice/roles` suma `features: ["attachments", "steering", "rich"]`.
- `POST /voice/turn/attachments` (multipart): `attachments[]`, `voice_note`, `text`,
  `role_id`, `output`, `own_chat`, `rich`, `steer`, `client_id`. `voice_note` es Bruno
  hablando; un audio en `attachments` es sólo un archivo.
- `POST /voice/turn/text` suma `rich`, `steer`, `client_id`. El turno responde
  `steered`, `message_id` y `attachments`.
- `rich` pide respuestas con Markdown al leer (escuchando siguen siendo habladas) y, en
  `/voice/history` y `/voice/jobs/{id}`, lo que pinta la burbuja: `activities`, `reply`,
  `phase`, `elapsed_seconds`. `known_activities` evita mandar de nuevo las mismas.
- `/sessions/{id}/files`: las sesiones «Voz · Rol» pueden abrir por ruta absoluta
  archivos de cualquier proyecto del Bridge, porque los roles investigan todos. Las
  demás siguen limitadas a su proyecto.

Al leer en voz alta se dicen las palabras, no los símbolos (`sanitizeTextForSpeech`).

## Compatibilidad y vuelta atrás

- App nueva con Bridge viejo: no hay `features`; el texto y la voz funcionan como antes
  y el clip avisa que ese Bridge todavía no acepta adjuntos.
- App vieja con Bridge nuevo: no manda los campos nuevos y todo sigue igual.
- El estado suma `submissions`; un Bridge anterior lo ignora. Volver atrás es volver al
  commit previo y a la app 214.

## Pruebas

`tests/test_voice_team_chat.py` (Bridge) y `frontend/mobile_app/test/team_chat_test.dart`.
