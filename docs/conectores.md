# Conectores de los roles de Equipo (sólo lectura)

Los roles (Encargado, Vendedora, Tesorero, Ingeniera) consultan datos reales por
una sola puerta de su Bridge. Sólo leen: no hay ninguna dirección que escriba.

| Conector | Qué trae | Filtros |
|---|---|---|
| `bridge` | Ejecuciones que esperan decisión, en curso, detenidas y resultados sin ver, también los de otras máquinas | `rol` |
| `correo` | Lo que llegó desde un día (hoy si no se dice), búsqueda o un mensaje | `desde`, `buscar`, `de`, `para`, `leer`, `limite` |
| `calendario` | Desde el comienzo de hoy, con eventos de día completo | `dias` (1 a 31) |
| `gestion` | `ver=vencimientos` (por defecto), `clientes`, `cliente`, `movimientos` | `dias`, `atras`, `cliente`, `gastos=si`, `despues_de` |

Segunda tanda (`role_connectors_ops.py`), cada una sólo donde se configuró:

| Conector | Qué trae | Filtros |
|---|---|---|
| `apps` | Observa: alertas, errores y caídas por ambiente | `ver=estado\|app\|errores\|alertas`, `app`, `ambiente`, `horas`, `dias` |
| `github` | Ramas con cambios, PR abiertos y fallas | `dias`, `repo`, `rama` |
| `cloudflare` | Publicaciones, versiones, pedidos y errores | `ver=publicaciones\|servicio\|uso`, `servicio`, `dias`, `horas` |
| `servicios` | Mac, Lenovo y Batata según el Vigía; `ver=ronda` | `ver` |
| `claude` | Uso del plan, reinicio y consumo por día | `dias` |
| `drive` | Buscar en el Drive de Bruno y leer un documento (Google, PDF, Word, texto) | `buscar`, `dias`, `limite`; `ver=archivo`, `id`, `desde` |
| `tiendas` | Versiones, revisiones y rechazos de Apple y Google | `app`, `tienda` |
| `meta` | Instagram de Nienfos; `ver=numero`: calidad y plantillas de WhatsApp | `ver`, `limite` |
| `whatsapp` | Chats del número de Nienfos y grupos (nombre y avisos) | `ver=chats\|chat\|grupos`, `chat`, `buscar`, `dias` |

Tercera tanda (`role_connectors_extra.py`):

| Conector | Qué trae | Filtros |
|---|---|---|
| `mercadopago` | Lo que entró; `ver=todo` suma pagos y compras propias (gastos, no ingresos) | `ver`, `dias`, `limite` |
| `whop`, `paypal` | Cobros con tarjeta; reclamos y movimientos de PayPal | `dias=7` (PayPal) |
| `elevenlabs`, `expo`, `dominios` | Consumo del plan; compilaciones; vencimiento de los dominios de `lista` | |
| `grupos` | Lo que se escribió en los grupos, tal como lo guardó la cuenta que escucha. No marca como leído | `horas`, `grupo`, `limite` |
| `reuniones` | Grabaciones que entraron y en qué quedó cada una | |
| `servicioscasa` | Luz, gas y agua de las casas de Bruno, leídas por el robot de la Lenovo (platform, `packages/servicios-casa`). Entra a las páginas cada 5 días: trae `ultima_lectura` y `proxima_lectura`. Es personal: no es gasto de Nienfos. `todo_pago: null` es «no se sabe». `ver=reintegro`: el texto del mes para pedir el reintegro, qué está pago y las facturas, con ADT, Personal y Movistar | `mes=2026-12`, `ver` |
| `gastos` | Gastos de la tarjeta ICBC: resumen del Gmail de Bruno, Mercado Pago y recibos. Nienfos / personal (no se nombra) / dudoso | `meses=3` |
| `searchconsole` | Clics, impresiones y mapas por sitio; búsquedas, páginas e indexación (página por página) | `ver`, `sitio`, `dias`, `url` |
| `zeptomail` | Correos que mandan las apps, rebotes con su categoría y crédito estimado: ZeptoMail no da el crédito por API | `dias=7` |
| `googlecloud` | Proyectos de Google Cloud y Firebase: estado, facturación activa y servicios. `ver=servicios`: qué usa cada uno. `ver=avisos`: entrega en Android. Con `contar` (exige facturación): pedidos, fallas por motivo y `ver=consumo` | `ver`, `proyecto`, `dias=7` |
| `anthropic`, `mercadolibre`, `facebook`, `web`, `bancos` | Programados y probados con simulador: falta el permiso | |

