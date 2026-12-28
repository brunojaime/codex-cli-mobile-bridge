# Un solo Equipo, en una máquina

Desde la app 1.0.0+216. Hay varios Bridges con roles, pero **Equipo vive en uno**
(hoy la Mac). La pantalla Equipo, la Llamada, Android Auto y los avisos que abren
Equipo usan siempre ese, sin importar qué servidor esté activo en la app. Los
chats normales de cada servidor no cambian.

## Quién es la casa

Lo declara cada Bridge, según su registro de la flota
(`~/.config/codex-bridge/flota.json`, ver [flota.md](flota.md)):

```json
"fleet": { "team_host": "mac", "team_sources": ["lenovo"] }
```

- `team_host`: la máquina donde vive Equipo. Sin este dato, la primera de `order`.
- `team_sources`: de qué máquinas trae pendientes y charlas la casa. Sin este
  dato, de ninguna. En las demás máquinas no hace nada.

El registro se relee solo; no hace falta reiniciar.

`GET /voice/team` → `{home, host, label, home_host, home_label}`. Un Bridge viejo
da 404 y no es la casa. La app pregunta a todos los servidores guardados y usa el
que contesta `home: true`; no mira ni la posición en la lista ni la IP.

## Si la casa no responde

La app prueba tres veces, con dos segundos entre medio, antes de decir «La Mac no
responde». Ahí Bruno elige: reintentar o usar otra máquina con roles. Nunca cambia
sola. Con el respaldo en uso, cuando la casa vuelve aparece «Pasar a la Mac» y
tampoco cambia sola. Lo escrito sin mandar queda. En la Llamada y en Android Auto
vale lo mismo; las respuestas desde las notificaciones van a la casa.

## Lo que quedó en otra máquina

La casa lee cada 10 s el tablero y los resultados de cada origen, y cada minuto
las charlas (`voice_team_home.py`). Allá no se modifica ninguna charla: sólo se
marca como visto lo que Bruno ya vio acá.

- **Ejecuciones y pendientes:** entran una vez, con el mismo id y su origen
  («Lenovo»). Siguen corriendo allá; no se relanzan.
- **Responder:** es la dirección de siempre,
  `POST /voice/executions/{id}/message`, con la misma regla de la orden explícita
  (409 si no la hay). La casa lo reenvía al chat original por
  `POST /message-outbox/{submission_id}`, que es idempotente, y sigue la entrega
  hasta el resultado. No hace falta actualizar la otra máquina.
- **Mandadas desde la casa** a otra máquina por falta de disco: [espacio.md](espacio.md). Esa máquina no hace falta que esté en `team_sources`.
- **Preguntas sueltas de una charla** (sin ejecución, de hasta 7 días): aparecen
  como «Te preguntó». Se responden en la casa; si hay orden, se lanza acá.
- **Resumen de la charla:** cada rol recibe una vez por sesión lo hablado allá.

## Volver atrás

- **Dejar de traer cosas:** sacar `team_sources` del registro.
- **Mudar Equipo:** cambiar `team_host` en los registros de todas las máquinas.
- **Bridge:** volver al commit anterior y reiniciar. Un Bridge anterior ignora los
  campos nuevos, pero trataría lo importado como ejecuciones propias: restaurar
  también `voice_delegations.json` y `voice_mode_state.json` del respaldo.
- **App:** instalar la 215.
