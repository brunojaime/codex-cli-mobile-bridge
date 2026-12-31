# El regulador de cupo

Reparte el cupo semanal de Claude entre los chats de Bruno y el trabajo automático, y usa lo que sobra en una cola de mejoras.
Decide sin modelo: sólo lee la pantalla de uso y los registros de cada chat.

```
/usage cada 5 min ─┐
registros de tokens│→ plan.py (cuentas) → governor.py (cola: lanza, frena, retoma, mide) → chats en dev
Mac, Lenovo, Batata┘
```

## La regla (Bruno, 23/12/2026), en puntos del cupo semanal

- Cada día: 10 para chats y 100/7 − 10 ≈ 4,3 para lo automático.
- Lo que sobra pasa a lo automático de mañana. Los chats vuelven a 10.
- Si los chats se pasan, baja lo automático de los días siguientes, nunca los 10.
- `automático de hoy = libre al empezar − 10 × días que quedan (con hoy) − 4,3 × días posteriores`, mínimo 0.
- Lo que los chats no usan se libera de a poco en las últimas 12 horas de cada día, no recién mañana. Los 10 de los días que siguen no se tocan nunca.
- Si Bruno escribió hace menos de 20 minutos, o hay consumo que no es automático en cualquiera de las tres máquinas, se le guarda un punto por cada hora que
  queda del día (hasta sus 10): lo que corre con esa reserva se frena y se retoma después.
- Último día: todo lo automático y lo que sobró de chats, que se termina de liberar tres horas antes del reinicio para que dé tiempo a usarlo. Se apunta a 99: con 2 puntos o menos
  no arranca nada y con 1 se frena todo junto. Ese día un trabajo grande puede empezar con lo que haya y seguir la semana siguiente.
- El día va de medianoche a medianoche. Como el reinicio es a las 2, el último día sigue hasta las 2.

## La meta: cerrar entre 95 y 99 % (Bruno, 31/12/2026)

- **Cómo viene** (`semana` en `GET /voice/budget`): lo usado, lo que se esperaba a esta hora, el atraso, cuánto hay que usar por día y en cuánto cierra al ritmo de las últimas 24 horas.
- **Atrasado más de 5 puntos al empezar el día:** el atraso se reparte solo entre los días que quedan (es la misma fórmula) y además se arma y se revisa el doble: el doble de ideas
  de la [búsqueda](busqueda.md) en la cola y dos revisiones del SDK en la [nube](nube.md).
- **Parado más de una hora con trabajo pendiente:** primero sale lo que puede ir a la nube, la Lenovo o Batata, también con el disco de la Mac lleno. Si no hay adónde, Bruno recibe un
  aviso con la causa, uno por parada. De noche espera a las 8.
- **Una línea por noche** (21:30, dentro del resumen): cuánto va, cuánto se esperaba y qué quedó terminado.
- **Cuánto trabajo hace falta:** con chats de 5 puntos por día quedan unos 9 para lo automático. Una idea gasta 0,22 y la Mac termina una cada 40 minutos: hasta 8 por día, mientras haya
  ideas. El resto son trabajos del SDK, que pueden correr en varias máquinas: uno corto gasta 0,1 y uno de varias pasadas 0,2 a 0,3. Los repasos ([nube.md](nube.md)) los reponen; si
  aun así no alcanza, la semana cierra más abajo.
- `tests/test_weekly_goal.py` corre el regulador de verdad una semana entera: normal, atrasada, sin disco, sin poder leer el uso, el último día y con ideas acumuladas.

## Si falla el lector del uso

- **La pantalla no dice cuándo se renueva** (pasó el 31/12): vale la última fecha conocida, o una semana más si esa ya pasó y el uso bajó. Si no es coherente, no arranca nada.
- **No hay lectura:** hasta 6 horas y hasta 90 % se calcula con lo que gastó cada chat, contado un 25 % de más.
- En los dos casos `calculado` dice por qué y sale un aviso por día. El lector vive en `scripts/uso_claude/` y se instala en `~/.local/share/nienfos-runtime/uso-claude`.

