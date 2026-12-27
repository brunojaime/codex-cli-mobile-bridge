# Estado de las computadoras y Limpiar

23/12/2026, pedido de Bruno: ver cómo está cada computadora (Mac, Lenovo, Batata), qué la ocupa y liberar espacio con un botón, sin
que moleste. App 1.0.0+222. Código: `backend/app/machine/` y, en la app, `machines_monitor.dart` y `machines_screen.dart`.

- **Panel:** una línea de texto, sólo si una computadora está en un punto crítico. Lleva a su detalle. Sin avisos al teléfono.
- **Computadoras** (ícono en el Panel y en el menú del chat): disco, memoria, procesador, temperatura, qué la ocupa y **Limpiar**.
- Lo que corre sólo se mira: no hay forma de cerrar nada desde acá.
- La app le pregunta directo a cada Bridge. Uno apagado o anterior a esto figura «sin datos» y no demora a los demás.

## Cuándo aparece la línea

| Qué | Aparece | Se va | Tiene que durar |
|---|---|---|---|
| Disco | menos de 20 GB libres (lo fijó Bruno) | 22 GB o más | 1 minuto |
| Memoria, Mac | presión crítica según macOS, o menos de 12 % libre | sin presión crítica y 20 % libre | 3 minutos |
| Memoria, Linux | menos de 10 % disponible, o menos de 15 % con el intercambio al 90 % | 18 % disponible | 3 minutos |
| Procesador | 92 % o más de promedio en 5 minutos | menos de 80 % | otros 5 minutos |
| Temperatura | promedio de 5 minutos a 5 °C del máximo del chip, sin pasar de 95 °C; en la Mac 100 °C o aviso térmico fuerte | 7 °C menos | otros 5 minutos |

Entre «aparece» y «se va» queda como estaba, y si la computadora se durmió se empieza a contar de nuevo: por eso no titila.

## Qué se mide

Cada 30 segundos, sin modelo ni permisos de administrador. El disco es el de `df`. En la Mac la memoria es la que informa macOS
(`memorystatus_level` y su presión), no la «usada». En Linux, `MemAvailable` y el intercambio. La temperatura es la del procesador
(`coretemp`), no la del sensor más alto. En la Mac sale de los sensores del chip por una vía que Apple no documenta: corre en un
proceso aparte y, si un día deja de responder, la app dice «no disponible».

**Qué la ocupa** agrupa los procesos por trabajo: los del agente y todo lo que lanzó van juntos con el título de su chat; el emulador y
el simulador figuran siempre, con lo que anotó `equipo-prueba`. Los argumentos se leen sólo para reconocer el proceso y no salen en la
respuesta: pueden traer claves.

## Limpiar

El pedido no lleva rutas ni comandos: qué se borra lo decide `cleaner.py`, en otro proceso, una limpieza por computadora a la vez.

| Se borra | Cuándo |
|---|---|
| Cachés (uv, pip, gradle, Homebrew, Xcode de más de 3 días; npm sólo en la Mac) | la herramienta no está corriendo |
| Temporales | 48 h sin cambios; los de herramientas de prueba, 3 h |
| Dependencias y compilaciones de copias `work-*` | 3 h sin cambios, procesos ni chats; ignoradas por git |
| Copias `work-*` enteras | 24 h sin uso y **todo** en GitHub |

Una copia entera se va sólo si, preguntándole a GitHub en ese momento, están subidas todas sus ramas y etiquetas, y no tiene cambios,
stash, operaciones a medias, otras copias enlazadas ni archivos sueltos (`.env`, bases locales, notas, entregas). Antes de borrar se
aparta, se vuelve a comprobar y, si algo cambió, vuelve a su lugar.

Preguntarle a GitHub no baja nada a la copia: se piden las puntas de las ramas y, sólo si la copia quedó atrás, la lista de commits sin
archivos (0,7 MB en nienfos-platform, contra más de 200 MB del historial). Va a una carpeta propia que se borra aunque la bajada se corte,
una vez por repositorio, y nunca con menos de 0,5 GB libres. `simular` tampoco ocupa disco.

No se toca nada de una copia que use un proceso, un servicio, un instalador o un chat, que otra carpeta enlace o que sincronice
Syncthing. Un comando que nombra más de 4 copias cuenta como listado, no como uso.

Nunca: repositorios originales, `.private`, claves, respaldos, modelos de voz, navegadores de prueba, SDK, simulador, emulador, Docker,
servicios, historiales de chat, ni la caché de npm en Linux (la Lenovo tarda 15 minutos en bajarla).

**Ante una duda o un error no se borra**, y la app dice cuántas quedaron sin tocar y por qué. El antes y el después son de `df`.

```sh
python3 -m backend.app.machine.cleaner simular   # qué borraría y qué no, sin tocar nada
python3 -m backend.app.machine.cleaner limpiar
```

Otras tareas que quieran liberar espacio usan este mismo comando, que ya trae el candado. Registro, con rama, commit y remoto de cada
copia borrada para volver a clonarla: `~/.local/state/codex-bridge/limpieza/registro.jsonl`. Para que una copia no se toque nunca:
`~/.config/codex-bridge/limpieza.json` → `{"conservar": ["work-nombre"]}`.

## Direcciones

```
GET  /machine/status   lo medido y lo crítico
GET  /machine/detail   además, qué la ocupa y la última limpieza
GET  /machine/clean    la limpieza en curso o la última
POST /machine/clean    empezar a limpiar; si ya hay una, devuelve ésa
```

`MACHINE_PROBE=off` apaga la medición de fondo (la línea del Panel deja de aparecer). El módulo no depende del resto del Bridge: en uno
anterior alcanza con copiar `backend/app/machine/` y agregar las dos líneas de `install_machine` en `main.py`.
