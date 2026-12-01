# Flota: dónde corre cada chat (Mac → Lenovo* → Batata)

01/12/2026. Los tres Bridges PROD (Lenovo, Mac, Batata) trabajan como una sola flota. El front
muestra en una sola lista los chats de los tres, con la etiqueta del equipo donde corre cada uno.

## Reglas

- **Orden**: Mac → Lenovo* → Batata (`fleet.order` en `config/relevo-hosts.json`).
- **La Mac atiende siempre** salvo «cargada»: memoria libre < 12 % (macOS: nivel de memoria < 15),
  presión de memoria PSI > 25 sostenida durante 2 minutos, o 3 trabajos o más en cola.
  No se cambia de equipo para ganar velocidad.
- **Lenovo con asterisco** (`fleet.confirm_hosts`): sólo se usa si la Mac está cargada **y** la Lenovo
  responde, y antes se pregunta: **Sí**, **Sí por 4 horas** (no vuelve a preguntar durante ese rato,
  en ningún equipo) o **No → Batata**. Sin respuesta en 3 minutos va a Batata.
- Con la Lenovo sin conexión va directo a Batata.
- Un equipo que no tiene la carpeta del proyecto se saltea. Si sólo la Lenovo la tiene, va ahí sin preguntar.
- Un turno en curso nunca se mueve. Un chat sólo cambia de equipo si su equipo deja de responder.

## Continuidad cuando la Lenovo se corta

- `scripts/flota_espejo.py` corre cada minuto en la Lenovo (`flota-espejo.timer`, proceso corto de
  ~35 MB y unos segundos). Copia a la Mac y a Batata los chats con trabajo en curso o actividad
  en las últimas 2 horas: estado, resumen y transcripción de Claude (incremental: sólo lo agregado).
- Cada Bridge PROD vigila a los demás cada 30 s. Si la Lenovo no responde durante 5 minutos, el
  primer equipo disponible del orden (la Mac, o Batata si la Mac tampoco está) coordina: retoma los
  chats que estaban trabajando en la Mac (o Batata si la Mac está cargada), con la misma sesión de
  Claude y un mensaje de «CONTINUIDAD AUTOMÁTICA» que le indica seguir desde donde quedó.
- **Cerco al volver**: la primera pasada del espejo con conexión consulta las adopciones y cancela y
  archiva en la Lenovo los chats que ya se retomaron en otro equipo. Así no corren dos veces.

## API (en cada Bridge, prefijo `/fleet`)

| Método | Ruta | Uso |
|---|---|---|
| GET | `/status` | memoria, carga, trabajos, versión de ESTE equipo |
| GET | `/overview` | equipos, chats de todos y preguntas pendientes (lo usa el front) |
| POST | `/placements` | chat nuevo con elección de equipo (`title`, `workspace_path`, `message`, `origin_host`) |
| POST | `/placements/{id}/answer` | `choice`: `yes`, `yes_4h` o `no`; `by`: quién respondió |
| POST/DELETE | `/overload` | carga simulada con vencimiento (pruebas o mantenimiento de la Mac) |
| POST/DELETE | `/simulate-down` | corte simulado de un equipo, acotable a chats de prueba |
| DELETE | `/preferences/{host}` | olvidar un «Sí por 4 horas» |
| GET | `/adoptions` | chats retomados por continuidad |

## Operación

- Ver el estado: `curl http://127.0.0.1:8000/fleet/overview?limit=5`.
- Poner la Mac «en mantenimiento» 1 hora: `curl -X POST .../fleet/overload -d '{"minutes":60,"reason":"mantenimiento"}' -H 'Content-Type: application/json'`.
- Espejo: `systemctl --user status flota-espejo.timer`, `journalctl --user -u flota-espejo.service`.
- Estado guardado: `~/.local/state/flota/` (ubicaciones, preferencias, adopciones, espejo).

## Límites

- Si la Lenovo tiene internet pero pierde sólo Tailscale más de 5 minutos, otro equipo retoma
  el chat aunque la Lenovo siga trabajando; el cerco lo corta al volver (puede haber trabajo
  duplicado durante ese lapso). Sin internet la Lenovo no puede avanzar, así que no hay duplicado real.
- Los chats de Codex se retoman con resumen (no hay transcripción nativa que copiar).
- Los cambios de archivos llegan por Syncthing: lo último que la Lenovo no llegó a enviar se
  sincroniza cuando vuelve (el vigilante de conflictos avisa si chocan).
