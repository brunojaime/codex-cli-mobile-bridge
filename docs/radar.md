# El radar tecnológico

Busca tecnología que sirva para el SDK, el Bridge y las apps, y la lleva hasta una prueba medida. No es otro motor: lo que hay que
pensar entra como un trabajo más a la cola del [regulador de cupo](presupuesto.md), que decide si hay lugar.

```
fuentes (editables) ─ todos los días, sin modelo ─→ lo que no estaba ─→ «evaluar N novedades» ┐
búsquedas abiertas ─ una vez por semana ────────────────────────────→ «pasada abierta»         ├→ cola del regulador
tema «integraciones» ─ todos los días, un frente distinto ──────────→ «integraciones, 02/01»   │
fichas para probar ─ de a tres ─────────────────────────────────────→ «probar X» en dev        │
fichas de integraciones ─ de a una ─────────────────────────────────→ «integrar X» en el SDK   ┘
```

- **Diaria:** a partir de las 6. RSS, Atom, publicaciones de GitHub, npm, PyPI o títulos de una página. La primera lectura de una
  fuente es punto de partida: sólo cuenta como nuevo lo de los últimos 7 días. Sin novedades, no hay trabajo ni gasto.
- **Páginas (`html`):** un punto de Markdown entra entero aunque ocupe varios renglones, y lo que no cabe en el título va al detalle. La inicial
  de un avatar no es texto: el tema de un foro es el mismo responda quien responda. Si cambia cómo se arma un título, subir `READER` en
  `radar.py`: en la primera lectura de cada fuente, lo ya publicado es punto de partida y no novedad.
- **Fuente caída:** figura en `fuentes_no_leidas` con el motivo y se reintenta al otro día. A la tercera, avisa. Una respuesta sin
  ítems también es «no leída».
- **Semanal abierta:** sólo si la [búsqueda propia](busqueda.md) está apagada: encendida, explora ella y le suma fuentes al radar. Parte de necesidades. El Bridge rechaza la entrega si menos de un tercio de las búsquedas es exploración libre, si
  menos de la mitad de lo evaluado lo encontró el radar, o si más de la mitad de las búsquedas ya se habían hecho.
- **Por tema:** `temas` en la configuración, cada tantos días o semanas. Hoy uno: **integraciones con otras marcas**, **todos los días** (Bruno, 01/01/2027), explicado abajo.
- **Fichas:** probar (con fuente oficial), observar (con fecha o condición: con fecha, vuelve sola) o descartar con motivo. Como mucho dos
  propuestas por proveedor y pasada. Lo ya evaluado no entra de nuevo sin decir qué cambió.
- **Frente:** una etiqueta libre para agrupar. No limita qué se lee.
- **Fuentes que no aportan:** con menos de una útil cada diez, pasan a leerse cada 3 días y después cada 7. Las de seguridad, siempre
  a diario.
- **Avisos:** lo urgente, lo que quedó adoptado y un resumen por semana. Nada más. De integraciones, sólo lo listo para ver o lo que necesita algo de Bruno.
- Lo que intenta dar órdenes no entra, ni como novedad ni como ficha.

## Integraciones: buscar todos los días y armar lo bueno

- **Una pasada chica por día**, desde la hora del radar. Si la anterior sigue en la cola, esa es la de hoy: no se acumulan. Un día perdido no se recupera.
- **Un frente por día** (`FRONTS` en `radar.py`, 25): sale el que hace más que no se mira. Son por dónde empezar, no un límite: uno es «lo que nadie nombró» y cada pasada lleva al menos una búsqueda libre.
- **Un día sin nada** se cierra con 2 búsquedas nuevas y sin fichas. Una búsqueda hecha en los últimos 90 días no cuenta como nueva.
- **No repite** lo ya mirado o descartado, lo que está en `packages/connectors/src/catalog.js` (hecho o anotado, leído de `origin/main`) ni lo que está en la cola, aunque se diga con otras palabras. Si de verdad es
  otra cosa, se entrega con `cambio`.
