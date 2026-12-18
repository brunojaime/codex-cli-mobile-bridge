# Reconciliación de envíos del intake de Domain Factory — DEV

Encargo: los envíos de la cola consumidos por el intake de Domain Factory deben poder reconciliarse por `client_submission_id`. Rama: `dev/bridge-bugfixes-20261107`.

Estado inicial comprobado: checkout limpio, HEAD `3cee1e1`. El resultado previo (`e2699bc`, paginación de GitHub) no tocaba este flujo y el defecto seguía presente. No se repitieron cambios anteriores.

## Defecto

`MessageService.submit_message` recibe `client_submission_id`, pero `_maybe_consume_domain_factory_intake` no lo recibía y creaba el mensaje del usuario con `uuid4()`. Por eso `find_client_submission` devolvía `None` para turnos ya guardados y completados. Tras un reinicio en `submitting`, o ante un error ambiguo posterior a la entrega, la cola marcaba el envío como `uncertain` y bloqueaba la conversación.

## Cambio

[message_service.py](../../backend/app/application/services/message_service.py): `submit_message` pasa `client_submission_id` al intake. Ahí el mensaje del usuario usa `_client_submission_message_id(client_submission_id)` cuando el id viene informado y `uuid4()` cuando no viene, igual que el flujo normal. El resto de Domain Factory, el contrato HTTP, el cliente móvil y los estados de la cola no cambian.

La idempotencia ante reintentos ya la garantiza la cola: consulta `find_client_submission` antes de encolar y, ante errores ambiguos, reconcilia o se detiene en `uncertain` sin reenviar. Ahora esa consulta también encuentra los envíos del intake.

## Evidencia de validación

[Regresión](../../tests/test_domain_factory_service.py) `test_domain_factory_intake_is_reconcilable_by_client_submission_id`: envía con `client_submission_id="domain-factory-submission-0001"` y verifica que el job tenga el `user_message_id` determinístico. También verifica que `find_client_submission` devuelva el mismo job y que un id ajeno devuelva `None`.

- Contra el código previo: **falló** (`user_message_id` era un UUID aleatorio en lugar de `client-intake-77538fa0…`).
- `python -m pytest tests/test_domain_factory_service.py -q`: **15 aprobadas**, incluida la prueba existente sin `client_submission_id`.
- `python -m pytest tests/test_message_outbox.py -q`: **9 aprobadas**.
- `ruff check` sobre los dos archivos modificados: sin incidencias.

## Publicación pendiente

No se reiniciaron servicios, no se publicó nada y no se modificó producción. El cambio es sólo de backend; no requiere entrega móvil. Según `docs/automatic-dev-bugfixes.md`, el coordinador comprueba el commit y DEV, ejecuta el drain y publica.
