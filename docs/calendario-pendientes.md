# «Nienfos pendientes»: los compromisos con fecha en Google Calendar

Un calendario aparte, en la cuenta bjaime@nienfos.com, con todo lo que la memoria del Equipo tiene anotado **con fecha** (de todos los
roles). Bruno lo mira o lo oculta cuando quiere. La memoria es la fuente; el calendario es la vista ([asistente.md](asistente.md)).

```
memoria.sqlite3 ──(cada 20 s: ¿cambió algo?)──→ agenda.py ──compara──→ Google Calendar
```

| En la memoria | En el calendario |
|---|---|
| Nuevo, con fecha | Evento de día completo |
| Cambia de fecha o de texto | El mismo evento se corre o se reescribe |
| Cumplido | Queda con ✓ y en gris |
| Borrado, o se quedó sin fecha | Se saca |
| Reabierto | Vuelve el mismo evento |
| Sin fecha | No aparece: no se inventa una |

- **Un solo evento por asunto.** Lo del mismo día que nombra a la misma persona o cliente va junto («Mati: Retomar Sureste (y 1 más)»), con
  cada cosa adentro. Lo que debemos y lo que nos deben no se mezcla.
- **No avisa.** Sin invitados y sin recordatorios de Google: avisar es cosa del Equipo. Tampoco genera novedades de calendario, porque el
  conector `calendario` lee sólo el calendario principal.
- **No guarda una cola.** Compara y corrige la diferencia, así que un corte se recupera solo (reintenta al 1, 2, 5, 15 y 30 minutos) y la memoria
  no se entera. Si dura más de 6 horas o Google quita el permiso, aparece una línea en «falta», sin aviso al teléfono.
- Lo que Bruno edite en un evento se vuelve a escribir en media hora. Lo que agregue a mano en este calendario no se toca.
- Si Bruno borra el calendario, no se crea otro: se pregunta.

## Permiso

`calendar.app.created` (más `openid email`, para saber qué cuenta lo dio): sólo alcanza a los calendarios que crea este programa; el de siempre no
lo puede ni leer. Se da desde `nienfos-conectores autorizar` y queda en `~/.private/nienfos-conectores/calendario-pendientes.json`. Comparte cliente de
Google con Drive, Gmail y Search Console: **no revocarlo suelto en Google**. Para apagarlo alcanza la configuración.

## Quién lo ve

Lo tiene bjaime@nienfos.com y está compartido sólo con la cuenta personal de Bruno (la del teléfono), con «Ver todos los detalles del evento»: no edita ni
administra, y no es público. Se compartió a mano desde Google Calendar en la web porque el permiso del programa no alcanza para compartir. En la cuenta
personal está en «Otros calendarios», en naranja; el color es de cada cuenta. Si se crea otro calendario, hay que volver a compartirlo y ponerle color.

En el teléfono: Google Calendar → ☰ → tildar «Nienfos pendientes». Si no está: ☰ → Configuración → «Nienfos pendientes» (o «Mostrar más») → Sincronización.

## Encender, apagar y mirar

En `~/.config/codex-bridge/novedades.json`: `"calendario_pendientes": {"activo": true}`. Sin eso no existe. Se relee solo; apagarlo deja el calendario como
estaba. Un permiso nuevo se usa en el momento. El color lo pone Google (contesta 401 al cambiarlo con este permiso): se cambia desde Google Calendar. `GET /voice/commitments/calendario` dice si está al día.

Qué calendario es quedó en `calendario-pendientes.json`, al lado de la memoria. Si dice `creando`, se cortó justo al crearlo: mirar en Google si «Nienfos
pendientes» existe; si no, vaciar el archivo (`{}`) y se crea; si existe, poner `{"id": "<ID del calendario>"}`. Vaciarlo también sirve para volver a
crear uno que Bruno borró sin querer.
