# Encargado que delega (modo voz)

Bruno le habla sólo al Encargado. Un pedido sobre un proyecto abre (o reutiliza, 24 h) un chat «Encargo · <proyecto>» en ese proyecto con el pedido completo; el Encargado no trabaja ni gasta turnos mientras tanto.

- Tablero durable en `VOICE_MODE_DELEGATION_STATE_PATH` (por defecto `.data/voice_delegations.json`): proyecto, pedido, chat hijo, estado (trabajando, esperando_decision, terminado, fallo) y último resumen. Sobrevive a la rotación de 2 h y a reinicios.
- Un hilo del backend refresca el tablero; al terminar el hijo se encola un aviso (`GET /voice/notices/next`, `POST /voice/notices/{id}/ack`) y sale el push habitual del Bridge («Terminó lo de X»). Los avisos se entregan de a uno.
- «Pasalo a QA» / «perfecto, ahora…» van al MISMO chat hijo. Si el hijo escribe `DECISIÓN:` el aviso es de tipo decision y la próxima respuesta de Bruno vuelve al hijo.
- «¿Cómo va X?» responde desde el tablero y el último texto del hijo, sin despertarlo.
- Pedidos de plataforma/SDK van a la Ingeniera; al terminar se ofrece pasarlo a los clientes indicados con `CLIENTES:`.
- `VOICE_MODE_DELEGATION_ENABLED=false` lo apaga; `VOICE_MODE_PROJECT_ALIASES` mapea nombres dichos a carpetas.
- El hijo no publica QA/prod sin el OK de Bruno.

Verificado 18/12/2026 en un backend de prueba aislado (puerto 8001, proyectos de juguete): delegación, «¿cómo va?», aviso de fin, seguimiento en el mismo chat, decisión ida y vuelta y dos proyectos en paralelo. Suite completa sin fallos nuevos respecto de 119ee6c (157 fallos previos del entorno). Push real al teléfono y la app no se probaron en dispositivo.
