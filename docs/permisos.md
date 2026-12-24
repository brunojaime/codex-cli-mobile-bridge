# Permisos, preguntas y planes que esperan a Bruno

Un agente que pide algo queda parado hasta la respuesta. El Bridge que tiene a Equipo mira cada 5 segundos este Bridge y los de
`team_sources` (hoy la Lenovo) y:

1. avisa al teléfono en el momento (lo automático, de 22 a 8, no suena: queda en Pendientes);
2. lo muestra arriba de todo en Pendientes de Equipo, con proyecto, rol, máquina y hace cuánto espera. Permitir, Rechazar y Ver todo
   están ahí; el toque del aviso abre ese pedido;
3. lleva la respuesta a la máquina donde corre. Contestado en un lado, desaparece del otro. Lo vencido o de un trabajo terminado no se
   muestra ni se contesta.

El texto es la descripción que mandó el agente más marcas por reglas fijas («borra archivos», «publica», «producción»…). Las marcas
orientan; no deciden nada.

**Nada se concede solo**, tampoco si lo pide un agente por la terminal: contesta 403 ([ejecutor](ejecutor.md)). Si nadie contesta el permiso de un trabajo mandado a ejecutar, a los 10 minutos el agente sigue con otra
parte sin ese permiso («Siguió sin tu respuesta», 24 horas en Pendientes). En un chat que abrió Bruno, espera.

```
GET  /voice/permissions            esperan, informados
POST /voice/permissions/{id}       {"action": "allow" | "deny", "message"?, "answers"?, "mode"?}   409 si ya no esperaba
```

Registro de 30 días en `.data/permisos.sqlite3` (0600). Código: `application/services/permission_desk.py`; en la app,
`widgets/pending_permissions.dart`.
