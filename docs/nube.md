# La nube programa, la Mac comprueba

La nube de Claude Code es otra computadora de la cola del [regulador](presupuesto.md), **sólo para el código de nienfos-platform**. Hace cuatro cosas, cada una con su interruptor:

| | Desde | Al volver |
|---|---|---|
| Revisar paquetes del SDK | 25/12/2026 («Sí, mandá las tres») | Sale un trabajo aparte, «Comprobar y unir» |
| Las demos de la búsqueda (`demos`) | 27/12/2026, primera etapa | El **mismo** trabajo sigue en la Mac |
| Corregir una falla de un paquete (`correcciones`) | 27/12/2026, primera etapa | El **mismo** trabajo sigue en la Mac |
| Escribir pruebas del SDK (`pruebas`) | 29/12/2026 («Sí, mandalo»); apagado hasta instalarlo | El **mismo** trabajo sigue en la Mac |

```
cola → sesión en la nube → rama claude/… con informe → chat en la Mac, en la copia fija → unida a main (y publicada en dev, si es una demo) | descartada con motivo
```

Siguen siempre en la Mac: el Bridge y la voz, WhatsApp, claves, publicar, teléfonos, servicios reales e iPhone. No salen enlatados, apps ni clientes.

Allá todo es simulado. No recibe secretos, no publica y no toca `main`. Lo que vuelve no cuenta hasta que un chat de acá lo comprueba y el Bridge encuentra ese commit en GitHub.

## Prenderla y apagarla

Sin reiniciar, de cualquiera de las dos formas:

- «Apagá la nube» → `POST /voice/nube/apagar`. Siempre se puede. «Prendé la nube» → `/voice/nube/prender`, sólo si Bruno lo pide (409 si no). Se recuerda al reiniciar.
- En `~/.config/codex-bridge/novedades.json`, `"activo": false`:

```json
{ "nube": { "activo": true, "tarea": "trig_…", "simultaneas": 3, "por_dia": 6, "plazo_min": 90, "automatica": true, "cambio_minimo": 400,
            "tarea_trabajos": "trig_…", "demos": true, "correcciones": true, "pruebas": true, "trabajos_por_dia": 6, "plazo_demo_min": 180 } }
```

Con `demos`, `correcciones` o `pruebas` en `false`, sólo eso vuelve a hacerse acá. Al apagar todo, lo que todavía no había salido se hace en la Mac como siempre; lo que ya estaba allá espera en la cola.

Al apagarla no sale nada nuevo y a lo que corre se le pide que frene; al prenderla sigue donde quedó. La nube **no tiene un corte inmediato**: frena al leer el mensaje, en general en menos de un minuto. Mientras no lo confirma figura «Frenando», ocupa su lugar y se insiste en cada vuelta. Si justo se había cortado la respuesta y no se sabe si una salió, la busca para frenarla. Lo que ya volvió se comprueba igual. «Pausá lo automático» también la frena.

## Qué se manda

- **Lo que pide Bruno:** a un rol («mandá pagos a la nube»: un mensaje vale para una revisión, y sólo desde la charla de ese rol), o lo que manda una ejecución que él ordenó (`origen`, el id de la que llama). Si el Bridge no puede comprobar qué agente llama, responde 409. Cuenta como chat de Bruno, no espera el cupo automático, y no sale con 5 puntos o menos de la semana.
- **Sola:** con cupo automático de sobra, aunque haya ideas en la cola (con la semana atrasada, dos a la vez), el paquete con más de `cambio_minimo` renglones de código cambiados desde la última vez que se miró, se haya unido o no. De a una.

- **Repasos (`repasos`):** para que a la cola no le falte trabajo del SDK, entra el paquete que más cambió desde su último repaso, hasta tener `repasos_en_cola` (6) esperando. No van a la nube:
  los hace cualquier máquina. Ninguno se repite antes de `repaso_dias` (14; la mitad con la semana atrasada), y si ya se repasaron todos no se inventa. De fábrica está apagado.

- **Demos y correcciones:** salen de su cola de siempre, en su turno. De una demo viaja sólo la ficha pública de la idea: sin clientes, señales ni comparaciones. Una corrección va sólo si es del SDK, nombra de uno a tres paquetes, no es urgente ni grave ni toca producción, y es su primer intento. Lo que parezca traer una clave, un dato privado o pase de 14.000 letras se hace en la Mac, sin avisar a nadie.

- **Pruebas del SDK:** las pide Bruno a un rol, o una ejecución que él ordenó, con las mismas reglas que una revisión. La ficha dice qué cuidan (`protege`) y qué romper a propósito (`romper`). Con `cola`, el id de un trabajo del SDK que esperaba en la cola automática, sale ese mismo y no se duplica; de él viaja sólo el título, nunca su motivo ni su evidencia. Si la ficha trae una clave, un dato privado o el nombre de un cliente o enlatado, se rechaza y dice por qué. Las apps de clientes no van.

  **Una prueba vale sólo si se la vio fallar.** Cada una vuelve con su rotura (`<clave>.rotura/*.patch`). La Mac la aplica, exige que la prueba corra igual y falle, y deja el código como estaba. El Bridge no acepta el cierre si esas roturas no están en `main`.

