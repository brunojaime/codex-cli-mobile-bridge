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
a los 90 segundos si terminó su turno y nadie lo recoge. Detener, permisos, preguntas y mensajes agregados en
marcha funcionan igual.

## Reinicios

`GET /maintenance/drain` informa por separado:

- `active_job_count`: lo que un reinicio cortaría. Es lo único que esperan los scripts y los instaladores.
- `detached_job_count`: los que siguen solos.
- `unknown_blockers`: lo que todavía pasa dentro del Bridge (un pedido a medio atender, un título, una entrega).

## Pruebas

`tests/test_agent_executor.py` levanta un Bridge de verdad con agentes simulados, lo reinicia o lo mata en cada
momento delicado y revisa que no falte ni se repita nada.
