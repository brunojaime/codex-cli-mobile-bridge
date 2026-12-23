import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.whatsapp_usage_routes import router
from backend.app.main import create_app


@pytest.fixture
def read(tmp_path, monkeypatch):
    path = tmp_path / "uso.json"
    monkeypatch.setenv("WHATSAPP_USAGE_STATUS_PATH", str(path))
    app = FastAPI()
    app.include_router(router)

    def _read(text=None):
        if text is not None:
            path.write_text(text, encoding="utf-8")
        return TestClient(app).get("/usage/whatsapp")

    return _read


def test_missing_file_is_404(read):
    assert read().status_code == 404


def test_returns_the_file_as_is_even_when_the_last_read_failed(read):
    data = {"actualizado": "2026-12-23T23:00:00.000Z", "error": "No hubo respuesta", "numeros": [
        {"nombre": "Nienfos", "meses": [{"mes": "2026-12", "gratis": 1, "cobrados": 1}]}]}
    r = read(json.dumps(data))
    assert r.status_code == 200 and r.json() == data


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"numeros": 0}'])
def test_broken_is_503_and_never_a_zero(read, text):
    assert read(text).status_code == 503


def test_the_app_registers_it_in_both_prefixes():
    assert {"/usage/whatsapp", "/api/v1/usage/whatsapp"} <= set(create_app().openapi()["paths"])