Todas respetan pausa, consumo extra pago, ventana de 5 horas, dato de uso viejo, disco y reinicio pendiente.

```
GET  /voice/nube                 corriendo, en cola, por comprobar y cerradas (también en /voice/budget y, lo que corre, en /voice/board)
GET  /voice/nube/{id}            rama, commit, enlace a la sesión y resultado
POST /voice/nube                 {"role" u "origen", "paquetes": ["payments"], "foco": "…"}         ┐ sólo desde esta máquina
                                 {…, "tipo": "pruebas", "paquetes", "titulo", "protege", "romper", "terminado", "cola"?, "tamano"?}
POST /voice/nube/{id}/cierre     {"resultado": "unida|descartada", "commit", "motivo", "pruebas"}   ┘
```

## La copia fija

Todo se comprueba en `~/.cache/nienfos-nube/copia`, una sola y reutilizable, con `copia.sh pedir | soltar` (explicado en `scripts/nube/README.md` del SDK). El regulador no abre dos comprobaciones a la vez y el programa tiene además su propio turno, por si alguien la usa a mano. Entre un trabajo y otro queda limpia; lo que no se haya subido se guarda antes en `rescate/`. Está fuera de Syncthing y de lo que borra la limpieza (`work-*` y cachés con nombre).

## Topes

3 a la vez; la configuración puede llegar a 4 y no más. Ocupa lugar todo lo que pueda estar andando allá: también lo frenado, lo que no contestó y lo que se dejó de lado sin confirmar. 6 revisiones por día y, aparte, 6 demos, correcciones o pruebas; 3 sesiones por trabajo, un solo reintento de la comprobación. Un dato mal escrito en la configuración vale lo de siempre: no frena la cola.

## Cuando falla

| Qué pasa | Qué hace el Bridge |
|---|---|
| La nube no contesta al pedir | Queda en la cola y prueba cada vez más espaciado, hasta una hora. No gasta intentos ni frena al resto de la cola |
| Se corta la respuesta y no se sabe si salió | Busca esa sesión por su clave antes de abrir otra |
| Lleva 10 minutos quieta sin informe, o no termina en 90 | Vuelve a la cola; a la tercera sesión una revisión se cierra como «No salió» y avisa una vez; lo demás se hace en la Mac. A una demo se le dan 180 minutos |
| Se corta la red mientras corre | Vale lo último que se supo; el plazo corre igual |
| El chat de la Mac termina sin cerrarla | Sale otro; si tampoco, avisa. No se unió nada |
| Una rama de la nube aparece en `main` y nadie la estaba comprobando | Apaga la nube y avisa |
| Se daña `.data/nube.sqlite3` o falta un registro | Guarda el archivo aparte, empieza otro, saca de la cola lo que quedó sin datos y avisa. El resto de la cola sigue |

## Cómo sale una sesión

Hay una tarea programada de claude.ai, **sin horario y sin conectores**, con las reglas fijas; el trabajo está en `scripts/nube/PEDIDO.md` del SDK. Las demos, correcciones y pruebas usan otra igual (`tarea_trabajos`), con `PEDIDO-TRABAJO.md` y el resumen `CONTEXTO.md`. El Bridge sólo las dispara con la clave y los paquetes o la ficha, y rechaza un foco que parezca traer una clave.

- `cloud_sessions.py` usa la CLI con el modelo rápido como caño: `exact_call.py` deja una sola llamada y le pone él mismo la orden preparada, letra por letra: el modelo no la copia (hasta el 31/12 la copiaba, se equivocaba y gastaba los tres intentos). Se cree lo que devuelve la herramienta, no lo que dice el modelo.
- **Permisos:** disparar una sesión pide aprobación. Se usa el modo que Bruno configuró para los agentes de este Bridge (`CLAUDE_PERMISSION_MODE`, hoy `bypassPermissions`). Si se cambia por uno que pregunta, la nube deja de salir y el trabajo queda en la cola.
- **Lo que no tiene traba técnica:** la app de GitHub llega a todos los repositorios de Bruno. Que la nube use sólo éste lo dicen el pedido y la tarea; que una rama no llegue a `main` lo limita además el permiso de cada sesión, y el Bridge lo controla.

## Cuánto gasta

Sale del mismo cupo semanal; no hay consumo extra. Mientras corre, el Bridge no puede medirla: el total sí se ve en la pantalla de uso. Al volver trae su consumo (`<clave>.uso.json`), que se controla y se suma a su trabajo; se promedia aparte de lo local. Referencia del 25/12: menos de un cuarto de punto por revisión, más la comprobación en la Mac.

Todo lo que habla con la nube o con GitHub corre en su propio hilo: el regulador sólo anota lo que quiere y nunca espera a la red.

Datos en `.data/nube.sqlite3`; copia mínima del SDK (2 MB) y copia fija (unos 600 MB) en `~/.cache/nienfos-nube`. Código: `backend/app/novelties/cloud.py`. Sólo está encendida en la Mac.
