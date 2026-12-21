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

# Tampoco leen el ``.env`` del checkout: en el Bridge de producción trae
# AI_PROVIDER=claude, y entonces las pruebas que usan el Codex falso mandaban
# su mensaje a Claude real (abría un chat de verdad con «legacy delta format»).
Settings.model_config["env_file"] = None
