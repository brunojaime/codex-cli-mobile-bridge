# Lugar en disco de las ejecuciones (28/12/2026)

La Mac se llenaba porque cada trabajo clona repositorios y nadie los borraba al terminar. Son dos piezas, en
`backend/app/application/services/execution_space.py`. La limpieza en sí es de `@nienfos/respaldo` (nienfos-platform).

## Al terminar: el trabajo borra su copia

- Cuando una ejecución cierra con `EJECUCIÓN: TERMINADA`, el Bridge llama a `nienfos-respaldo terminar --chat <chat>`: al minuto y, si la copia
  seguía en uso, otra vez a los diez. Con `DECISIÓN:`, `ESPERA:`, detenida o fallada no se toca nada.
- Qué se puede borrar lo decide ese programa, no el Bridge: sólo copias `work-…` que creó ese chat, con todo en GitHub, sin cambios, stash, `.env` ni
  archivos sueltos, sin otro chat, proceso, servicio o carpeta que las use. Lo que no cumple queda y lo vuelve a mirar la limpieza de la noche.
- Sin el programa, o con una versión que no conoce la orden, no pasa nada. La misma regla va en el encargo, así sirve también en las otras máquinas.

## Al arrancar: con poco lugar, a otra máquina o a la cola

Sólo para lo que Bruno manda a ejecutar desde Equipo (`POST /voice/executions`), y sólo en la casa de Equipo.

1. Con 15 GB libres o más, arranca acá, como siempre.
2. Con menos, lo que necesita esta máquina arranca acá igual: iPhone, firma, tiendas de Apple, simuladores, el Bridge, o una ruta que existe acá y no viaja
   con los proyectos (`~/BridgeProd`, una copia `work-…`).
3. Lo demás va a la primera de la flota que responda, tenga margen (la misma medición de los topes de carga), 25 GB libres, la carpeta del proyecto y lugar en
   su límite: dos a la vez en la Lenovo, una en Batata. El pin dice dónde corre; el resultado, la decisión y los permisos llegan igual a Equipo.
4. Si ninguna puede, queda **en cola** en el tablero con el motivo («en cola: en esta máquina quedan 7,0 GB libres…; la Batata está cargada»). Se mira cada
   30 segundos y sale sola. Sobrevive a un reinicio y no vence.

Mientras está en cola: repetir la orden no la duplica, `…/message` se suma al pedido («hacelo en la Mac» la arranca acá) y `…/cancel` la saca.

**Nunca corre dos veces.** El envío es idempotente (`/message-outbox`). Si la respuesta se pierde, insiste con la misma máquina y la misma llave aunque acá vuelva a
haber lugar; sólo elige otra cuando es seguro que no entró. Un pedido de más de 9.000 letras va en partes y arranca con la última.

Un permiso que nadie contesta en diez minutos se rechaza, igual que acá.

**No cambia:** los chats que Bruno abre a mano arrancan donde los abre. Lo automático lo reparte el regulador, con
este mismo camino y su propio interruptor ([presupuesto.md](presupuesto.md#en-las-otras-computadoras)); acá espera con menos de 15 GB (`presupuesto.disco_minimo_gb`).

## Configurar o apagar

En `~/.config/codex-bridge/novedades.json`, sin reiniciar:

```json
"ejecuciones": {"activo": true, "poco_gb": 15, "margen_gb": 25, "equipos": {"lenovo": 2, "batata": 1}}
```

`"activo": false` vuelve a arrancar todo acá, incluso lo que estaba en cola. `0` saca a esa máquina. `estado` cambia el archivo de mediciones
(`~/.local/state/equipos-20261224/estado.json`, uno por minuto; con más de cinco no se usa).

## Volver atrás

Poner `"activo": false` y esperar un minuto a que la cola quede vacía; recién ahí volver al commit anterior y reiniciar. Un Bridge anterior no conoce la cola: una
orden que siguiera ahí figuraría como «no llegó a arrancar» y habría que mandarla de nuevo.
