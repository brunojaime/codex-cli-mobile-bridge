# De quién es cada cosa del Equipo (31/12/2026)

**Lo que Bruno pide queda con el rol a quien se lo pidió**, sea del proyecto que sea: el avance, las preguntas y el resultado los cuenta ese rol.
Cambia sólo si él lo dice («pasáselo al Tesorero»). Ni el tema, ni un reinicio, ni otra máquina lo mueven.

**Lo que sale solo** (cola, correcciones, búsqueda, novedades, oportunidades) se reparte por tema:

| Rol | Se ocupa de |
|---|---|
| Encargado | Clientes y enlatados, aunque se trabaje desde `nienfos-platform` |
| Ingeniera | Cómo trabajamos: tareas programadas, lo automático, uso de Claude, computadoras, SDK, fábrica, Bridge y lo que toca a todas las apps |
| Vendedora y Tesorero | Ventas y plata: lo que traen no se reparte |

Reemplaza la regla del 24/12, que repartía también lo pedido: Bruno le encargaba algo a un rol y se lo contaba otro.

## Lo pedido

- `POST /voice/executions` `{role, project, app?, brief}`: queda a nombre de `role`, el que oyó la orden.
- Una orden a un rol no aprueba la decisión que espera otro, y sin orden sigue el 409.
- Si a una ejecución automática Bruno le contesta algo, se queda con el rol que la tiene.

## Pasarlo

`POST /voice/handoffs` `{role, to, execution?, project?, app?, text?}`. El Bridge comprueba que lo último que dijo Bruno en la charla de `role` sea
pasárselo a alguien (`passes_to`), y que sea a `to`. Si no, 409.

- **Con `execution`:** cambia de rol ese trabajo, con su pregunta y su resultado sin ver. No toca su chat ni avisa de nuevo.
- **Sin `execution`:** lo charlado queda en Pendientes del otro. No lanza nada ni vale como orden.

«Pasáselo al Tesorero» lo recibe quien tiene el tema, no el Tesorero.

## Lo automático

Una sola regla, `backend/app/domain/topic_owner.py` (`Owners`), en orden: carpeta propia del cliente o enlatado; `app` nombrada aparte; de qué trata, en su
primera frase. Sin nada claro queda con quien lo traía. En las novedades, el texto sólo puede llevar un tema al Encargado: lo que escribe un tercero no
elige a la Ingeniera.

La lista va en `novedades.json` (`NEWS_CONFIG`), que se relee solo. No va en el repo: son nombres de clientes.

```json
"duenos": {
  "clientes": {"Cliente Uno": ["uno", "cliente-uno-web"]},
  "enlatados": {"Turnos": ["enlatado-turnos"]},
  "plataforma": ["app-de-prueba"]
}
```

## El resumen general

Lo puede contar cualquier rol, porque junta lo de todos. Por eso ([resumen.md](resumen.md)):

- Dice de quién es cada cosa («Del Tesorero: …») siempre que haya de varios roles o lo cuente otro. Un tema nunca mezcla dos roles.
- Si lo que Bruno pidió es todo de un rol, el resumen lo cuenta ése, aunque venga hablando con otro.
- Si pregunta por algo de ahí («¿y lo de la caja?»), contesta su rol, hasta dos horas después y aunque hayan hablado de otra cosa.

## Al arrancar

- `settle_owners()`: lo pedido que se había movido vuelve a quien se lo pidió, y lo automático abierto queda con el dueño de su tema. Lo que Bruno pasó
  (`passed`) no se toca. No escribe en los chats ni crea o repite avisos.
- `settle_talks()`: saca la nota «el resultado te llega a vos» de lo que volvió. Una sola vez, devuelve al rol con el que se habló las frases que la versión
  anterior repartía por tema entre los resúmenes de las charlas (`separate_carry`, que ya no existe).

## Volver atrás

Volver al commit anterior y reiniciar: lee los mismos archivos. Esa versión vuelve a repartir por tema lo que esté abierto.

Pruebas: `tests/test_topic_owner.py` y el final de `tests/test_voice_briefing.py`.
