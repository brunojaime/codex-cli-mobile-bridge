# Equipo: charlar con el rol y ejecutar sólo con la orden de Bruno (20/12/2026)

Reemplaza el modelo del 18/12 («cada pedido se delega solo en un chat del
proyecto»). Pedido de Bruno: hablar directo con el Encargado, la Vendedora, el
Tesorero o la Ingeniera; que el rol se meta en el proyecto, investigue y
responda; y que sólo cuando él diga explícitamente «listo, mandalo a ejecutar»
se lance la ejecución.

## Charla

- Ninguna frase se delega por reglas de texto. Todo va al agente del rol, que
  investiga él mismo cualquier proyecto (código, docs, informes, `git log`,
  `git status`) por su ruta. La lista «carpeta: ruta» de los proyectos va en el
  primer turno de cada sesión; los siguientes llevan sólo el tablero y las
  reglas de voz/lectura.
- El rol no modifica archivos, no hace commits, no publica ni manda mensajes:
  eso es una ejecución. Si conviene cambiar algo, lo propone y espera.

## La excepción: fallas claras (23/12/2026)

Una falla clara no se le cuenta a Bruno ni espera su orden: se entrega en `/voice/fallas` y se corrige sola en dev. Es una vía aparte, con
las reglas en el servidor; el 409 de abajo no cambia. Ver [correcciones.md](correcciones.md).

## Ejecución

- Con la orden explícita, el rol llama a `POST /voice/executions`
  (`role`, `project`, `brief`). El `brief` es el pedido completo armado por el
  rol (objetivo, decisiones, detalles, lo investigado, cómo se verifica); el
  Bridge le suma la charla textual reciente de la sesión del rol.
- Barrera determinística: si lo último que dijo Bruno en esa sesión no es una
  orden (una pregunta como «¿qué opinás de hacer el commit?»), responde 409 y el
  rol tiene que preguntar. Cuentan imperativos («mandalo», «hacelo», «dale»,
  «pasalo a QA», «corregilo»), o empezar con «sí / listo / ok». El criterio de
  cuándo lanzar es del rol (Claude); la barrera sólo frena lo evidente.
- El chat de ejecución lleva un título corto y real de lo pedido (primero el
  pedido limpio de muletillas como «Pedido de Bruno (por voz):»; enseguida el
  modelo de resúmenes lo reemplaza por 3–6 palabras, salvo que Bruno ya lo
  haya renombrado). El rol dueño del tema ([duenos.md](duenos.md)) queda en `origin_role` de la sesión
  y la lista de chats lo muestra chiquito en la línea «Inicio» («vía
  Ingeniera»); los chats abiertos a mano no muestran nada. El push y los
  botones Escuchar/Leer reconocen la ejecución por ese metadato. Los chats
  viejos «Encargo · …» se migran solos al arrancar (título limpio + rol) y
  el prefijo se sigue reconociendo por compatibilidad. Cierra con `PARA BRUNO: …` y la bandera
  `EJECUCIÓN: TERMINADA` cuando terminó todo; `DECISIÓN: …` si necesita a
  Bruno. Sin bandera ni decisión queda «detenido».
- Con poco disco en la Mac, puede ir a otra máquina o quedar en cola con el motivo: ver [espacio.md](espacio.md).
- Para seguir la misma ejecución (responder su decisión, «pasalo a QA»,
  corregir): `POST /voice/executions/{id}/message`, con la misma barrera.
- Para **cancelar** una que espera su decisión: `POST /voice/executions/{id}/cancel`
  (`role`: el que lo escuchó, aunque sea de otro). Lo último que dijo Bruno tiene
  que ser una cancelación («cancelá lo de RD», «no preguntes más sobre estas»);
  si no, 409. Un «cancelalo» suelto vale sólo para la que tiene adelante. No
  lanza ni manda nada: queda «cancelado por Bruno», sale de Pendientes, del
  resumen y de los conectores, y un mensaje suyo la retoma. Una que está
  trabajando no se corta por acá (422).
- `POST /voice/delegations` y `/voice/delegations/{id}/message` quedan como
  alias con la misma barrera.

## Pin y compactación

