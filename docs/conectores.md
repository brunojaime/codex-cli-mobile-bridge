# Conectores de los roles de Equipo (sólo lectura)

Los roles (Encargado, Vendedora, Tesorero, Ingeniera) consultan datos reales por
una sola puerta de su Bridge. Sólo leen: no hay ninguna dirección que escriba.

| Conector | Qué trae | Filtros |
|---|---|---|
| `bridge` | Ejecuciones que esperan decisión, en curso, detenidas y resultados sin ver, también los de otras máquinas | `rol` |
| `correo` | Lo que llegó desde un día (hoy si no se dice), búsqueda o un mensaje | `desde`, `buscar`, `de`, `para`, `leer`, `limite` |
| `calendario` | Desde el comienzo de hoy, con eventos de día completo | `dias` (1 a 31) |
| `gestion` | `ver=vencimientos` (por defecto), `clientes`, `cliente`, `movimientos` | `dias`, `atras`, `cliente`, `gastos=si`, `despues_de` |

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
- **422:** la pregunta está mal hecha. No cuenta como falla del conector.

`estado`: `funciona`, `por_vencer` (14 días o menos), `falla` o `sin_probar`, con
motivo, última lectura buena y vencimiento del acceso.

## Qué garantiza que sólo lean

- **Correo:** permiso de Zoho con alcances `READ`; `nienfos-mail` rechaza lo demás.
- **Calendario:** clave propia que abre sólo `GET /api/calendar/agenda`.
- **Gestión:** credencial con la única capacidad `finance:read`; el servidor
  responde 403 a cualquier herramienta que escriba.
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
  "gestion": { "acceso": "~/.private/nienfos-conectores/gestion.json" }
}
```

Se lee al arrancar. Los accesos se leen en cada consulta: renovarlos no pide
reiniciar. Tienen que ser archivos 0600.

## Límites

- El correo repetido dentro de 2 minutos usa la lectura anterior (`repetida: true`,
  con su hora). Si Zoho limita, no se insiste por 10 minutos.
- Nada consulta solo. El aviso de vencimiento le llega al rol como una línea en su
  próximo turno; no sale ninguna notificación.
- Registro sin contenido en `.data/logs/connectors.jsonl` (hora, conector, si
  anduvo, motivo, duración).

## Apagar

Mover `conectores.json` a otro lado y reiniciar el Bridge.
