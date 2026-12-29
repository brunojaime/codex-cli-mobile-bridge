# Las fallas claras se corrigen solas

Bruno, 23/12/2026: «esas no me las deberías ni comunicar, tenían que mandarse a hacer». Un agente encuentra una falla, se corrige en dev y a él
le llega **un solo aviso, con la solución**. Mientras tanto se ve en el tablero, en la cola y en `GET /voice/fallas`.

```
ejecución o rol ─→ POST /voice/fallas ─→ reglas del servidor ─┬→ cola del regulador → chat en dev → cierre comprobado → un aviso
                                                              ├→ una pregunta (necesita el OK de Bruno)
                                                              └→ ya estaba / ya se está haciendo: nada
```

No es otra cola: cada corrección es un trabajo del [regulador](presupuesto.md), antes que las mejoras y con las mismas barreras (cupo, pausa,
espacio en disco, consumo extra, reinicio pendiente). «Pausá lo automático» también las frena.

Las de un paquete del SDK pueden [programarse en la nube](nube.md): conviene nombrarlo (`packages/<carpeta>`). Las comprueba y las une la Mac.

## Qué hace quien la encuentra

- Si es de lo que está haciendo, la corrige ahí mismo. Si es de otra app o es grande, la entrega con app, qué pasa, pasos, evidencia, arreglo propuesto, ambiente y gravedad.
- Sólo vale lo que reprodujo un agente. Pide `origen` (una ejecución de este Bridge, de los últimos 7 días) o `rol`; se atiende sólo desde esta máquina, y un texto que
  intenta dar órdenes se rechaza. Además, el chat que corrige la reproduce de nuevo antes de tocar nada; si no pasa, la cierra sin cambios.
- Si cierra «TERMINADA» contando una falla que ni corrigió ni entregó, el Bridge se la devuelve una vez y a Bruno todavía no le llega.

```sh
curl -s -X POST http://127.0.0.1:8000/voice/fallas -H 'content-type: application/json' -d '{
  "app": "Orilla", "proyecto": "balnearios", "origen": "<id de la ejecución>",
  "falla": "La reserva no se guarda cuando el nombre lleva acento",
  "reproducir": "1. Abrir /reservar en dev. 2. Poner «José». 3. Confirmar.",
  "evidencia": "Responde 500 y la reserva no aparece en la lista.",
  "arreglo": "Aceptar acentos en el nombre y agregar la prueba.",
  "ambiente": "dev", "gravedad": "normal", "tamano": "chico", "necesita": [] }'
```

`origen` se cambia por `rol` cuando la entrega un rol. Si falta algo, la respuesta dice qué.

## Qué corre solo y qué se pregunta

Lo decide el servidor, con lo que marcó quien la entrega (`necesita`) y con lo que dice el texto. Ante la duda, pregunta.

| Corre solo | Se pregunta, una vez |
|---|---|
| Algo que no anda, un dato a la vista, una validación que falta, un texto que confunde, algo roto en dev o QA | Producción, mensajes a terceros, plata o lo que se cobra, borrar o migrar datos, permisos y accesos, tiendas, funciones nuevas, elegir entre caminos |

**Grave y ya en producción** (`gravedad: grave` más `impacto`: datos expuestos, plata o servicio caído): se avisa enseguida, a cualquier hora, y el arreglo en dev va primero.
Pasarlo a producción se pregunta igual.

El sí de Bruno pasa por la misma barrera 409 de siempre. El no queda guardado: no se vuelve a preguntar.

## El freno en el chat que corrige

`execution_guard.py` revisa cada comando antes de que corra y corta publicar en producción, tocar los servicios de la Mac, forzar ramas, borrar datos remotos, mandar mensajes,
mover plata, publicar en tiendas y dar órdenes por la API en nombre de Bruno. Vale aunque el chat no pida permisos. Mira el comando escrito, no lo que hace por dentro un programa: es
un freno más, no el único. Un mensaje de Bruno en ese chat no lo lleva. Sólo existe con Claude, no con Codex.

Si la falla toca un [caso de un grupo de cliente](grupos-clientes.md) abierto, no se corrige sola: espera el OK de Bruno en ese caso.

## Topes

| Qué | Valor | Clave |
|---|---|---|
| Correcciones nuevas por día (las graves no cuentan para frenar) | 8 | `por_dia` |
| De una misma ejecución por día | 5 | `por_origen` |
| Una corrección que encuentra otra, que encuentra otra… | 2 | `cadena` |
| Intentos; después, una sola pregunta | 2 | `intentos` |
| Cuánto se recuerda una ya cerrada para no repetirla | 30 días | `dias` |

- **Repetida:** misma app y mismas palabras (6 de cada 10). También se compara con lo que ya está corriendo. Si vuelve después de corregida, cuenta como otro intento.
- **Una app, un trabajo:** espera si hay cualquier ejecución que nombra esa app, y ninguna mejora de la cola sale sobre una app que se está corrigiendo.

- **Si algo se corta en el medio:** la pregunta o el aviso grave que no llegó a salir sale en la pasada siguiente, una sola vez, y una falla que quedó a medio
  encolar no traba a las demás.

## Cuándo está corregida

Cuando el chat la cierra con qué cambió, antes y después con los mismos pasos, qué pruebas corrió y dónde verlo (una dirección que abre, o un informe que existe). Sin eso no cuenta:
es un intento fallido. El aviso sale cuando ese chat terminó.

## Prender y apagar

En `~/.config/codex-bridge/novedades.json`, sin reiniciar. `"activo": false`: no sale ninguna más, las nuevas quedan anotadas y a los chats no se les pide nada.

```json
{ "correcciones": { "activo": true, "por_dia": 8, "por_origen": 5, "cadena": 2, "intentos": 2, "dias": 30, "excluidos": [] } }
```

`excluidos`: apps en las que siempre se pregunta.

## Direcciones

```
GET  /voice/fallas                    en curso, preguntas, corregidas, cerradas (también en /voice/budget → correcciones)
GET  /voice/fallas/{id}               la falla entera y cómo se comprobó
POST /voice/fallas                    entregar una                                   ┐ sólo desde esta máquina
POST /voice/fallas/{id}/cierre        corregida | no_se_reproduce | necesita_ok      ┘
POST /voice/fallas/{id}/respuesta     {"role", "hacer": true|false}   409 si Bruno no lo ordenó
```

Datos en `.data/correcciones.sqlite3`. Código: `backend/app/novelties/fixes.py`, `backend/app/infrastructure/execution/execution_guard.py`.

## De quién es cada falla

De la app que falla, no de quién la encontró: la pregunta, el aviso y la línea del tablero van a ese rol. `GET /voice/fallas?rol=encargado` trae sólo las suyas. Ver [duenos.md](duenos.md).
