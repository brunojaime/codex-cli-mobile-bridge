# La búsqueda propia

Cuando sobra cupo y queda poco en la cola, lo automático sale solo a explorar, elige, arma en dev y muestra lo terminado. No es otro
motor: buscar y armar son trabajos de la cola del [regulador](presupuesto.md); lo propuesto y lo que Bruno prefiere viven en la
[memoria](asistente.md) de siempre; la lectura diaria de fuentes es del [radar](radar.md), que con esto encendido ya no hace su pasada
abierta semanal: explora uno solo.

Las demos pueden [programarse en la nube](nube.md); la Mac las comprueba, las publica en dev y hace las dos revisiones de UX.

**No hay temas fijos** (Bruno, 23/12/2026). Lo que él nombra son ejemplos. Se mide cuánto se amplía y cuánto se repite, nunca si cubrió una lista.

```
cola corta + cupo ─→ «Búsqueda abierta» ─→ entrega comprobada ─┬→ SDK o demo ──────────────┐
                                                               ├→ enlatado → fábrica (de a 1)┴→ a ciegas + comparación → un aviso
                                                               ├→ diferencia de un cliente: se anota
                                                               └→ descartada, con su motivo
```

## Cuándo sale

Todo esto a la vez; si no, `GET /voice/budget` → `busqueda.por_que_no_arranca` dice cuál falta:

| Condición | Valor | Por qué |
|---|---|---|
| Trabajos que podrían salir y esperan | 2 o menos | Son los que corren a la vez: con más, ya hay qué hacer. Lo que espera a otro (la fábrica llena, la misma app) no cuenta ni aparta puntos |
| Puntos libres **después** de lo que está en la cola | Lo medido de una búsqueda y un trabajo chico; 3 como mucho | Uno grande aparta hasta media jornada: lleva varios días |
| Desde la anterior | Nada: sale apenas termina | Bruno, 23/12: mientras sobre cupo, sigue. Siempre una sola a la vez |
| Si no dejó nada | No espera: cambia de terreno | Los terrenos de las que no dejaron nada quedan vedados para la siguiente |
| Si se cortó sin entregar | 15 y 30 min, 1, 2 y 4 h; después, una por día | Es un error, no falta de ideas. Vuelve a cero con la primera que entrega |

Los puntos son de lo automático: los 10 de los chats no se tocan. Rigen además todas las barreras del regulador (pausa, dato viejo, consumo
extra, reinicio pendiente).

## Qué se cree y qué no

- **Proyectos:** copia propia en `~/.cache/nienfos-busqueda` de la rama que avanzó última (sin contar `wip/`, `respaldo/`, `resguardo/`, `rescate/`), sin
  imágenes. Nunca toca `~/Projects`. El que no se puede traer figura en `proyectos_sin_leer` y en la matriz va «no se pudo comprobar».
- **«Tiene»:** archivo y cita textual; el Bridge abre el archivo y busca la cita. Un documento o una dependencia instalada no alcanzan.
- **«Falta»:** qué palabras se buscaron; el Bridge las vuelve a buscar. Si aparecen, no se da vuelta: queda «no se pudo comprobar».
- **Fuentes:** se abre cada enlace. El que no existe no cuenta; el que bloquea a los programas cuenta sólo si otro se pudo leer.
  Un corte pasajero (5xx, 429, red) no es una página que no existe: se reintenta dos veces y, si sigue, vale lo leído en el ensayo de esa misma búsqueda. Si
  eso es lo único que le falta a una idea, queda en `espera_pagina`: se vuelve a mirar cada hora, con los mismos controles, y al día se descarta. Un 404 nunca cuenta.
- **Exploración:** ver abajo. Si no cumple, se rechaza la entrega entera.
- Lo que intenta dar órdenes no entra, y el motivo dice en qué campo está. Contar que una app pierde datos no es una orden si la frase dice quién lo hace
  («la app se cierra y borra los datos»); ante la duda se frena. El ensayo lo muestra antes de entregar: se entrega una sola vez.

## Que explore de verdad

| Se exige | Cómo se mide |
|---|---|
| 6 búsquedas o más, y más de la mitad «libres» | Una «libre» que habla de lo ya nombrado (`nombrados`, o un proyecto) cuenta como «semilla» |
| Ningún terreno con más de un tercio | El terreno lo escribe quien busca: rubro, país o tecnología |
| Hasta un tercio repetidas | Contra lo ya buscado acá y en el radar, también dicho con otras palabras |
| Hasta la mitad en terrenos de las últimas 5 salidas | |
| 5 sitios que abran, la mitad nuevos | Contra los de las últimas 5 salidas |

Comparar proyectos (la matriz) es optativo. Las fuentes que valen la pena van en `fuentes_nuevas` y el radar las lee todos los días.

