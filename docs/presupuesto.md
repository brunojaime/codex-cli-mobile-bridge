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
- Último día: todo lo automático y, en las últimas 5 horas, también lo que sobró de chats, de a poco. Si Bruno escribió hace
  menos de 20 minutos, o hay consumo que no es automático en cualquiera de las tres máquinas, no se libera nada, y lo que corre con su reserva se frena y se retoma después. Queda siempre 1 punto. Ese día un trabajo grande puede empezar con lo que haya y seguir la semana siguiente.
- El día va de medianoche a medianoche. Como el reinicio es a las 2, el último día sigue hasta las 2.

## Cuándo no arranca nada

Dato de uso con más de 16 minutos, sin registros de la Mac, consumo extra pago encendido, ventana de 5 horas sobre 85% (hoy la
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
promedio de los últimos trabajos iguales. Hasta dos a la vez, tres contando lo que mandó Bruno; la fábrica no cuenta, trabaja en otra máquina. Una falla se reintenta una vez.

Una **falla clara** que encontró un agente entra sola y va antes que las mejoras: [correcciones.md](correcciones.md).

Un **enlatado entero** es un trabajo más de esta cola, pero lo hace la fábrica de la plataforma en la Lenovo: el regulador se lo pide, le
pregunta cómo va, lo frena y lo retoma por ssh (`~/.local/share/nienfos-fabrica/fabrica pedir|estado|frenar|seguir`), y le cuenta todo lo que gastan sus
chats, los que la prueban y los que la comparan. Va de a uno y sólo si entra en el cupo automático; si no, espera en la cola. Si la Lenovo
no contesta, vale lo último que se supo: una red caída no es un trabajo terminado.

La **revisión de paquetes del SDK**, las **demos de la búsqueda**, las **correcciones de paquetes** y las **pruebas del SDK** pueden programarse en la nube de Claude Code, con su propio tope e interruptor: [nube.md](nube.md).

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
POST /voice/budget/cola                             ├ sólo si Bruno lo pidió en esa charla (409 si no)
POST /voice/budget/cola/{id}/primero|sacar|reintentar ┘
```

En `~/.config/codex-bridge/novedades.json`, sin reiniciar:

```json
{ "presupuesto": { "activo": true, "chats": 10, "simultaneas": 2, "equipos": ["lenovo", "batata"], "proyecto": "plataforma",
                   "sesiones": [{ "id": "<conversación de Claude>", "chat": "<chat del Bridge>", "desde": "2026-12-23T08:45:00-03:00" }] } }
```

Sin esa sección, o con `"activo": false`, no lanza nada. Datos en `.data/presupuesto.sqlite3`.