## Cuándo no arranca nada

Dato de uso con más de 16 minutos que no se pudo calcular, sin registros de la Mac, consumo extra pago encendido, ventana de 5 horas sobre 85% (hoy la
pantalla no la muestra), en pausa, quedan menos de 15 GB libres en la Mac (`disco_minimo_gb`), el Bridge esperando reinicio, o el trabajo no entra en lo que queda. Una lectura que baja se
ignora hasta que se repite; si se confirma, resta (sólo un reinicio cuenta desde cero).

Lo que ya corre se frena, y se retoma después donde quedó, si: se pasa de lo suyo, se enciende el consumo extra pago, no hay dato
hace 45 minutos, o el Bridge espera para reiniciarse y lo único que queda es lo automático.

Si Claude rechaza el trabajo (límite, sesión, caída), no es culpa del trabajo: queda en pausa sin gastar su reintento y el regulador
espera 10, 20, 40… hasta 120 minutos antes de probar otra vez.
Si un trabajo falla enseguida tres veces por otra cosa, queda frenado y deja pasar a los demás. Si Bruno lo frena desde su chat, queda
frenado hasta que lo pida; si escribe en un chat en pausa, lo siguió él y no se relanza.

## Qué cuenta como automático

Lo que lanza el regulador y lo que figure en `sesiones`. Todo lo demás son chats, también lo que Bruno manda a ejecutar. El total
es exacto (la pantalla); **el reparto es una estimación**: cada chat pesa según sus tokens a precio de lista de su modelo.

## La cola

Cada trabajo lleva motivo, evidencia, tamaño y cuándo está terminado; sin eso no entra. Lo chico que propone el motor de
oportunidades entra solo. Con poco en la cola y cupo de sobra sale la
[búsqueda propia](busqueda.md); si está apagada y la cola queda vacía con 2 puntos o más, avisa una vez por día y no inventa nada. El tamaño se estima con el
promedio de los últimos trabajos iguales. Hasta dos a la vez, tres contando lo que mandó Bruno; la fábrica y lo mandado a otra máquina no cuentan. Una falla se reintenta una vez.

**Orden:** fallas y correcciones; lo que Bruno marcó «sirve», preparado en el SDK (`"clase": "sirve"`); revisiones y pruebas del SDK (`"sdk"`); ideas ya elegidas; al final, búsquedas
nuevas, que además no salen con 80 ideas esperando ni antes que un trabajo listo. «Primero» sigue poniendo un trabajo adelante de todo.

**Lo que no se toca:** `sin_tocar` lleva los nombres de las apps en pausa. Un trabajo que las nombra en el título espera en la cola, y a los demás se les avisa que no las cambien.

Una **falla clara** que encontró un agente entra sola y va antes que las mejoras: [correcciones.md](correcciones.md).

Un **enlatado entero** es un trabajo más de esta cola, pero lo hace la fábrica de la plataforma en la Lenovo: el regulador se lo pide, le
pregunta cómo va, lo frena y lo retoma por ssh (`~/.local/share/nienfos-fabrica/fabrica pedir|estado|frenar|seguir`), y le cuenta todo lo que gastan sus
chats, los que la prueban y los que la comparan. Va de a uno y sólo si entra en el cupo automático; si no, espera en la cola. Si la Lenovo
no contesta, vale lo último que se supo: una red caída no es un trabajo terminado.

La **revisión de paquetes del SDK**, las **demos de la búsqueda**, las **correcciones de paquetes** y las **pruebas del SDK** pueden programarse en la nube de Claude Code, con su propio tope e interruptor: [nube.md](nube.md).

## En las otras computadoras

Con `"otras_maquinas": true` lo automático que no necesita la Mac sale a la Lenovo o a Batata, aunque acá haya lugar. De fábrica está apagado.

