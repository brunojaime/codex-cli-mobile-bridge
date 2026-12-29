"""Las pruebas nunca heredan la configuración del Bridge que las lanza.

Un agente que corre dentro de un Bridge hereda su entorno (CHAT_STORE_PATH,
PROJECTS_ROOT, …). Sin esto, las pruebas que construyen ``Settings()`` abren
la base real de ese Bridge y le aplican migraciones.
"""
import os
from pathlib import Path

import pytest

from backend.app.application.services.script_environment import script_environment
from backend.app.infrastructure.config.settings import Settings
from tests.bridge_process import BridgeProcess

_FIELDS = {name.upper() for name in Settings.model_fields}
for _name in list(os.environ):
    if _name.upper() in _FIELDS:
        os.environ.pop(_name, None)

# Tampoco leen el ``.env`` del checkout: en el Bridge de producción trae
# AI_PROVIDER=claude, y entonces las pruebas que usan el Codex falso mandaban
# su mensaje a Claude real (abría un chat de verdad con «legacy delta format»).
Settings.model_config["env_file"] = None

# Los scripts generados se prueban con el mismo ``python3`` que les da el Bridge:
# el del sistema puede no traer PyYAML (macOS no lo trae).
os.environ["PATH"] = script_environment()["PATH"]

# La habilidad de diseño se instala por equipo; las pruebas usan una propia.
os.environ["VISUAL_UX_POLISH_SKILL_PATH"] = str(
    Path(__file__).parent / "fixtures/visual-ux-polish/SKILL.md"
)

# Ni la flota real: cada prueba que levanta la app dejaba un hilo pidiéndole
# Equipo al Bridge de la Lenovo cada 10 s hasta el final de la suite, y la dejó
# sin contestar (24/12/2026). La variable de menor prioridad, así las pruebas
# que arman su propia flota siguen mandando.
for _name in ("FLEET_REGISTRY", "FLEET_HOSTS_FILE", "FLEET_SELF_HOST", "FLEET_KEY"):
    os.environ.pop(_name, None)
os.environ["RELEVO_HOSTS_FILE"] = "/nonexistent/flota-de-pruebas.json"

# Ni las novedades de este equipo: con los reels o la nube encendidos acá, la app de prueba también los encendía.
os.environ["NOVEDADES_CONFIG"] = "/nonexistent/novedades-de-pruebas.json"

# El Bridge arranca sus apps MCP con ``uv run --project``: con un ``.venv`` enlazado al de producción
# reinstaló ahí el paquete apuntando a un clon de prueba (24/12/2026). Las pruebas usan lo que ya está.
os.environ["UV_NO_SYNC"] = "1"


@pytest.fixture(autouse=True)
def _no_bridge_left_open():
    yield
    BridgeProcess.close_all()
