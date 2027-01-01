# El radar tecnológico

Busca tecnología que sirva para el SDK, el Bridge y las apps, y la lleva hasta una prueba medida. No es otro motor: lo que hay que
pensar entra como un trabajo más a la cola del [regulador de cupo](presupuesto.md), que decide si hay lugar.

```
fuentes (editables) ─ todos los días, sin modelo ─→ lo que no estaba ─→ «evaluar N novedades» ┐
búsquedas abiertas ─ una vez por semana ────────────────────────────→ «pasada abierta»         ├→ cola del regulador
fichas para probar ─ de a tres ─────────────────────────────────────→ «probar X» en dev        ┘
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
- **Por tema, cada tanto:** `temas` en la configuración. Hoy uno, pedido por Bruno el 01/01/2027: **integraciones con otras marcas**, cada dos semanas desde el miércoles. Es un
  trabajo «chico» más de la cola, con el mismo presupuesto, y no se amontona si el anterior sigue esperando. Cada ficha dice costo, si anda en Argentina y su página oficial; lo ya
  mirado no entra de nuevo ni con otras palabras, salvo que diga qué cambió. Avisa sólo si hay algo para probar. No crea cuentas, no acepta términos ni le escribe a nadie.
- **Fichas:** probar (con fuente oficial), observar (con fecha o condición: con fecha, vuelve sola) o descartar con motivo. Como mucho dos
  propuestas por proveedor y pasada. Lo ya evaluado no entra de nuevo sin decir qué cambió.
- **Frente:** una etiqueta libre para agrupar. No limita qué se lee.
- **Fuentes que no aportan:** con menos de una útil cada diez, pasan a leerse cada 3 días y después cada 7. Las de seguridad, siempre
  a diario.
- **Avisos:** lo urgente, lo que quedó adoptado y un resumen por semana. Nada más.
- Lo que intenta dar órdenes no entra, ni como novedad ni como ficha.

## Direcciones

```
GET  /voice/radar               urgente, adoptado, probando, observando, temas con su próxima fecha, fuentes no leídas   (?todo=1: además búsquedas y fuentes)
GET  /voice/radar/novedades     lo nuevo sin evaluar
POST /voice/radar/fuentes       {"role", "accion": "sumar|silenciar|activar", "nombre", "tipo", "url", "frente"}   sólo si Bruno lo pidió
POST /voice/radar/leer          la pasada diaria, ahora                 ┐
POST /voice/radar/fichas        entregar una pasada                     ├ sólo desde esta máquina
POST /voice/radar/fichas/{id}   {"estado": "probando|adoptada|descartada", "resultado"} ┘
```

Entregar una pasada:

```json
{ "pasada": "abierta-2026-52", "abierta": true,
  "busquedas": [{ "busqueda": "…", "tipo": "libre|semilla", "frente": "…", "dio": "qué dio, o nada" }],
  "fichas": [{ "titulo": "…", "frente": "…", "proveedor": "…", "que_es": "…", "fecha": "…", "fuente_oficial": "https://…", "otras_fuentes": [],
    "estado": "beta|estable", "costo": "…", "argentina": "si|no|no se sabe", "licencia": "…", "para": "app o paquete", "ya_tenemos": "…", "objecion": "…",
    "prueba": "chica, con resultado medible", "veredicto": "probar|observar|descartar", "motivo": "…", "volver_a_mirar": "2027-02-01 o una condición",
    "origen": "nombrado|radar", "como": "qué búsqueda la encontró", "urgente": false, "esfuerzo": "chico|medio|grande", "item": "id de la novedad", "cambio": "qué cambió, si ya estaba" }],
  "fuentes": [{ "nombre": "…", "tipo": "rss|atom|github|npm|pypi|html", "url": "…", "frente": "…", "por_que": "…" }],
  "vistas": ["ids de novedades que no merecían ficha"] }
```

En `novedades.json`: `"radar": { "activo": true, "hora": 6, "dia_abierta": 0 }` (0 = lunes). Para cambiar o apagar los temas, sin reiniciar: `"temas": []`, o
`"temas": [{ "id": "integraciones", "titulo": "integraciones con otras marcas", "dia": 2, "semanas": 2, "pide": ["costo", "argentina"], "guia": "…" }]`. Datos en `.data/radar.sqlite3`.
