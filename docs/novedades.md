# Novedades: el equipo se entera solo

Compromisos, preparación de reuniones, memoria de personas y oportunidades: [asistente.md](asistente.md).

Un programa mira cada conector a su ritmo, separa lo nuevo y se lo pasa a la bandeja del Bridge, que decide qué contar,
cuándo y por qué rol. No usa modelo salvo para resumir lo que escribió una persona.

```
conector (sólo lee) → adaptador → detector → bandeja → pendientes, voz y aviso al teléfono
backend/app/application/services/role_connectors*.py    backend/app/novelties/{adapters,detector,inbox,desk}.py
```

## Cómo agregar un conector con novedades

1. Escribí el conector de lectura (`role_connectors_extra.py`): lista cerrada de direcciones GET y su acceso en
   `~/.private/nienfos-conectores/<id>.json` (0600).
2. Sumá su adaptador en `backend/app/novelties/adapters.py` y a la lista `ADAPTERS`:

   ```python
   class Tienda(Adapter):
       id, every, role = "tienda", 30 * MIN, "vendedora"      # conector, cada cuánto, quién lo cuenta

       def items(self, data, now, memo):                       # `data` es lo que devuelve el conector
           return Poll([Item(p["id"], f"Pedido nuevo de {p['importe']}", self.role, state=p["estado"],
                             level=NORMAL, topic="tienda:pedidos", at=p["hora"]) for p in data["pedidos"]])
   ```

   - `key` tiene que ser siempre la misma para la misma cosa; si cambia `state`, vuelve a ser novedad.
   - `level`: `URGENT` suena a cualquier hora, `NORMAL` se agrupa, `LOG` sólo se ve si Bruno pregunta. Ante la duda, `LOG`.
   - `raw`: texto escrito por una persona, para que el modelo lo resuma. No se guarda.
   - `Poll(open=[Open(...)])`: lo que falta o viene. Va en el resumen mientras siga así.
   - Fechas en los títulos siempre completas («el jueves 24/12»): la bandeja las pasa a «hoy» o «mañana» al contarlas.
3. Sumá su caso en `tests/test_novelties_adapters.py` (`case_<id>`): prueba solo la base, la novedad, la repetida, sin
   cambios, el corte a mitad, el reinicio, la caída y el aviso único.

Si un conector no puede traer novedades, va en `NO_NEWS` con el motivo. **La prueba falla si falta una de las dos cosas.**

Un conector sin permiso se programa igual, con respuestas simuladas. Cuando se carga su acceso y se lo suma a
`conectores.json`, el detector lo toma al reiniciarse y su primera pasada sólo fija el punto de partida.

## Qué garantiza

- **Sin repetidas:** huella por novedad. Se anota recién después de entregar; si se corta, se reintenta y la bandeja descarta.
- **Sin falsos «no pasó nada»:** una lectura que falla queda como falla, se reintenta cada vez más espaciada (hasta 6 h) y se
  avisa una vez: enseguida si venció el acceso, o a los 20 minutos y 3 intentos. Una lista cortada queda como «parcial».
- **Máquina apagada:** al volver lee desde la última lectura buena (correo, grupos, Mercado Pago, WhatsApp, GitHub).
- **WhatsApp automático:** un número sin nombre que sólo mandó mensajes ilegibles (`[unsupported]`, como los de una telefónica) queda en el
  registro: no se avisa, no queda abierto ni va al resumen. Con nombre, con una foto o audio, o si alguna vez escribió algo legible, se avisa.
- **Comprobaciones de GitHub:** una falla de la rama principal dice qué paso la rompió. Si GitHub nunca le dio una máquina (facturación), queda como
  `no_arranco` en la lectura y no se avisa ni figura pendiente: no se probó nada.
- **Texto para copiar** (`copy`): un bloque con sus renglones que va debajo de la lista, limpiado renglón por renglón. Lo usa el reintegro de los servicios
  de la casa. No se lee en voz alta y se borra a los 7 días, como el detalle.
- **Sin contenido guardado:** el detector guarda huellas; la bandeja guarda una línea limpia (sin correos, teléfonos, enlaces
  ni números largos), borra el detalle a los 7 días y la fila a los 60. Archivos 0600.
- **Modelo:** Haiku, sin herramientas ni claves, sesión vacía y con tope por día (120 llamadas o 400.000 tokens). Sin novedades de
  personas no se lo llama. Sin cupo, la novedad sale igual sin resumen.

## Cuándo se cuenta

Urgente, enseguida. Lo demás no interrumpe: va al [resumen único](resumen.md) que Bruno encuentra al abrir Equipo, junto con lo de
las ejecuciones y con lo que falta y viene hoy. Ya no hay un resumen fijo a las 8. «De esto no me avises más» y «avisame siempre» se guardan por tema.

