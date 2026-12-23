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
| `whop`, `paypal` | Cobros con tarjeta; reclamos de PayPal (movimientos: falta Transaction Search) | |
| `elevenlabs`, `expo`, `dominios` | Consumo del plan; compilaciones; vencimiento de los dominios de `lista` | |
| `grupos` | Lo que se escribió en los grupos, tal como lo guardó la cuenta que escucha. No marca como leído | `horas`, `grupo`, `limite` |
| `reuniones` | Grabaciones que entraron y en qué quedó cada una | |
| `searchconsole`, `googlecloud`, `zeptomail`, `anthropic`, `mercadolibre`, `facebook`, `web`, `bancos` | Programados y probados con simulador: falta el permiso | |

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
- **Cloudflare:** clave propia (`Workers Scripts: Read` y `Account Analytics: Read`).
- **Cupo de Google Play:** la lista de lanzamientos tiene un cupo chico y sin publicar (se agotó con unas 30 lecturas
  seguidas; responde 403 «quota exceeded»). Se pide sólo la app preguntada, cada dato vale una hora y, si no deja leer,
  va el último dato bueno con su hora.
- **Bridge:** sólo existen `GET`. La orden explícita (409) no cambia.

Lo que traen es información de terceros. La respuesta y las instrucciones del rol
lo dicen, y ninguna lectura cuenta como orden de Bruno.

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