- **De ficha a integración:** «probar» pide `valor` (1 a 5; con menos de 3 no se arma), `acceso`, `ya_tenemos` y, si no es gratis, `falta`. Hasta dos por pasada. El Bridge suma a la cola **una por vez**, la de más valor:
  trabajo `integra-integraciones-<ficha>`. No entra otra hasta que termine (una frenada guarda el lugar 7 días). Si termina sin cerrar la ficha, vuelve una sola vez para cerrarla.

| `acceso` | Hasta dónde se arma |
|---|---|
| `libre` | Andando en la demo de dev |
| `pago` | Programada y apagada, sin contratar |
| `alta` | Armada hasta la cuenta, la aprobación o la tarjeta, y lo que falta escrito |

- **Nunca:** crear cuentas, aceptar términos, contratar, mandar formularios o mails, ni adoptarla en Arandela o en apps de clientes.
- **Avisa una vez por integración**, al cerrarla, con el enlace y lo que falta. La pasada diaria no avisa.
- **Cupo:** el automático de siempre, con sus frenos (pausa, disco, carga). Lo gastado por pasada está en `temas[].gasto`, en puntos de la semana.
- **Ver:** `GET /voice/radar` → `temas`: `frecuencia`, `proxima`, `frente`, `proximo_frente`, `integrando`, `esperan_turno`, `gasto`.
- **Apagar sin reiniciar:** dentro de `radar` en `novedades.json`, `"temas": []`. Frena también lo que estaba en la cola sin empezar; lo que ya corre termina. Sólo buscar, sin armar:
  `"temas": [{"id": "integraciones", "integra": false}]`. Más espaciado: `"dias": 3`, o `"semanas": 2, "dia": 2` como antes. Lo que no se escribe toma el valor de fábrica.

## Direcciones

```
GET  /voice/radar               urgente, adoptado, probando, observando, temas con su próxima fecha, fuentes no leídas   (?todo=1: además búsquedas y fuentes)
GET  /voice/radar/novedades     lo nuevo sin evaluar
POST /voice/radar/fuentes       {"role", "accion": "sumar|silenciar|activar", "nombre", "tipo", "url", "frente"}   sólo si Bruno lo pidió
POST /voice/radar/leer          la pasada diaria, ahora                 ┐
POST /voice/radar/fichas        entregar una pasada                     ├ sólo desde esta máquina
POST /voice/radar/fichas/{id}   {"estado": "probando|adoptada|descartada", "resultado", "enlace", "falta", "enlace_falta"} ┘
```

Entregar una pasada:

```json
{ "pasada": "abierta-2026-52", "abierta": true,
  "busquedas": [{ "busqueda": "…", "tipo": "libre|semilla", "frente": "…", "dio": "qué dio, o nada" }],
  "fichas": [{ "titulo": "…", "frente": "…", "proveedor": "…", "que_es": "…", "fecha": "…", "fuente_oficial": "https://…", "otras_fuentes": [],
    "estado": "beta|estable", "costo": "…", "argentina": "si|no|no se sabe", "licencia": "…", "para": "app o paquete", "ya_tenemos": "…", "objecion": "…",
    "prueba": "chica, con resultado medible", "veredicto": "probar|observar|descartar", "motivo": "…", "volver_a_mirar": "2027-02-01 o una condición",
    "origen": "nombrado|radar", "como": "qué búsqueda la encontró", "urgente": false, "esfuerzo": "chico|medio|grande", "item": "id de la novedad",
    "valor": 4, "acceso": "libre|pago|alta", "falta": "qué tiene que dar Bruno", "cambio": "qué cambió, si ya estaba" }],
  "fuentes": [{ "nombre": "…", "tipo": "rss|atom|github|npm|pypi|html", "url": "…", "frente": "…", "por_que": "…" }],
  "vistas": ["ids de novedades que no merecían ficha"] }
```

En `novedades.json`: `"radar": { "activo": true, "hora": 6, "dia_abierta": 0 }` (0 = lunes). Datos en `.data/radar.sqlite3`.