- El tablero (`VOICE_MODE_DELEGATION_STATE_PATH`) guarda cada ejecución como
  pin. Un hilo del backend mira cada 5 s los chats de ejecución, también con la
  app cerrada; el primer final de cada respuesta crea un **resultado** (una sola
  vez por mensaje).
- Tras lanzar (o seguir) una ejecución, la sesión del rol se compacta en
  segundo plano cuando queda libre: resumen con Sonnet (las ejecuciones en una
  línea, lo demás vigente) y la charla sigue en una sesión nueva con ese
  resumen y el tablero. Si Bruno sigue hablando mientras se calcula, se
  reintenta en la próxima vuelta sin perder nada.

## Resultados y modos de aviso

Modo en `GET/PUT /voice/settings` (`notice_mode`: `auto`, `semi`, `manual`;
por defecto `semi`), elegible en la pantalla Equipo.

Desde el 24/12/2026 todos los roles se cuentan en **un solo aviso y un solo resumen**: ver [resumen.md](resumen.md).

- **Automático:** la app abre el resumen enseguida, sin preguntar.
- **Semiautomático:** «Tengo novedades de Nienfos. ¿Te cuento?». «Sí» lo cuenta; «no» lo deja en pendientes sin gastar un turno; cualquier
  otra frase sigue la charla normal.
- **Manual:** no se anuncia nada; está la lista, y «contame las novedades».
- **Pendientes:** `GET /voice/results` (sin ver primero; `?all=true` incluye los
  vistos). En la app, botón «Pendientes» con contador: cada resultado se
  expande (qué se mandó, qué respondió), se le puede escribir qué hacer
  («revisalo, pensalo corto») y «Verlo con <rol>» lo abre en la sesión del rol
  dueño. «Archivar» → `POST /voice/results/{id}/seen`.
- Un resultado queda pendiente hasta que se cuenta, se abre o se archiva; una decisión, hasta que se resuelve. Un resultado nuevo
  de la misma ejecución reemplaza al anterior sin ver.

### Pendientes por rol (20/12/2026, app 1.0.0+207)

- Cada resultado guarda el rol dueño del tema (`role_id`), que desde el 24/12/2026
  lo decide el proyecto y no quién lo lanzó: ver [duenos.md](duenos.md). La lista y
  los avisos se separan por rol: `GET /voice/results?role=ingeniera` devuelve
  sólo los de ese rol (sin `role`, todos, como antes; rol desconocido → 422).
  La respuesta trae siempre `pending_by_role` con el contador de cada rol.
- `GET /voice/notices/next?role=…` (opcional) filtra igual. Trae
  `role_label`, `pending` (del rol) y `pending_all`. El aviso es uno para todos los roles.
- Abrir un resultado sigue la charla con su rol. Charlar o actuar desde otro
  rol no marca vistos los pendientes ajenos: si otro rol le manda algo a una
  ejecución (`/voice/executions/{id}/message` con `role`), el resultado sin ver
  del dueño queda en su lista.
- App: cada rol muestra su contador en la pantalla Equipo; «Pendientes» abre
  los del rol en pantalla, con selector de rol en la hoja.

### Modo leer como chat de lectura (app 1.0.0+207)

- En «Leer» la charla ocupa casi toda la pantalla (letra 18, interlineado
  amplio, burbujas anchas, scroll con la respuesta nueva abajo, a la vista).
- Roles, Voz/Texto, Escuchar/Leer, Auto/Semi/Manual y Pendientes van en un
  panel colapsable. Plegado muestra una línea con lo vigente
  («Texto · Leer · Semi · 3 pendientes (+1)», el número entre paréntesis
  son los de los otros roles) y un acceso directo a
  Pendientes; al tocarla se despliega todo. Arranca plegado y recuerda la
  última elección (`voice_team_read_panel_collapsed_v1`).
- Con voz en modo leer, micrófono y salir pasan a una barra fina abajo.
- En «Escuchar» la pantalla queda como antes.

## Verificación 20/12/2026

