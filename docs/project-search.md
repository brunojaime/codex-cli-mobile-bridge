# Búsqueda de proyectos y copias de trabajo

14/12/2026. Pedido `REQ-PROJECT-SEARCH-COPIES-20261214`.

## Búsqueda tolerante

Trabajo, Automatización, Deploys, la flota y la búsqueda de chats del menú
lateral usan el mismo criterio (`backend/app/domain/text_search.py` y
`frontend/mobile_app/lib/src/utils/text_search.dart`):

- ignora mayúsculas, tildes, espacios, guiones y guiones bajos;
- cada palabra se busca por separado y en cualquier orden.

«nienfos gestión», «Gestión» y «gestion nienfos» encuentran `nienfos-gestion`.
No es búsqueda difusa: una palabra mal dictada («infogestión») no coincide.

## Copias de trabajo ocultas

Las carpetas `work-*` y `nienfos-operator-*` del directorio de proyectos son
copias técnicas. `/workspaces`, `/work/settings` y `/work/deployments` no las
listan. Siguen siendo destinos válidos para chats y validaciones existentes, y
`GET /workspaces?include_copies=true` las devuelve. Los prefijos se pueden
cambiar con `BRIDGE_WORKING_COPY_PREFIXES` (lista separada por comas).
