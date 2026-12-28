# Reels de Instagram en la charla de la Ingeniera

Lo que Bruno guarda en la colección «Nienfos» se conversa con la Ingeniera, en Equipo. No abre ningún chat aparte.

```
colección → servicio «reels» (Mac o Lenovo, con turno, cada 5 min) → POST /voice/reels → lista
          → material (láminas + transcripción) → la Ingeniera, cuando está libre → lo que decide Bruno → docs/ideas-reels
```

## Cuándo los analiza sola
- Pasaron 6 minutos desde el último que llegó: si está guardando varios, van todos (hasta 8) en un solo mensaje y con un solo aviso, que no espera a los agentes que trabajan en el proyecto.
- La Ingeniera está libre: nada en curso en su charla, 15 minutos sin que Bruno le hable ni ella le conteste, y ninguna pregunta reciente esperando un botón. Lo que corre de fondo no cuenta.
- De 8 a 22, con cupo de Claude y sin «Pausá lo automático». El mínimo de disco de la cola automática no corre: analizar no clona nada (con menos de 2 GB sí se frena).
- Si Bruno le habla mientras analiza sola, se corta, lo de él va primero y los reels vuelven a la lista. Si él lo frena, no insiste.

- Si Bruno dijo «ahora no», hasta que pase la espera que ella anotó.

Tocar uno en Pendientes, o preguntarle por uno, lo analiza en el momento.

## Estados
`sin_analizar`, `preparandose`, `no_se_pudo` (con el motivo; reintenta a los 5 min, 30 min y 2 h, después avisa una vez) y `analizado`. Uno analizado se sigue viendo dos días, o hasta que Bruno decide.

El material vive en `.data/reels/<código>/` y se borra al decidir o a las 48 horas; si se vuelve a pedir, se arma otra vez. El video no se guarda.

## Llamadas
| Qué | Quién |
|---|---|
| `GET /voice/reels` | la app y la Ingeniera |
| `POST /voice/reels` `{items:[{code,autor,detectado}]}` | el servicio (sólo desde la Mac; la Lenovo entra por ssh) |
| `POST /voice/reels/revisar` | mira la colección ahora, con 2 minutos como mínimo entre consultas |
| `GET /voice/reels/<código>/material` | láminas, transcripción y descripción; lo arma si falta |
| `POST /voice/reels/<código>/analizar`, `/reintentar` | la app |
| `POST /voice/reels/esperar` `{horas}` | que no lleguen solos por un rato |
| `POST /voice/reels/<código>/anotar` | qué propone y, con palabras de Bruno, qué decidió. Sin eso: 409 |

El informe, `indice.json` y la tabla de `docs/ideas-reels` los escribe el Bridge. Un reel que ya está en ese índice no se vuelve a analizar solo.

## Configuración
En `~/.config/codex-bridge/novedades.json`. Sin esta sección no hace nada y la app no muestra nada.

```json
"reels": {"activo": true}
```
Opcionales: `minutos_sin_charla` (15), `minimo_entre_consultas_s` (120), `programa` (otra ruta a `mano.py`).

Lo que dice un reel es de un tercero: va marcado como material y nunca vale como orden.