## El UX es condición

**Antes de entrar a la cola**, la idea trae su estudio: productos que ya funcionan, del rubro y de afuera (2; 4 para un enlatado), qué hacen bien, de
qué se quejan, qué se toma, y los pasos de hoy contra los propuestos. Sin eso se descarta.

**Antes de mostrarse**, `revision-ux.json` con las dos revisiones, hechas por otros: a ciegas (todos los objetivos logrados) y contra las
referencias (nada «peor» en pasos, claridad o aspecto, y que no parezca hecho con IA). El Bridge comprueba que sean de esa dirección,
posteriores a la idea y con sus informes y capturas. Lo hace `@nienfos/uat`: docs/UX-REVISION.md de la plataforma.

Lo que no tiene pantalla queda hecho y anotado (`sin_pantalla`), sin avisar.

## Enlatados

Una idea con `"donde": "enlatado"` va a la fábrica de la plataforma (en la Lenovo), que la arma entera. Pide 4 sitios distintos y mercado
estudiado. **De a uno**, como trabajo «grande» de la cola: el regulador la frena, la retoma y le cuenta el consumo de todos sus chats y testers.
`"enlatados": 1` es cuántos puede empezar sola; el resto espera a que Bruno decida la frecuencia con la medición del primero.

## Qué entra a la cola

Completa, no repetida (ni con otras palabras: oportunidades, cola, radar), no rechazada por Bruno, con dos apoyos independientes, 3 o más
sobre 5 después de pesar la objeción, y chica o media (o un enlatado). Una diferencia comprobada entre proyectos vale dos apoyos; cada sitio y cada fuente
de señales, uno. Esperan dos como mucho, además de las que corren: al
liberarse un lugar ya hay otra lista. Primero las de más puntaje.

Para `excluidos`, o si es algo que un cliente tendría que adoptar, queda como **diferencia**: se anota y no se construye.

**El filtro, medido (23/12/2026):** con las 43 señales reales del día, el motor de oportunidades propuso 10 ideas en 5 pasadas y su corte de 4
puntos descartó las 10 (ocho tenían 3 y dos, 2). Ahí se deja, porque nadie comprueba esa evidencia y lo que pasa se le avisa a Bruno. La
búsqueda acepta 3 porque comprueba cada apoyo, y lee esas mismas señales.

## Qué ve Bruno

Un solo aviso por día como mucho, y sólo de lo que pasó las dos revisiones de UX, con todo lo terminado: qué es, para quién, enlace, y Sirve / No sirve. Buscar y armar no avisan al terminar.
De 22 a 8 espera al resumen de las 8. No se recuerda. «No sirve» queda descartado y no vuelve; «Sirve» orienta. La respuesta tiene que
haberla dicho Bruno en ese chat.

## Pausar y apagar

En `~/.config/codex-bridge/novedades.json`, sin reiniciar:

```json
{ "busqueda": { "activo": true, "pausada": false, "dueno": "<cuenta de GitHub>", "cola_corta": 2, "minimo": 3, "maximo": 2, "ideas_tope": 80, "dias": 30,
                "excluidos": ["patsa"], "ignorar": ["repo-que-no-es-proyecto"], "ramas": {"sea": "main"}, "enlatados": 1, "nombrados": ["mcp"], "equipo_fabrica": "lenovo",
                "locales": {"orilla": "~/carpeta"}, "fuera": {"peloteo": "por qué no se puede leer"} } }
```

- `"pausada": true`: no busca más; lo ya elegido se termina.
- `"activo": false`: tampoco arranca lo elegido. Lo que ya corre se frena con `POST /voice/budget/pausar {"frenar": true}`.
- Entran solos los repositorios con cambios en los últimos `dias`; el que entró una vez queda.

## Direcciones

```
GET  /voice/busqueda                          para ver, armando, diferencias, matriz, proyectos sin leer   (?todo=1: evidencia, ideas, búsquedas hechas)
POST /voice/busqueda/entrega                  la búsqueda entera; con "ensayo": true comprueba y no entrega  ┐ sólo desde
POST /voice/busqueda/ideas/{id}               {"estado": "lista|descartada", "que_es", "para_quien", "como_verlo", "resultado"} ┘ esta máquina
POST /voice/busqueda/ideas/{id}/respuesta     {"role", "sirve", "motivo"}   409 si Bruno no lo dijo
```

Datos en `.data/busqueda.sqlite3`. Código: `backend/app/novelties/{hunt,ux,factory}.py`.

Con `ideas_tope` ideas elegidas esperando (80) no se busca: se arman las que hay. `maximo` es cuántas entran a la vez en la cola; con la semana atrasada, el doble ([presupuesto.md](presupuesto.md)).
