import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.claude_usage_routes import router


def _client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_missing_file_is_404(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_USAGE_STATUS_PATH", str(tmp_path / "no.json"))
    assert _client().get("/usage/claude").status_code == 404


def test_returns_status(tmp_path, monkeypatch):
    path = tmp_path / "estado.json"
    path.write_text(json.dumps({"actualizado": "2026-12-19T15:42:18-03:00",
                                "barras": [{"nombre": "Semana", "porcentaje": 28}]}))
    monkeypatch.setenv("CLAUDE_USAGE_STATUS_PATH", str(path))
    r = _client().get("/usage/claude")
    assert r.status_code == 200 and r.json()["barras"][0]["porcentaje"] == 28


def test_empty_or_broken_is_503(tmp_path, monkeypatch):
    path = tmp_path / "estado.json"
    path.write_text("{")
    monkeypatch.setenv("CLAUDE_USAGE_STATUS_PATH", str(path))
    assert _client().get("/usage/claude").status_code == 503
