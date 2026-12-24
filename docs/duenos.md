# De quién es cada tema del Equipo (24/12/2026)

Lo decide **el proyecto**, no quién lanzó el trabajo ni de qué fuente vino.

| Rol | Se ocupa de |
|---|---|
| Encargado | Todo lo de clientes y todo lo de los enlatados, aunque se trabaje desde `nienfos-platform` |
| Ingeniera | Cómo trabajamos: tareas programadas, lo automático (cola, radar, búsqueda propia), uso y presupuesto de Claude, computadoras, SDK, fábrica de apps, Bridge y lo que toca a todas las apps |
| Vendedora y Tesorero | Sin cambios: lo que piden sigue siendo suyo |

## La regla

Una sola, en `backend/app/domain/topic_owner.py` (`Owners`). En orden:

1. **Carpeta propia** del cliente o enlatado → Encargado. Las internas (`nienfos-…`) no dicen nada por sí solas.
2. **App nombrada aparte** (`app`: «Sureste», «peluquerias-dev», «plataforma»).
3. **De qué trata el pedido**: su primera frase, sin «OBJETIVO (…)». Si nombra a un cliente y a la plataforma, gana el cliente sólo si encabeza («En Sureste, …»).
4. Nada claro → **queda con quien lo pidió**. No se adivina.

En las novedades, el texto sólo puede llevar un tema al Encargado. A la Ingeniera va por la app: lo que escribe un tercero no la elige.

## La lista

Va en `novedades.json` (`NEWS_CONFIG`), que se relee solo. No va en el repo: son nombres de clientes.

```json
"duenos": {
  "clientes": {"Cliente Uno": ["uno", "cliente-uno-web"]},
  "enlatados": {"Turnos": ["enlatado-turnos"]},
  "plataforma": ["app-de-prueba"]
}
```

Los proyectos con carpeta propia se reconocen aunque no estén. Falta anotar los que se trabajan desde `nienfos-platform`.

## Dónde se usa

- `POST /voice/executions` (`app` opcional): queda a nombre del dueño. `asked_by` guarda quién la pidió y la respuesta trae `role`.
- Cola automática, correcciones, búsqueda propia, oportunidades y novedades de cualquier fuente.
- Tablero: cada rol ve lo suyo y lo ajeno en una línea.
- Pendientes que llegan de otra máquina: se reparten al entrar. La regla corre sólo donde vive el Equipo.

## Pasar un tema

- **Con orden de Bruno**: el rol que la recibió lanza con su propio rol. Vale ahí, no hay que repetirla, y el resultado va al dueño, que recibe una nota en su charla.
- **Todavía charlando**: `POST /voice/handoffs` `{role, project?, app?, text}`. La charla textual queda como pendiente del dueño. **No lanza nada ni vale como orden**: para ejecutar, el dueño necesita la suya (409 si no). Un rol sin charla abierta tampoco puede lanzar.

## Lo que ya estaba

- Al arrancar, `reassign_open()` pasa a su dueño lo que corre, espera algo o tiene un resultado sin ver. No toca los chats, no crea avisos y no vuelve a anunciar. Lo ya visto queda igual.
- La bandeja hace lo mismo con lo que no se contó.
- `separate_carry()` reparte el resumen de la charla anterior. El modelo sólo dice de quién es cada frase; se mueven textuales. Lo que no está claro no se mueve; lo mezclado queda en la Ingeniera y también le llega al Encargado. Si falla, el resumen queda entero y se reintenta a los 30 minutos.

## Volver atrás

Volver al commit anterior y reiniciar: la versión anterior lee los mismos archivos. Para devolver también los dueños, con el Bridge apagado:

```
python3 scripts/devolver_duenos.py ~/BridgeProd/.data            # muestra
python3 scripts/devolver_duenos.py ~/BridgeProd/.data --aplicar  # guarda copia y devuelve
```

Pruebas: `tests/test_topic_owner.py`.

El [resumen único](resumen.md) junta lo de todos, pero no cambia el dueño: al profundizar o decidir, contesta el rol de ese tema.
