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
- **Construir por adelantado** está apagado salvo `oportunidades.construir.activo`. Encendido: una ejecución por día en la franja
  `desde`–`hasta` (por defecto 1 a 6; en la Mac se instaló 8 a 10, para que el resultado no llegue de noche), sólo robustez o
  capacidad de esfuerzo chico, sólo si no hay otra ejecución en curso y la semana de Claude está por debajo del tope (con el dato
  de uso de hace menos de una hora), en dev y sin terceros.

## Robustez

- **Tope de avisos comunes por día** (12): lo que pasa del tope espera al resumen de la mañana. Lo urgente no tiene tope.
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
GET    /voice/opportunities                      la cola y el estado del motor
POST   /voice/opportunities/{id}                 aceptada | descartada | hecha
POST   /voice/opportunities, GET …/senales       sólo desde esta máquina (el motor)
```

## Encender, apagar y mirar

En `~/.config/codex-bridge/novedades.json`, sin reiniciar:

```json
{ "activo": true, "compromisos": true, "tope_avisos_diario": 12,
  "oportunidades": { "activo": true, "hora": 7, "maximo": 2, "modelo": "claude-sonnet-5-6",
                     "construir": { "activo": false, "tope_semana": 70, "desde": 1, "hasta": 6 } } }
```

- `"compromisos": false` apaga lo que se anota solo y sus avisos; la memoria queda.
- `scripts/novedades.sh oportunidades` hace una pasada ya y muestra qué propondría (`NOVEDADES_ENSAYO=1` para no entregar).
- `scripts/novedades.sh repaso` carga una vez los compromisos de las reuniones ya grabadas, en silencio y sin fechas viejas.
- Borrar todo lo aprendido: parar el Bridge y borrar `memoria.sqlite3`.

## Medido con datos reales (23/12/2026, sólo lectura)

| Fuente | Compromisos reales | Encontrados | Falsos | Perdidos | Modelo |
|---|---|---|---|---|---|
| 4 reuniones grabadas | 25 | 22 | 0 | 3 | 1 llamada, 18.500 tokens |
| 14 días de grupos, correo y WhatsApp (10 conversaciones con texto) | 0 | 0 | 0 | 0 | 3 llamadas, 7.100 tokens |

**Límites:** los audios de WhatsApp no se leen; el correo enviado por Bruno tampoco. Un compromiso condicional («si puede») no
se anota. Las reuniones se leen de la Lenovo: si está apagada, se recupera al volver.
