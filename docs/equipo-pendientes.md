# La hoja «Pendientes» de Equipo (25/12/2026, app 1.0.0+224)

Pedido de Bruno: cerrar cada tarjeta rápido desde arriba, sin bajar hasta «Archivar».
Sólo cambia la app; el Bridge no hizo falta tocarlo.

- **Cruz** arriba a la derecha de cada tarjeta sin archivar, abierta o cerrada. Archiva
  en un toque, también lo que trae de otra máquina.
- **Encabezado fijo:** título y cruz quedan arriba mientras se baja por esa tarjeta. Toda
  la hoja se mueve en un solo desplazamiento.
- **«Ya te lo conté»** no tiene cruz: el Bridge ya lo dio por archivado. Lo que Bruno
  cierra tampoco reaparece ahí.
- **«Siguió sin tu respuesta»** va en una línea que se abre, con su cruz. Lo que espera
  permiso no tiene cruz, no se pliega y no se contesta solo.
- El contenido usa el visor del chat (`RichMessageContent`): tablas, negritas, enlaces.

## Cómo se archiva sin perder nada

El Bridge no puede reabrir lo archivado, así que se le avisa cuando ya no se puede deshacer:

1. Al tocar la cruz la tarjeta sale y su id queda guardado en el teléfono (`archiving`).
2. «Deshacer» está 7 segundos; cada cruz nueva los reinicia. Devuelve de a una, desde la
   última, a su lugar.
3. Después sale `POST /voice/results/{id}/seen`. Salir de Equipo lo manda enseguida.
4. Sin red o con el Bridge caído, sigue cerrada, la hoja dice «Todavía no pude archivar
   N. Sigo probando.» y se reintenta solo. Si la app se cerró en el medio, sale al volver
   a abrir Equipo, antes de escuchar avisos.
5. Si el Bridge lo rechaza (4xx), la tarjeta vuelve a la lista y se dice. Antes, un error
   del Bridge se tomaba como archivado.

Lo descartado de «Siguió sin tu respuesta» se recuerda sólo en ese teléfono (`hidden`),
porque el Bridge no guarda ese dato: en otro teléfono se ve hasta que vence a las 24 h.

Código: `widgets/pending_results_sheet.dart`, `widgets/pending_permissions.dart`,
`VoiceClosedStore` en `services/voice_mode_controller.dart`. Pruebas:
`test/pending_results_close_test.dart`.
