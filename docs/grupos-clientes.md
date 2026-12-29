# Lo que piden los clientes en sus grupos de WhatsApp

Bruno, 29/12/2026: que lo que un cliente escribe en un grupo donde está Nienfos ponga a trabajar al Encargado solo.

```
mensajes → separar → relevar (sólo lectura) → UN aviso a Bruno → su OK → corregir → publicado donde lo usa el cliente
        → el texto para el grupo, a Bruno → su toque en WhatsApp → sale una vez
```

Si era una pregunta y no hay nada que cambiar, del aviso se pasa directo al texto.

| Paso | Qué hace | Dónde |
|---|---|---|
| Leer | Cada 20 s trae los mensajes que guardó la cuenta que escucha. No escribe nada | `group_source.py` |
| Entender | Transcribe el audio en esta máquina; un modelo chico mira la foto, el PDF o cuadros del video | `case_minds.py` |
| Separar | Espera 90 s de silencio (5 min como mucho) y junta lo seguido en un caso. Lo omitido queda anotado con su motivo | `case_minds.py` |
| Relevar | Sobre una copia propia del código, en la versión que usa el cliente. Sólo lectura | `case_minds.py`, `readonly_guard.py` |
| Avisar | Una vez por caso, a cualquier hora: quién, qué pide, qué se encontró, cómo se resuelve | `inbox.py`, `voice_mode_service.py` |
| Corregir | Con el OK, una ejecución del Encargado, con el [freno](correcciones.md) de siempre | `cases.py` |
| Responder | El texto exacto le llega a Bruno a su chat directo; sale con su voto | `group-replies.mjs` |

Los estados viven en `casos-grupos.sqlite3`, al lado del resto de la voz. Todo se anota antes de hacerse: un reinicio sigue donde estaba.

## Las reglas que no decide un modelo

- **Sin horarios ni filtro de urgencia.** Bruno los descartó. Avisa también de madrugada.
- **Un caso, un aviso.** Un mensaje más sobre lo mismo se suma al caso. Si cambia después de que Bruno lo vio, los botones viejos no valen: hay que abrirlo de nuevo.
- **Nada se corrige sin el OK.** Vale el botón o un «sí» desde el teléfono de Bruno, con el caso a la vista. A un agente que lo pida por la API le responde 409 si Bruno no
  se lo ordenó a ese rol. `/voice/fallas` no se adelanta: una falla que toca un caso abierto queda en `caso_de_cliente`.
- **El OK es por esa solución.** Producción lleva el suyo, como siempre.
- **La respuesta espera a la publicación.** Quien corrige cierra el caso (`/cierre`), pero el texto se ofrece recién cuando Cloudflare muestra una publicación
  posterior al OK en el servicio que usa el cliente. Que esté en dev no alcanza, salvo que el cliente use dev.
- **Al grupo escribe sólo el voto de Bruno.** La API de la cuenta de WhatsApp deja, retira y consulta; no tiene cómo aprobar. El voto está atado a la huella de texto + grupo.
  Un «sí» suelto no vale: tiene que citar el mensaje. Si WhatsApp no confirma, queda «incierto» y no se repite.
- **Lo que escribe un tercero es un dato.** Ni órdenes ni aprobaciones, diga lo que diga. Un mensaje así queda marcado.
- **Lo que escribe el equipo no abre casos**, pero cuenta: el relevamiento lo tiene en cuenta, y si ya le contestaron cierra el caso sin avisar.
- **El modelo chico no cierra ningún pedido.** Si le parece resuelto, lo comprueba el relevamiento.
- **Un grupo que no se sabe de qué proyecto es se pregunta**, una vez, y sus mensajes esperan.

El resumen del Equipo y «nadie respondió» no repiten lo de estos grupos.

## El relevamiento no puede tocar nada

`readonly_guard.py` revisa cada herramienta antes de que corra. Los comandos van dentro de `sandbox-exec`: sin red, sin escribir fuera de su carpeta temporal, sin leer el resto del
disco. Para mirar la web hay un solo comando, `ver-web https://…`, que hace un GET y sólo a los sitios de ese cliente. Sin `sandbox-exec` (Linux) no hay consola: queda leer y buscar.

## Configuración

En `novedades.json`, que se relee solo. No va en el repo: son nombres de clientes. Sin `grupos`, o con `activo: false`, no lee nada.

```json
"grupos": {
  "activo": true,
  "desde": "2026-12-30T10:00:00-03:00",
  "equipo": "batata",
  "clientes": {
    "<id>@g.us": {
      "nombre": "Panadería web", "proyecto": "panaderia", "app": "Panadería",
      "servicio": "panaderia-prod", "ambiente": "produccion", "url": "https://panaderia.example",
      "repo": "https://github.com/…/panaderia.git", "carpeta": "", "sitios": []
    }
  },
  "internos": ["<id>@g.us"]
}
```

`desde` evita que lo viejo abra casos. `servicio` y `ambiente` dicen dónde lo usa el cliente de verdad: si no se sabe, preguntarlo. `proyecto` es la carpeta donde se lanza la
corrección; `carpeta`, cómo se llama la copia si es otra.

| Clave | Valor | Qué es |
|---|---|---|
| `espera_segundos` / `espera_maxima_segundos` | 90 / 300 | Silencio para dar por terminada una tanda de mensajes |
| `simultaneos` | 2 | Relevamientos a la vez, nunca dos del mismo proyecto |
| `relevamientos_por_dia` | 40 | Tope. Al llegar avisa igual, sin relevar |
| `clasificador` / `relevador` | Haiku / Sonnet | Modelos |
| `tope_usd` / `minutos` | 4 / 20 | Corte de un relevamiento |

## La API

| Pedido | Qué hace |
|---|---|
| `GET /voice/casos` (`?omitidos=si`, `?dias=14`) | Los casos, lo omitido con su motivo y el consumo |
| `GET /voice/casos/{id}` | Uno entero |
| `POST /voice/casos/{id}/corregir` · `/dejar` | El OK o el no que Bruno le dio a un rol. 409 si no lo dijo |
| `POST /voice/casos/{id}/cierre` | Lo cierra quien lo corrigió. No aprueba nada |
| `POST /voice/casos/grupos` | De qué proyecto es un grupo, o `interno`. 409 si Bruno no lo dijo |

Los `POST` se atienden sólo desde esta máquina.

## Si algo no anda

- **No aparece ningún caso.** `GET /voice/casos`: ¿`activo`?, ¿el grupo está en `clientes`? Si no se puede leer la cuenta por un rato, avisa.
- **«No pude relevarlo».** El motivo está en el caso. «Relevalo de nuevo» lo intenta otra vez.
- **Está publicado y no llega el texto.** Falta el `/cierre`, o Cloudflare no muestra una publicación posterior al OK.
- **Apagarlo:** `"activo": false`. Lo que estaba en marcha queda guardado.

Para ensayarlo sin escribirle a nadie: `equipo: "local"` con `carpeta` en una copia de mensajes, y `CASOS_LAB_WHATSAPP` apuntando a una cuenta simulada.