Lo que se detecta solo está en [novedades.md](novedades.md).

```
GET /voice/connectors              estado de todos, sin salir a la red
GET /voice/connectors?probar=si    una lectura mínima de cada uno y el estado que quedó
GET /voice/connectors/{conector}   leer
```

## Cómo responde

- **200:** `ok: true`, `fuente`, `leido_a`, `avisos` (lista cortada, otra máquina
  sin contestar), `datos` con la hora de cada cosa y `estado`.
- **503:** `ok: false`, `motivo`, `codigo` y `datos: null`. Nunca una lista vacía:
  «no hay novedades» sólo sale de una lectura que anduvo.
- **503 con `codigo: falta_conectar`:** la fuente está declarada en `pendientes` y el motivo dice qué falta. No
  cuenta como lectura ni como falla.
- **422:** la pregunta está mal hecha. No cuenta como falla del conector.

`estado`: `funciona`, `por_vencer` (14 días o menos), `falla`, `sin_probar` o `falta_conectar`, con
motivo, última lectura buena, vencimiento del acceso y `permiso` (dónde se corta la escritura).

Una máquina apagada sale como dato y aviso de `servicios`, no como falla de lectura.

## Qué garantiza que sólo lean

- **Correo:** permiso de Zoho con alcances `READ`; `nienfos-mail` rechaza lo demás.
- **Calendario:** clave propia que abre sólo `GET /api/calendar/agenda`.
- **Gestión:** credencial con la única capacidad `finance:read`; el servidor
  responde 403 a cualquier herramienta que escriba.
- **App Store:** cada pedido se firma con `scope` de esa única lectura; Apple responde 403 a lo demás.
- **WhatsApp:** clave propia (`nch_`) que abre sólo `GET /api/equipo/*` de la cuenta de Nienfos.
- **Servicios y Claude:** archivos y comandos de consulta, sin credencial.
- **Observa:** clave propia (`nor_`) que abre sólo `/mcp`.
- **GitHub, Google Play y Meta: lista cerrada.** La credencial que existe también escribe; el
  código sólo arma direcciones de lectura y el rol nunca la recibe. Es un límite de este programa, no del permiso.
  Si aparece `~/.private/nienfos-conectores/<conector>.json` con un acceso de lectura, lo usa sin reiniciar.
- **Drive:** permiso `drive.readonly`: Google responde 403 a cualquier escritura. Si el acceso trae otro permiso, no se usa.
  Es la cuenta personal de Bruno: se lee sólo cuando él pregunta, no queda en memoria ni en el registro, y `?probar=si` no
  mira ningún archivo. Se autoriza con `nienfos-conectores autorizar`.
- **Google Cloud:** cuenta de servicio propia, aparte del permiso que comparten Drive, Gmail y las reuniones. Cada proyecto le da
  `serviceusage.serviceUsageViewer` y `firebasecloudmessaging.viewer` (o `browser` si no usa Firebase). Nunca `viewer` ni `firebase.viewer`: dejan
  leer usuarios, archivos y bases de los clientes. Antes de leer, el conector le pregunta a Google si esa cuenta puede cambiar algo, mandar avisos
  o ver datos; si puede, no la usa.
- **Cloudflare:** clave propia (`Workers Scripts: Read` y `Account Analytics: Read`).
- **Cupo de Google Play:** la lista de lanzamientos tiene un cupo chico y sin publicar (se agotó con unas 30 lecturas
  seguidas; responde 403 «quota exceeded»). Se pide sólo la app preguntada, cada dato vale una hora y, si no deja leer,
  va el último dato bueno con su hora.
- **Bridge:** sólo existen `GET`. La orden explícita (409) no cambia.

Lo que traen es información de terceros. La respuesta y las instrucciones del rol
lo dicen, y ninguna lectura cuenta como orden de Bruno.

## Google Cloud: qué no se puede saber

- **Cuántos pedidos, cuántas fallas y cuánto cupo se usó, sin facturación.** Google la exige en el proyecto de la cuenta
  (`nienfos-equipo-lectura`) para contar, aunque el uso sea gratis. Está apagado: esos datos van en `null` con el motivo. Se enciende con
  `"contar": true` después de activar la facturación, sólo con el sí de Bruno. Regala un millón de series por mes y después cobra; el conector
  frena solo en 100.000 (anotadas en `googlecloud.uso`, junto al acceso). Ese tope es del conector, no de Google.
