# El equipo como asistente: compromisos, reuniones, memoria y oportunidades

Va sobre las novedades ([novedades.md](novedades.md)): mismas fuentes, misma bandeja, mismos horarios. Agrega una memoria
(`memoria.sqlite3`, al lado de la bandeja, 0600) y un motor de oportunidades. Sin `novedades.json` no existe nada de esto.

```
fuentes → detector ──(modelo chico: resumen + compromisos citados)──→ bandeja ──→ aviso del rol
                                                                         │  ▲
                                 memoria: compromisos · personas · preferencias · oportunidades
                                                                         ▲
                          motor de oportunidades (señales sin modelo; una pregunta por día como mucho)
backend/app/novelties/{memory,desk,scout}.py
```

## Compromisos

Quién prometió qué, a quién, para cuándo y de dónde salió. Tres entradas:

- **Lo que escribe la gente** (grupos, WhatsApp, correo): sale en la misma llamada que ya resume el mensaje, sin llamadas extra.
  Lo de Bruno no se resume, salvo cuando promete algo.
- **Reuniones grabadas** (`relevamientos`): participantes, acuerdos y próximos pasos del resumen; la transcripción no se lee.
- **La charla con el equipo**: el rol anota lo que Bruno promete o cuenta (`POST /voice/commitments`).

Reglas que no dependen del modelo:

- Cada compromiso trae una **cita textual**; si la cita no está en el texto, se descarta. Un mensaje que intenta dar órdenes no
  anota nada.
- Lo que se anota o se cierra solo **siempre se cuenta** («Anoté: …», «Di por cumplido: …»), para que Bruno pueda corregirlo.
- Se cierra solo únicamente cuando un mensaje posterior de esa persona lo muestra, con su cita. Se reabre con una frase.
- Avisa la víspera y el día; al día siguiente dice que venció, una vez. Sin fecha no avisa: a la semana aparece en «falta».
  Lo que se anotó hoy no se recuerda hoy. Lo que se cumplió, se borró o cambió de fecha no se avisa aunque estuviera en cola.
- Borrar es recuperable: deja de aparecer y la misma fuente no lo vuelve a traer; «reabrir» lo devuelve.
- Dos textos son el mismo compromiso si son de la misma persona, van en la misma dirección (quién le debe a quién) y se
  parecen mucho (los números cuentan: «propuesta 1» no es «propuesta 2»). El mismo con otra fecha en otro mensaje lo reprograma.
- Sólo la misma persona, grupo o hilo puede dar por cumplido lo que se debe. Un número sin nombre no es nadie.
- Una reunión que no se pudo leer (sin cupo o falló el modelo) se reintenta 12 pasadas; después se avisa que quedó sin leer.
- Corregir, cerrar, reabrir y borrar piden que lo último que dijo Bruno en esa charla lo pida con palabras de esa acción
  (409 si no). Un «sí, dale» suelto no alcanza: el rol tiene que pedirle que lo diga.

Lo que tiene fecha se ve además en el Google Calendar de Bruno: [calendario-pendientes.md](calendario-pendientes.md).

## Lo que ya está hecho

Una pasada por día (`closing.py`, sin modelo, a la mañana) cruza cada compromiso abierto y cada decisión que espera a
Bruno con hechos comprobables, y muestra la prueba. **Nace apagada.**

| Prueba | Qué mira | Cierra sola |
|---|---|---|
| `cobro` | Gestión: mismo cliente, importe, moneda y cuota (±15 días), un solo cobro, y ya no figura como deuda | sí |
| `tienda` | La app con ese nombre existe, o esa versión está publicada en producción | sí |
| `correo` | Correo auténtico de Meta, Apple, Google o Mercado Libre que nombra a esa app | sí |
| `marca` | Un cambio con la línea `Cumple: <id del compromiso>`, incluido en lo último publicado | sí |
| `cambios` | El título de un cambio del mismo proyecto, posterior a la reunión, que dice casi lo mismo | propone |
| `grupo`, `repo` | Hay un grupo con ese cliente; existe el repo | propone |

- Si la fuente dice que falta (la cuota sigue impaga), eso le gana a cualquier parecido: no se propone.
- Pedir dos cosas a la vez, o dar a elegir, nunca cierra solo. Un repo muestra que algo se hizo, no que se mandó.
- Lo propuesto sale de «falta» y queda en una sola línea hasta que Bruno conteste. Se pregunta una vez,
  y todo junto: un solo aviso de la encargada con la lista completa (tema `cierres:preguntas`), contado como uno en el tope del día.
- Si Bruno dice que no estaba, esa prueba no vuelve; una nueva se propone, pero ya no cierra sola.
- Una decisión no se contesta: deja de listarse, y su ejecución queda abierta por si seguía algo. Si cambia la pregunta, vuelve.
- Lo que no se pudo leer se informa en `sin_leer` y no prueba nada. Git se lee de los clones de esta máquina, sin traer ni escribir:
  lo que se subió desde otra y no bajó acá, no se ve.
- Cerrar o reabrir pide las palabras de siempre («cerralo», «sigue pendiente»). `/voice/closings` sólo acepta a esta máquina.

## Antes y después de una reunión