## Qué hace solo

Lista cerrada en `desk.py`:

- **Retomar una ejecución** que terminó con `ESPERA: <hecho> <de qué> | <paso que sigue>`, cuando ese hecho se comprobó en la
  fuente y nombra lo mismo. Hechos: `meta.plantilla` y tiendas por API; `meta.revision` y las otras por correo, sólo si el servidor
  de correo confirma que lo mandó ese dominio (`nienfos-mail autenticidad`). El mensaje aclara que no es una orden de Bruno ni
  autoriza producción, terceros, plata, permisos o borrado. Si no se pudo comprobar, se propone.
- **Agendar sin invitados** en el calendario de Nienfos lo que afirmó alguien del equipo con un solo día y una sola hora. Si lo pide
  otra persona, o es una pregunta, se le consulta a Bruno. No agenda encima de otra cosa y se puede deshacer.

## Avisos que traen el correo escrito

La invitación sin responder, dentro de las 24 h (`calendario`), llega con el correo listo (`drafts.py`, sin modelo) y Bruno sólo dice sí o no.
Va a la dirección de la invitación o, si el calendario no la trae, a la que Bruno aprobó la última vez para esa persona.

**Un cobro vencido no genera aviso, pendiente ni correo, sea de quien sea** (Bruno, 23/12/2026): el recordatorio le tiene que salir solo al
cliente, no a él. Si pregunta, el conector `gestion` lo sigue mostrando.

- **Nada sale solo.** Al abrir el aviso, el Bridge pone el borrador debajo de la respuesta con «Sí, envialo» y «No». Es el mismo camino de
  los correos que prepara un rol (`role_mail.py`): una vez, 30 minutos, desde el teléfono de Bruno. Confirmar la novedad no lo manda.
- **Sin dirección no hay botón y no se adivina.** Se muestra el borrador y qué falta. Bruno escribe una dirección y el Bridge lo completa.
  Se recuerda recién cuando aprueba el envío; «olvidate de…» la borra.
- **Se vuelve a mirar antes de mandar.** Si contestó, o la reunión se movió o se canceló según la última lectura, el sí no manda nada.
- **De a uno.** Después de contestar, «Mostrame el que sigue». Lo que se mandó, se descartó o quedó en duda no se ofrece de nuevo.
- Un título que intenta dar órdenes no genera correo; los números largos y enlaces no se repiten en el texto.
- Un aviso nuevo de este tipo = una función en `drafts.py` y `proposal=` en su adaptador, con `covers`: los pendientes que tienen que seguir
  iguales para que el correo valga.

Se apaga con `"borradores": false`. Donde no está configurado `envio_correo`, los avisos quedan como antes.

Todo lo demás se propone. Confirmar o deshacer pide el sí explícito de Bruno en esa charla (409), y abrir el aviso con «sí» no
cuenta como ese sí. Un mensaje que intenta dar órdenes se cuenta marcado, no va al modelo y no propone nada.

## Direcciones

```
GET  /voice/novelties?rol=&horas=&registro=si     qué pasó, falta y viene
GET  /voice/novelties/estado                      fuentes, fallas y consumo del modelo de hoy
POST /voice/novelties/{id}/confirmar|deshacer|descartar
PUT  /voice/novelties/temas                       nunca | siempre | normal
POST /voice/novelties, /voice/novelties/estado    sólo desde esta máquina (el detector)
```

## Encender, apagar y mirar

`~/.config/codex-bridge/novedades.json`. **Sin ese archivo no hay novedades** y el Bridge queda igual que antes.

```json
{ "activo": true, "acciones": true, "apagados": ["tiendas"], "cada": { "correo": 600 }, "tope_modelo_diario": 120 }
```

Se relee en cada vuelta: apagar todo (`"activo": false`), una fuente o las acciones no pide reiniciar. Si el archivo está dañado,
queda apagado.

`scripts/novedades.sh ensayo` lee las fuentes de verdad y sólo anota qué habría avisado en
`~/.local/share/nienfos-novedades/ensayo/`; `estado` muestra cómo está cada una. El servicio real corre con turno
(`nienfos-servicios`, «novedades»).

**Límite:** Equipo vive en la Mac. Si la Mac se apaga, nadie cuenta novedades hasta que vuelva; ahí se recupera lo que pasó. Que se
apagó lo avisa el Vigía desde la Lenovo.

## A qué rol le toca

Cada fuente propone un rol y la bandeja lo corrige según la app o el cliente (`app` en la entrega; si no viene, el título). Ver [duenos.md](duenos.md).
