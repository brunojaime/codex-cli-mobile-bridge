# Un solo resumen de todo el Equipo (24/12/2026)

Los roles ya no anuncian cada cosa por separado. Hay **un aviso** («Tengo novedades de Nienfos, y dos decisiones para tomar. ¿Te
cuento?») y **un resumen**, integrado por tema: lo que espera una decisión, lo que hay para mirar y, en una frase, lo que ya pasó.

```
ejecuciones + novedades de todos los roles → Briefing → un aviso → un resumen → una decisión por vez, con su rol dueño
backend/app/application/services/voice_briefing.py    lo usan voice_delegation_service.py y voice_mode_service.py
```

## Cuándo aparece

| Qué | Interrumpe | Dónde se cuenta |
| --- | --- | --- |
| Lo que corrió solo, novedades comunes | No | En el resumen, cuando Bruno abre Equipo |
| El final de algo que pidió Bruno | Sí, con el tema en el aviso; si terminan varias cerca, un aviso para todas | Enseguida |
| Lo urgente | Sí, también de noche | Enseguida, solo |
| Sólo cosas que ya pasaron | No, y el resumen no aparece por ellas hasta juntar 20 horas | En la frase final |

Sin nada que valga la pena no hay aviso. Mientras Bruno charla, o con una decisión sobre la mesa, espera. De 22 a 8 sólo lo urgente, salvo que esté
hablando con el equipo. El resumen fijo de las 8 no existe más: su agenda entra acá.

## Cómo se arma

- El aviso sale al instante, sin modelo. El texto lo escribe **una llamada** por resumen (Sonnet, esfuerzo bajo, unos 15 segundos) que arranca con el
  aviso y corre mientras Bruno contesta. No hay llamadas por evento. Si el modelo falla, sale con los textos de cada pendiente.
- El modelo sólo agrupa y redacta. Qué es una decisión, el orden, los botones y qué queda contado lo decide el código: el modelo no puede
  convertir algo en decisión, ni esconder una, ni juntar dos en una, ni mezclar lo de dos roles.
- Dice de quién es cada cosa («Del Tesorero: …») y, si lo que pidió Bruno es todo de un rol, lo cuenta ése ([duenos.md](duenos.md)).
- Lo que escribieron terceros entra como dato. Un texto que intenta dar órdenes se cuenta marcado y no llega al modelo.
- Va en partes cortas: primero lo importante y después «Seguí contando».

## Decisiones

Se nombran juntas y se resuelven **de a una**, con el rol dueño y botones que dicen la cosa («Sí, publicá el catálogo»). Un «sí» suelto abre la primera;
nunca aprueba. Si hay más de una esperando y el «sí» no nombra ninguna, el Bridge no deja mandar nada a la ejecución (409) y el rol pregunta por una.

### ¿Sigue abierta?

Bruno contesta donde le queda cómodo: a otro rol, en otro chat, votando en WhatsApp. Antes de contar una decisión, `voice_settled.py` la cruza con lo
que pasó después de que se preguntó: lo que él dijo en cualquier chat, los trabajos que se lanzaron y el estado de hoy.

- Un modelo chico dice cuáles ya están resueltas y **copia la prueba**; el código comprueba que esa frase exista y no sea la pregunta misma.
- Con prueba no se pregunta: pasa a «Ya te lo conté» con «Ya está resuelta» y la frase. Lo guardado no cambia, no se le manda nada a la ejecución y nunca
  cuenta como aprobación. Si vuelve a preguntar, es otra decisión.
- Sin prueba, con dudas o si algo falla, **se conserva y se pregunta**.
- Sólo gasta si apareció algo del mismo tema, y lo mismo se mira dos veces como mucho. Mientras se mira, el aviso no dice cuántas decisiones hay.
- Lo que el Bridge no ve se suma en `novedades.json` con comandos de sólo lectura, que corren únicamente si una decisión nombra ese tema:
  `"hechos": [{"nombre": "encuestas de WhatsApp", "palabras": ["encuesta"], "comando": ["/ruta/leer.sh"]}]`.

Aparte, una ejecución que preguntó, siguió y terminó sin volver a preguntar ya no repite la pregunta vieja como resultado.

## Qué queda contado

- Sólo lo que se llegó a escuchar. La app informa hasta dónde (`POST /voice/jobs/{id}/heard`, `{"letters": 120, "done": true}`); lo cortado a la mitad sigue
  pendiente y se retoma desde ahí. Al leer, o con una app anterior a la 223, cuenta lo mostrado o el tiempo que pasó.
- Una decisión sigue pendiente hasta resolverla o archivarla a mano. Lo que hay para mirar queda 3 días. Lo contado sale del contador y se
  ve en «Ya te lo conté» (`GET /voice/results?told=true`).
- El estado se guarda con el tablero: un reinicio del Bridge no lo repite ni lo pierde.

## Auto, Semi y Manual

**Auto** lo cuenta apenas se abre Equipo. **Semi** pregunta antes. **Manual** no avisa: está en Pendientes y con «contame las novedades». Voz, leer,
Android Auto y notificación usan el mismo resumen, con id fijo `resumen`. La app 222 funciona sin cambios.

## Notificación

Lo automático no suena. Lo pedido dice el tema; si terminaron varias en 15 minutos, «Tengo novedades de lo que me pediste». Lo urgente lo dice en el título.

## Probar

`tests/test_voice_settled.py`: resuelta por otro camino, todavía abierta, no comprobable. `tests/test_voice_briefing.py` cubre: sin novedades, una, muchas, urgente, algo pedido, dos decisiones con un «sí» ambiguo, corte, novedad que
llega hablando, cambio de rol, reinicio y app anterior.