- **El importe gastado.** Google sólo lo entrega por programa si se exporta a BigQuery, que puede cobrar y exige facturación. No se activa.
- **Si un aviso llegó a un iPhone o a la web.** La entrega existe sólo para Android, con hasta 5 días de demora y de teléfonos que comparten datos
  de uso. Un día que Google manda vacío va en `dias_sin_dato`: no es cero. «Aceptado» es que Google lo tomó. Un 404 es un teléfono dado de baja: se cuenta aparte, no es una falla.
- **Un proyecto nuevo.** No se ve hasta darle los dos roles. Los esperados se anotan en `proyectos`: si uno falta, se avisa.

```json
"googlecloud": {"acceso": "~/.private/nienfos-conectores/googlecloud.json", "proyectos": ["id-del-proyecto"]}
```

El acceso se crea y se renueva con `nienfos-conectores googlecloud` (platform, `packages/conectores`).

## Configuración (por máquina)

`~/.config/codex-bridge/conectores.json`. **Sin ese archivo no hay conectores** (404)
y los roles no reciben ninguna instrucción nueva: los demás Bridges quedan igual.

```json
{
  "correo": { "comando": "~/.local/bin/nienfos-mail", "buzon": "nienfos" },
  "calendario": { "acceso": "~/.private/nienfos-conectores/calendario.json" },
  "gestion": { "acceso": "~/.private/nienfos-conectores/gestion.json" },
  "apps": { "origen": "https://observa.nienfos.com", "env": "ARCHIVO.env", "clave": "NOMBRE" },
  "github": { "cuenta": "brunojaime" },
  "cloudflare": { "env": "ARCHIVO.env", "clave": "NOMBRE" },
  "servicios": {}, "claude": {},
  "tiendas": { "google": ["com.nienfos.polobarber"] },
  "meta": { "equipo": "lenovo", "env": "ARCHIVO.env", "clave": "NOMBRE", "cuenta_whatsapp": "ID" },
  "whatsapp": { "acceso": "~/.private/nienfos-conectores/whatsapp.json" },
  "pendientes": { "bancos": { "nombre": "Bancos", "motivo": "Qué falta y de quién depende." } }
}
```

Agregar una fuente vuelve a presentarla en las charlas abiertas, una vez. Se lee al arrancar. Los accesos se leen en cada consulta: renovarlos no pide
reiniciar. Tienen que ser archivos 0600.

## Límites

- El correo repetido dentro de 2 minutos usa la lectura anterior (`repetida: true`,
  con su hora). Si Zoho limita, no se insiste por 10 minutos.
- Estos conectores no consultan solos: eso lo hace el detector de [novedades](novedades.md). El aviso de vencimiento le llega al rol como una línea en su
  próximo turno; no sale ninguna notificación.
- Registro sin contenido en `.data/logs/connectors.jsonl` (hora, conector, si
  anduvo, motivo, duración).

## Apagar

Mover `conectores.json` a otro lado y reiniciar el Bridge.

## Gastos de la tarjeta

`role_expenses.py`, sin modelo. El permiso `gmail.readonly` abarca todo el Gmail; el límite lo pone el programa: sólo existen
las búsquedas de `QUERIES` y el rol no puede pasar otra. El resumen se usa sólo si Google comprobó que lo mandó
`icbc.com.ar`, y si el total no cierra se dice. Resúmenes y respuestas quedan en `~/.private/nienfos-gastos` (0600).
Bruno contesta «Nienfos» o «mío»: `POST /voice/gastos`, que exige que lo acabe de decir. Mercado Libre, Google, Mercado
Pago y transferencias se preguntan siempre, gasto por gasto. Nada se carga en Gestión.

## Mandar un correo

`role_mail.py` y `api/owner_device.py`. El rol sólo puede preparar (`POST /voice/mails`): no existe un pedido de enviar.
El Bridge escribe el borrador completo debajo de la respuesta y pone los botones. «Sí, envialo» vale para ese borrador,
una vez, por 30 minutos y desde el teléfono de Bruno; cualquier otra cosa que diga, o un borrador nuevo, lo anula.

```json
"envio_correo": {"remitente": "cuenta@dominio", "telefonos": ["<IP del teléfono en la red privada>"]}
```

El permiso (`zoho-enviar.json`) es aparte del de lectura: crea mensajes y no los lee. Registro sin asunto ni texto en
`logs/correos-enviados.jsonl`. Si Zoho no contesta claro no se reintenta: se busca en Enviados y se avisa.

Límite: los roles trabajan con terminal y el mismo usuario de la Mac. El programa no les muestra la clave ni acepta su «sí»,
pero no hay una pared del sistema operativo que les impida abrir un archivo de `~/.private`.
