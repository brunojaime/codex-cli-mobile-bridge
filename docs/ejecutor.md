# Agentes aparte del Bridge

Con la opción encendida, cada agente (Claude o Codex) corre en un proceso propio. El Bridge se puede
actualizar, reiniciar o caer: el agente sigue y, al volver, el Bridge se reconecta solo.

## Encender y apagar

En el `.env` del Bridge, y reiniciar:

| Variable | De fábrica | Qué hace |
| --- | --- | --- |
| `AGENT_EXECUTOR` | `false` | `true`: los agentes nuevos corren aparte |
| `AGENT_EXECUTOR_DIR` | `agentes/`, junto a la base de chats | Dónde se guarda cada trabajo |
| `AGENT_EXECUTOR_ORPHAN_MINUTES` | `60` | Cuánto sigue un agente si el Bridge no vuelve |

Apagarla no corta nada: los que ya corrían aparte se retoman igual y los nuevos vuelven al modo anterior.

**Volver a una versión del Bridge sin esta función:** esa versión no sabe reconectarse. Primero apagar la
opción y después reiniciar con `scripts/restart_when_idle.sh … --wait-detached`, que espera a que terminen.

## Cómo funciona

- `backend/app/infrastructure/execution/agent_host.py` es el dueño de **un** agente. No hay un servicio central
  que actualizar: los que están en marcha terminan con la versión con la que empezaron.
- Cada trabajo tiene su carpeta (sólo la lee el usuario): el pedido, un `diario` con todo lo que dijo el agente,
  la `entrada` con lo que el Bridge le manda y `vivo`, un candado tomado mientras el dueño existe.
- Al volver, el Bridge relee el diario desde el principio con el mismo código de siempre. Lo que ya se le había
  mandado al agente lleva un número y no se repite; un turno que ya arrancó no se vuelve a lanzar.
- Un trabajo no arranca hasta que su mensaje está guardado en la base.
- En Linux se lanza con `systemd-run --user --scope`, porque systemd mata todo lo que cuelga del servicio.
  Si eso no está disponible, el agente corre como antes, dentro del Bridge.
- Es todo local: archivos y un aviso por FIFO, sin puertos. El diario tiene el mismo contenido que ya guardan
  Claude y Codex; el registro del dueño (`dueno.log`) no guarda ni mensajes ni variables de entorno.

## Frenos

Un agente aparte nunca queda suelto: se detiene al vencer su límite de tiempo, a los 60 minutos sin Bridge, y
a los 90 segundos si terminó su turno, no le quedan tareas de fondo y nadie lo recoge. Detener, permisos, preguntas y mensajes agregados en
marcha funcionan igual. Con el disco lleno también se los puede detener, aunque la base no conteste.

Un agente no puede darse un permiso, cambiar el modo de permisos ni hablarle a un rol como si fuera Bruno: si el pedido sale de un
proceso que desciende de un agente de este Bridge, contesta 403 (`api/owner_device.py`, `agent_behind`). Agrega unos 50 ms a esos
pedidos. No reconoce a un proceso que el agente haya soltado del todo ni a uno que entre por la red privada: es un cinturón más, no
una pared.

## Mensajes mientras hay tareas de fondo

Un Claude que ya contestó pero tiene comandos o subagentes en segundo plano sigue vivo hasta que terminan. Mientras tanto escucha:

- Un texto se suma al trabajo en curso, como siempre (`/jobs/{id}/steer`).
- Lo que va a la cola del chat (adjuntos, o lo escrito cuando no se podía sumar) entra solo en ese mismo Claude, de a uno, y cada
  mensaje recibe su propia respuesta. Sólo si correría igual: misma carpeta, modelo, permisos y freno de correcciones. Si algo
  difiere, o es un comando como `/compact`, espera su turno.
- Detener uno de esos mensajes interrumpe sólo su respuesta. Detener el trabajo principal detiene todo, también lo de fondo.
  Una interrupción de Claude no toca los comandos de fondo, pero sí mata a los subagentes (medido con la 2.1.355). Si hay alguno vivo, en vez
  de interrumpir se le pide a Claude con una nota que deje ese mensaje: para en la próxima pausa entre herramientas, no en el acto.
- Deja de escuchar `CLAUDE_BACKGROUND_LISTEN_HOURS` (24) después de lo último que pasó; desde ahí, lo nuevo espera en la cola, como
  antes. Los comandos de fondo siguen hasta terminar. A subagentes y vigilancias (Monitor) los corta Claude a los 10 minutos de cerrada
  la entrada: mientras escucha no les corre ese tope. Las tareas propias de Claude (`ambient`) no cuentan.
- Si quedó callado porque pidió un permiso o hizo una pregunta, se lo puede contestar aunque pasen horas.
- Con el Bridge caído, un agente con tareas de fondo no se da por terminado: le corren los 60 minutos de siempre.

Qué tareas siguen vivas lo dice Claude (`background_tasks_changed`). Una versión que no lo informe se cierra al contestar, como antes.
Codex no cambia. Al entregar un mensaje de la cola queda un renglón `turn` en la `entrada` del trabajo principal: una versión anterior
del Bridge no lo entiende y podría repetir ese mensaje, así que para volver atrás hay que usar `--wait-detached`.

## Reinicios

`GET /maintenance/drain` informa por separado:

- `active_job_count`: lo que un reinicio cortaría. Es lo único que esperan los scripts y los instaladores.
- `detached_job_count`: los que siguen solos. Tampoco los pausa el regulador mientras se espera el reinicio.
- `unknown_blockers`: lo que todavía pasa dentro del Bridge (un pedido a medio atender, un título, una entrega).

Con el disco lleno el Bridge no llega a arrancar: launchd insiste y vuelve solo cuando hay lugar. Los agentes aparte siguen hasta
`AGENT_EXECUTOR_ORPHAN_MINUTES`.

## Pruebas

`tests/test_agent_executor.py` levanta un Bridge de verdad con agentes simulados, lo reinicia o lo mata en cada
momento delicado y revisa que no falte ni se repita nada.
`tests/test_background_queue.py` hace lo mismo con los mensajes que llegan mientras hay tareas de fondo.

Ese Bridge de prueba se cierra solo si cortan la suite a la mitad (`tests/bridge_process.py` lo ata a pytest con una tubería) y
`tests/conftest.py` cierra el que una prueba haya dejado abierto. Sus agentes simulados se detienen a los 2 minutos.
