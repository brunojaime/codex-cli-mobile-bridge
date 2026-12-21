"""Las pruebas nunca heredan la configuración del Bridge que las lanza.

Un agente que corre dentro de un Bridge hereda su entorno (CHAT_STORE_PATH,
PROJECTS_ROOT, …). Sin esto, las pruebas que construyen ``Settings()`` abren
la base real de ese Bridge y le aplican migraciones.
"""
import os

from backend.app.infrastructure.config.settings import Settings

_FIELDS = {name.upper() for name in Settings.model_fields}
for _name in list(os.environ):
    if _name.upper() in _FIELDS:
        os.environ.pop(_name, None)
