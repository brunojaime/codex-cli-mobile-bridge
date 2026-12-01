import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "flota.py"
spec = importlib.util.spec_from_file_location("flota_cli", SCRIPT)
flota = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flota)


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    for var in ("FLEET_HOSTS_FILE", "RELEVO_HOSTS_FILE"):
        monkeypatch.delenv(var, raising=False)
    path = tmp_path / "cfg" / "flota.json"
    monkeypatch.setenv("FLEET_REGISTRY", str(path))
    monkeypatch.setenv("FLEET_SELF_HOST", "mac")
    return path


def test_associate_list_and_remove(registry, capsys):
    assert flota.main(["listar"]) == 0
    assert "funciona solo" in capsys.readouterr().out
    assert flota.main(["asociar", "mac", "--tailnet-bridge", "https://mac.ts.net:8444",
                       "--app-url", "https://mac.ts.net:8444", "--hostname", "mac-mini"]) == 0
    assert flota.main(["asociar", "lenovo", "--label", "Lenovo", "--tailnet-bridge", "https://lenovo.ts.net",
                       "--preguntar", "--ssh", "u@lenovo"]) == 0
    data = json.loads(registry.read_text())
    assert registry.stat().st_mode & 0o777 == 0o600
    assert registry.parent.stat().st_mode & 0o777 == 0o700
    assert data["fleet"]["order"] == ["mac", "lenovo"] and data["fleet"]["confirm_hosts"] == ["lenovo"]
    key = data["fleet_key"]
    assert len(key) >= 32
    out = capsys.readouterr().out
    assert key not in out and flota.fingerprint(key) in out

    assert flota.main(["listar"]) == 0
    out = capsys.readouterr().out
    assert "mac" in out and "acá" in out and "pregunta antes" in out and key not in out
    assert flota.main(["listar", "--json"]) == 0
    out = capsys.readouterr().out
    assert key not in out and json.loads(out)["fleet_key_fingerprint"] == flota.fingerprint(key)

    assert flota.main(["quitar", "lenovo"]) == 0
    data = json.loads(registry.read_text())
    assert list(data["hosts"]) == ["mac"] and data["fleet"]["confirm_hosts"] == []
    assert data["fleet_key"] == key  # quitar no rota la clave sola; se avisa
    assert flota.main(["quitar", "lenovo"]) == 1


def test_key_rotation_and_import(registry, tmp_path, capsys):
    src = tmp_path / "viejo.json"
    src.write_text(json.dumps({"hosts": {"batata": {"tailnet_bridge": "http://b:8000"}},
                               "fleet": {"order": ["batata"]}}))
    assert flota.main(["importar", str(src)]) == 0
    first = json.loads(registry.read_text())["fleet_key"]
    assert flota.main(["clave", "nueva"]) == 0
    second = json.loads(registry.read_text())["fleet_key"]
    assert second != first
    capsys.readouterr()
    assert flota.main(["clave", "huella"]) == 0
    assert capsys.readouterr().out.strip() == flota.fingerprint(second)
    assert flota.main(["importar", str(src)]) == 0
    assert json.loads(registry.read_text())["fleet_key"] == second  # importar conserva la clave


def test_copy_sends_registry_over_ssh_stdin(registry, monkeypatch):
    flota.main(["asociar", "batata", "--tailnet-bridge", "http://b:8000", "--ssh", "batata@b"])
    calls = []
    monkeypatch.setattr(flota.subprocess, "run",
                        lambda cmd, **kw: calls.append((cmd, kw)) or type("R", (), {"returncode": 0})())
    assert flota.main(["copiar", "batata"]) == 0
    cmd, kw = calls[0]
    key = json.loads(registry.read_text())["fleet_key"]
    assert cmd[:1] == ["ssh"] and "batata@b" in cmd and key not in " ".join(cmd)
    assert json.loads(kw["input"])["fleet_key"] == key
    assert "chmod 600" in cmd[-1]