- **Qué viaja:** lo que suma el Equipo, lo del motor de oportunidades y el radar (`viajan`). Se queda lo que nombra iPhone, firma, simuladores, la Mac o una ruta que sólo
  existe acá (la misma regla de [espacio.md](espacio.md)), y siempre lo que lleva el freno del servidor contra producción, terceros y plata: las **correcciones** y lo que
  vuelve de la **nube**. Los Bridges de las otras dos no tienen ese freno. También se quedan la **búsqueda** y sus **ideas**: usan las carpetas de los proyectos y `nienfos-uat` de acá.
- **Topes:** los de `ejecuciones.equipos` (dos en la Lenovo, una en Batata) valen para todo lo mandado desde acá, y en la Lenovo queda un lugar libre para lo que mande
  Bruno. Además la máquina tiene que responder, tener margen y 25 GB, y tiene que haberse podido leer su gasto en los últimos 20 minutos. Si hay algo de Bruno esperando lugar, sale antes.
  Lo que corre allá no ocupa los lugares de acá, ni espera ni se corta con un reinicio de este Bridge.
- **Cupo:** el mismo. Se le cuenta lo que gasta su conversación, leída de los registros de esa máquina, y se frena y se retoma en el mismo chat de allá.
- **No corre dos veces:** si se pierde la respuesta, insiste con la misma máquina y la misma llave. Sólo si es seguro que no entró vuelve a la cola, y sale en ésta.
- **Frenarlo:** «pausá lo automático» con frenar, sacarlo de la cola o quedarse sin cupo lo cortan allá. Si esa máquina no contesta, se insiste en cada vuelta hasta que
  confirme; mientras tanto figura corriendo.
- **Si allá falla enseguida** (sesión, caída), esa máquina descansa 30 minutos y el resto de la cola sigue.
- **El radar entrega acá:** la otra máquina puede dejar sus fichas sólo mientras corre ahí ese trabajo. Si sale por una dirección distinta de la de su
  Bridge, va en `flota.json` de esta máquina: `"llama_desde": ["100.x.y.z"]`. El resto de lo que pide «sólo esta máquina» sigue igual.
- `GET /voice/budget` dice en `en` dónde corre cada uno. Los pedidos llevan la dirección de este Bridge en la red privada en lugar de `127.0.0.1`.

Con el disco de la Mac bajo, sale sólo lo que puede irse. Al apagarlo no sale nada más; lo que ya está allá termina o se retoma allá.

## Permisos que nadie contesta

El Bridge **nunca concede un permiso solo**: Permitir es siempre un toque de Bruno. Cómo se avisa y se contesta:
[permisos.md](permisos.md). Un permiso de un trabajo mandado a ejecutar que nadie contesta en 10 minutos no lo deja colgado ni frena
el reinicio: el agente sigue con otra parte, sin ese permiso, y queda informado en Pendientes. Preguntas y planes esperan siempre.

De 22 a 8 lo automático no avisa: queda en pendientes.

## Usarlo

```
GET  /voice/budget                                  cuánto queda, qué corre, qué sigue, qué se hizo y cuánto costó
POST /voice/budget/pausar {"frenar": true}          siempre se puede
POST /voice/budget/seguir                           ┐
POST /voice/budget/cola                             ├ sólo si Bruno lo pidió en esa charla (409 si no), o con "origen": la ejecución que él mandó y desde la que se llama
POST /voice/budget/cola/{id}/primero|sacar|reintentar ┘
```

En `~/.config/codex-bridge/novedades.json`, sin reiniciar:

```json
{ "presupuesto": { "activo": true, "chats": 10, "simultaneas": 2, "equipos": ["lenovo", "batata"], "proyecto": "plataforma", "otras_maquinas": false, "sin_tocar": ["Peloteo", "Orilla"],
                   "sesiones": [{ "id": "<conversación de Claude>", "chat": "<chat del Bridge>", "desde": "2026-12-23T08:45:00-03:00" }] } }
```

Sin esa sección, o con `"activo": false`, no lanza nada. Datos en `.data/presupuesto.sqlite3`.
