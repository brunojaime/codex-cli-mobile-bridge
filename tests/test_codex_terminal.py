import json
import subprocess

import pytest

from scripts import codex_terminal as ct

CONFIG = 'model = "gpt-6.1-sol"\nmodel_reasoning_effort = "medium"\n\n[profiles.otro]\nmodel = "gpt-6.1-sol"\n'
BASHRC = "case $- in\n    *i*) ;;\n      *) return;;\nesac\nexport INTERACTIVO=1\n"


def ejecutable(ruta, dice):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(f'#!/bin/sh\necho "{dice} $*"\n')
    ruta.chmod(0o755)


@pytest.fixture
def equipo(tmp_path, monkeypatch):
    """Un equipo como la Lenovo y Batata el 24/12/2026: modelo sin permiso y snap primero."""
    home = tmp_path / "casa"
    ejecutable(tmp_path / "snap/bin/codex", "snap")
    ejecutable(home / ".nvm/versions/node/v9.1.0/bin/codex", "viejo")
    ejecutable(home / ".nvm/versions/node/v22.2.0/bin/codex", "nvm")
    (home / ".codex").mkdir()
    (home / ".codex/config.toml").write_text(CONFIG)
    (home / ".codex/config.toml").chmod(0o600)
    (home / ".codex/models_cache.json").write_text(json.dumps({"models": [
        {"slug": "gpt-reserve", "visibility": "hide"}, {"slug": "gpt-6-luna", "visibility": "list"},
        {"slug": "gpt-5.6-luna", "visibility": "list"}]}))
    (home / ".bashrc").write_text(BASHRC)
    monkeypatch.setenv("CODEX_TERMINAL_PATH", f"/usr/bin:/bin:{tmp_path}/snap/bin")
    return home


def test_detecta_las_dos_causas(equipo):
    mal = ct.problemas(equipo)
    assert len(mal) == 2
    assert "gpt-6.1-sol" in mal[0] and "gpt-reserve" not in mal[0]
    assert "/snap/" in mal[1]


def test_arregla_y_repetir_no_cambia_nada(equipo):
    ct.arreglar(equipo)
    config = equipo / ".codex/config.toml"
    assert config.read_text() == CONFIG.replace("gpt-6.1-sol", "gpt-6-luna", 1)
    assert config.stat().st_mode & 0o777 == 0o600
    assert ct.problemas(equipo) == []
    salida = subprocess.run([ct.programa(equipo), "exec", "dos palabras"], env={"HOME": str(equipo), "PATH": "/usr/bin:/bin"},
                            text=True, capture_output=True).stdout
    assert salida == "nvm exec dos palabras\n"
    antes = (equipo / ".bashrc").read_text()
    assert ct.arreglar(equipo) == [] and (equipo / ".bashrc").read_text() == antes


def test_volver_deja_todo_como_estaba(equipo):
    ct.arreglar(equipo)
    ct.volver(equipo)
    assert (equipo / ".codex/config.toml").read_text() == CONFIG
    assert (equipo / ".bashrc").read_text() == BASHRC


def test_no_acepta_un_modelo_que_la_cuenta_no_ofrece(equipo):
    with pytest.raises(SystemExit):
        ct.arreglar(equipo, "gpt-6-astra")
    assert (equipo / ".codex/config.toml").read_text() == CONFIG


def test_sin_lista_de_modelos_no_adivina(equipo):
    (equipo / ".codex/models_cache.json").unlink()
    ct.arreglar(equipo)
    assert ct.modelo_elegido(equipo) == "gpt-6.1-sol"
    assert "No hay lista" in ct.problemas(equipo)[0]
