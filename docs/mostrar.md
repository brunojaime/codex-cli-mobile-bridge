# Mostrar (Mostrame · Mostranos · Mostrale)

Decisión de Bruno, 13/12/2026. Reemplaza el vocabulario escrito: todo se elige en el front.

## Cómo se usa
- En el campo de escribir hay un botón con un ojo. Abre el panel con **Mostrame / Mostranos /
  Mostrale** y las formas: parte, guía, video, tutorial, novedad, probar, recorrido, demo,
  WhatsApp, antes y después.
- «Parte» es sólo para Bruno. Tutorial y novedad son sólo para proyectos a medida.
- Lo que haya escrito en el campo pasa a ser «¿Qué mostrar?».
- Elegir no espera al backend ni usa IA. Recién **Pedir** crea el pedido (`POST /show-requests`) y le
  manda al agente del chat una instrucción fija, con el comando para entregar.

## Qué pasa después
1. El agente prepara la muestra en `docs/mostrar/<id>/` y la entrega con
   `POST /show-requests/<id>/deliver` (cabecera `x-show-token`).
2. A Bruno le llega siempre por WhatsApp (texto y archivos) y queda como tarjeta en el chat.
3. **Mostrame** termina ahí.
4. **Mostranos / Mostrale:** la tarjeta muestra la versión con **Aprobar**.
   - Si Bruno sigue escribiendo en el chat, el Bridge le recuerda al agente que vuelva a entregar.
     Cada entrega es una versión nueva y la anterior queda reemplazada.
   - Al cliente se le envía **sólo** al apretar Aprobar, y sólo la última versión: por correo a los
     correos del proyecto y por el grupo de WhatsApp del proyecto, si existe.
   - Un canal sin configurar se saltea. Si no salió por ningún canal, queda «No se pudo enviar» y
     se puede volver a dejar para aprobar.

## Configuración (Bridge, `.env` o Secrets)
| Variable | Qué es |
|---|---|
| `SHOW_WHATSAPP_URL` | URL del servicio de WhatsApp, p. ej. `http://<batata-tailnet>:8787/whatsapp` |
| `SHOW_WHATSAPP_KEY` | La misma clave que `WHATSAPP_OUTBOUND_KEY` del servicio de WhatsApp |
| `SHOW_EMAIL_FROM`, `SHOW_EMAIL_SMTP_HOST`, `SHOW_EMAIL_SMTP_PORT`, `SHOW_EMAIL_SMTP_USERNAME`, `SHOW_EMAIL_SMTP_PASSWORD`, `SHOW_EMAIL_SMTP_IMPLICIT_TLS` | Cuenta de envío (SMTP) |
| `SHOW_TARGETS_FILE` | Correos del cliente por proyecto (por defecto `.data/show-targets.json`; modelo en `config/show-targets.example.json`) |

Servicio de WhatsApp (`services/whatsapp_ingest`):
- `WHATSAPP_OUTBOUND_KEY`: sin esta clave el envío está apagado.
- El número de Bruno es el que ya usa el servicio.
- El grupo de cada proyecto sale del registro de grupos (`status: matched`). Si un proyecto no tiene
  grupo, no se ofrece ni se envía por WhatsApp.

`GET /show-requests/options?session_id=` lista lo que falta configurar para ese proyecto.