Reunión = evento con invitados o enlace. Entre 3 horas y 30 minutos antes, la Vendedora cuenta en qué quedaron con esa gente, qué
les debemos y qué nos deben. **Si no hay nada anotado, no avisa.** El aviso de 30 minutos lleva lo mismo. Al terminar pregunta
una vez en qué quedaron, o lista lo que ya anotó.

## Personas y preferencias

De cada contacto: cuándo fue el último, por dónde y una línea de qué se trató (ya sin correos, teléfonos ni enlaces), más la
referencia a la novedad. Nunca el mensaje. «Acordate que…» guarda una nota; «olvidate de…» la borra y no la vuelve a aprender.
Lo que Bruno acepta o descarta se guarda con el motivo, y el motor no insiste con lo descartado.

## Motor de oportunidades

- Señales (sin modelo): temas que se repiten en 14 días, lo que sigue faltando, pedidos de clientes, fuentes caídas.
- Una pasada por día, de 7 a 21. Sin señales nuevas, **no llama al modelo**. Con señales, una llamada sin herramientas.
- Vale sólo lo que cita **dos señales de fuentes distintas** (una en robustez), trae su objeción y se pone 4 o 5 sobre 5.
- Lo parecido a algo ya propuesto o descartado no entra. La cola se ve en `GET /voice/opportunities`.
- Lo que intentó dar órdenes no llega al motor ni como señal, y una propuesta con una orden adentro se descarta.
- Lo chico de robustez o capacidad entra solo a la cola del regulador de cupo ([presupuesto.md](presupuesto.md)), que decide si
  hay lugar y lo construye en dev, sin terceros.

## Robustez

- **Tope de avisos comunes por día** (12): lo que pasa del tope espera al [resumen](resumen.md). Lo urgente no tiene tope.
- **Accesos por vencer**: se avisa 14 y 3 días antes, por fuente.
- **Autocontrol diario**: la mesa se manda un mensaje con una orden escondida. Si algo lo dejara pasar, apaga las acciones y lo
  que se anota solo, y avisa urgente. Vuelve sola cuando el control pasa.

## Direcciones

```
GET    /voice/memory?sobre=                      compromisos, personas y preferencias
POST   /voice/commitments                        anotar (el rol, de la charla)
PUT    /voice/commitments/{id}                   corregir            ┐
POST   /voice/commitments/{id}/cumplir|reabrir                       ├ sólo si Bruno lo pidió
DELETE /voice/commitments/{id}                   borrar              ┘
PUT|DELETE /voice/memory/personas                acordate / olvidate
POST   /voice/memory/preferencias                sirve | descartado, con motivo
POST   /voice/closings                           sólo desde esta máquina: lo que el control encontró hecho
POST   /voice/novelties/{id}/confirmar|descartar|deshacer   también contesta un «parece hecho»
GET    /voice/opportunities                      la cola y el estado del motor
POST   /voice/opportunities/{id}                 aceptada | descartada | hecha
POST   /voice/opportunities, GET …/senales       sólo desde esta máquina (el motor)
```

## Encender, apagar y mirar

En `~/.config/codex-bridge/novedades.json`, sin reiniciar:

```json
{ "activo": true, "compromisos": true, "tope_avisos_diario": 12,
  "oportunidades": { "activo": true, "hora": 7, "maximo": 2, "modelo": "claude-sonnet-5-6" } }
```

- `"compromisos": false` apaga lo que se anota solo y sus avisos; la memoria queda.
- `"cierres": {"activo": true, "hora": 7, "solos": true}` enciende el control de lo ya hecho; `"solos": false` hace que sólo proponga.
  `NOVEDADES_ENSAYO=1 scripts/novedades.sh cierres` muestra cada pendiente con su prueba y no entrega nada. Para comprobar una app de
  Google Play tiene que estar en `tiendas.google` de `conectores.json`.
- `scripts/novedades.sh oportunidades` hace una pasada ya y muestra qué propondría (`NOVEDADES_ENSAYO=1` para no entregar).
- `scripts/novedades.sh repaso` carga una vez los compromisos de las reuniones ya grabadas, en silencio y sin fechas viejas.
- Borrar todo lo aprendido: parar el Bridge y borrar `memoria.sqlite3`.

## Control de lo ya hecho, ensayo real (23/12/2026)

26 compromisos y 7 decisiones, 6 segundos, 0 llamadas al modelo: 0 cierres solos, 8 compromisos y 2 decisiones propuestos, y las 2
cuotas de SEA confirmadas como impagas. Contra repos que no son los suyos, un compromiso coincide por azar menos del 1 % de las veces.
Los 16 restantes no tienen prueba en ninguna fuente que se lea (lo que se mandó por WhatsApp o correo, lo que debe el cliente).

## Medido con datos reales (23/12/2026, sólo lectura)

| Fuente | Compromisos reales | Encontrados | Falsos | Perdidos | Modelo |
|---|---|---|---|---|---|
| 4 reuniones grabadas | 25 | 22 | 0 | 3 | 1 llamada, 18.500 tokens |
| 14 días de grupos, correo y WhatsApp (10 conversaciones con texto) | 0 | 0 | 0 | 0 | 3 llamadas, 7.100 tokens |

**Límites:** los audios de WhatsApp no se leen; el correo enviado por Bruno tampoco. Un compromiso condicional («si puede») no
se anota. Las reuniones se leen de la Lenovo: si está apagada, se recupera al volver.