- Pruebas: `tests/test_voice_delegation.py` (reescrito), `tests/test_voice_mode.py`,
  `tests/test_push_notifications.py`: 53 en verde. Flutter
  `voice_mode_controller_test` 25 en verde (automático, semiautomático, manual,
  lista con expandir/escribir/abrir).
- Bridge aislado (puerto 8001, Claude Sonnet 5.5, repos de juguete PATSA y Polo
  Barber): el Encargado investigó el login de PATSA sin abrir chats; con «Listo,
  mandalo a ejecutar» lanzó la ejecución con el pedido completo; la sesión se
  compactó; el chat de ejecución cerró con la bandera; semiautomático «no» dejó
  el resultado pendiente; abierto desde la lista con una indicación, el
  Encargado lo revisó con criterio propio; «sumale el viewport, dale, mandalo»
  fue al mismo chat de ejecución; en automático, el resultado lo contó el
  Encargado mientras se hablaba con el Tesorero; el Tesorero lanzó precios de
  Polo y el «sí, veamos» se lo abrió a él. La barrera frenó con 409 un intento
  de lanzar después de una pregunta.

## Botones de respuesta rápida (20/12/2026)

Cuando un rol (Encargado, Vendedora, Tesorero, Ingeniera) le pide una decisión
a Bruno, pregunta igual que siempre y además cierra su respuesta con una línea
`[[opciones: Sí, mandalo | No]]` (2 a 4 opciones propias del caso, regla
`DECISION_RULES` en `voice_mode_service.py`).

- El Bridge saca esa línea de todo lo que se lee o se muestra (`response`,
  `commentary`, `spoken_text`, también a medio escribir mientras se genera, y la
  vista previa del push) y la entrega aparte en `GET /voice/jobs/{id}` →
  `options`, sólo con la respuesta terminada (`voice_decision_options.py`).
- La app (Equipo) las muestra como botones grandes debajo de la respuesta.
  Tocar uno manda ese texto como mensaje de Bruno al rol que preguntó (igual
  que si lo dijera). Al tocar, hablar o escribir otra cosa, los botones
  desaparecen; si Bruno ya dijo otra cosa antes de que termine la pregunta, no
  aparecen.
- La barrera de orden explícita no cambia: «Sí, mandalo», «Dale, pasalo a QA»
  o «Mandalo con el camino corto» son órdenes; «No», «Todavía no», «Esperá» no.
  Se reforzó: «No, dejalo…» o «No, seguí investigando» ya no cuentan como orden
  (sí «No, mandalo a Polo», que corrige el destino).
- Bridges viejos no mandan `options` y apps viejas lo ignoran: el marcador ya
  no aparece en ninguna.

Verificación: `tests/test_voice_decision_options.py` (extracción, marcador a
medias, los 4 roles, sí/no/QA/caminos, de punta a punta contra la API con 200 y
409) y `test/voice_quick_answers_test.dart`. Bridge aislado con Claude: el
Encargado propuso «Sí, mandalo con ícono provisorio / Esperá, tengo el logo /
No»; «No» no lanzó nada y «Sí, mandalo» lanzó con 200; la Ingeniera ofreció
«Sí, mandalo con el corto / Mandalo con el largo / Todavía no» y el primero
lanzó; «Sí, pasalo a QA» siguió la ejecución con 200; Tesorero y Vendedora
propusieron opciones propias y las respuestas comunes no trajeron botones.

## Una orden, una ejecución (24/12/2026)

- La orden es el mensaje de Bruno más el pedido. Si el rol repite el mismo pedido (se cortó, no vio la respuesta), se devuelve la
  ejecución que ya salió; otro pedido con el mismo sí («mandá los dos») sale aparte. Vale igual para un mensaje a una ejecución.
- Primero se anota en el tablero y después sale. Si un corte la deja anotada sin arrancar, a los 2 minutos figura como falla.
- El tablero guarda 60, pero sólo descarta lo cerrado: una decisión, una pausa, una espera o algo que corre no se caen nunca.
- No cuentan como orden lo que escribe el programa al abrir algo («Ver: …») ni un sí que enseguida frena («sí, pero todavía no»).
- Un tablero que no se puede leer se aparta como `….danado-<fecha>` antes de empezar otro.
