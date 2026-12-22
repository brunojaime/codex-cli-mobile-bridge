# Equipo: una charla por rol (22/12/2026, app 1.0.0+214)

> Qué máquina atiende: [equipo-unico.md](equipo-unico.md).

Desde la 1.0.0+215 usa las burbujas y el cuadro de escritura del chat de agentes:
[Equipo con el chat de los agentes](equipo-chat-reutilizado.md).

Pedido de Bruno: al pasar de Ingeniera a Encargado se veían los mensajes de todos
juntos y no se sabía qué fue lo último que dijo cada uno.

## En la pantalla

- Con un rol elegido se ve sólo lo que Bruno y ese rol se dijeron. Al entrar o
  cambiar de rol la charla abre siempre al final, también tras cerrar la app.
- Si otro rol contesta o trae un aviso, su botón muestra un globito amarillo
  («Mensaje nuevo») **antes** del nombre; el número **después** del nombre sigue
  siendo el de pendientes. El globito se va al abrir ese rol. Lo último leído de
  cada rol se recuerda en el teléfono (por Bridge), así que también se marca lo
  que llegó con la app cerrada.
- La línea de Bruno aparece enseguida en la charla visible y, si el Bridge la
  resuelve para otro rol («Tesorero, …»), pasa a la de ese rol y la pantalla la
  sigue, salvo que Bruno ya haya cambiado de rol.
- Los botones de respuesta son de cada charla: contestarle a un rol no borra la
  pregunta abierta de otro. El tope de 80 líneas es por rol.
- La llamada del auto (`separateChats: false`) sigue con una sola conversación.

## En el Bridge

`GET /voice/history[?role=ingeniera&limit=40]` → `{"roles": {"ingeniera": [línea…]}}`,
de la más vieja a la más nueva (`voice_chat_history.py`). Junta todas las
sesiones del rol, porque rotan a las dos horas y al lanzar una ejecución. Texto
limpio: sin instrucciones ni `[[opciones: …]]`, que salen en `options` sólo en la
última línea. No incluye los turnos cortados que reemplazó una continuación ni el
«Ver resultado…» que el modo automático manda solo; sí los avisos anunciados sin
abrir (`notice_id`) y el «Ahora no» que contesta el propio Bridge.

La app une historial y vivo por `job_id`/`notice_id`, así nada se repite. Una
respuesta que quedó a medias (`status: pending`) se vuelve a pedir hasta que está;
se escribe, no se lee en voz alta.

`own_chat` (texto, audio y fin de stream): la app avisa que Bruno sólo ve la
charla del rol elegido. Un «dale» al Encargado no abre entonces el resultado que
ofreció la Ingeniera en su charla. No se manda al hablar en modo Escuchar, donde
el aviso de otro rol se oyó y se puede contestar.

## Compatibilidad

App nueva con Bridge viejo: `/voice/history` da 404 y las charlas arrancan vacías
como antes, ya separadas. App vieja con Bridge nuevo: no usa nada de esto y el
«sí» a un aviso funciona como siempre. El estado (`voice_mode_state.json`) suma
`history_sessions`, `history_marks` y `history_local`; un Bridge anterior los
ignora, así que volver atrás es sólo volver al commit previo.
