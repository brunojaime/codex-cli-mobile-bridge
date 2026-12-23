from types import SimpleNamespace
import json

import httpx
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from fastapi.middleware.cors import CORSMiddleware
import pytest

from backend.app.api.work_hub import install_work_hub


def build(transport, hub_url="http://127.0.0.1:8118"):
    app = FastAPI()

    @app.post("/feedback-batches/start-session")
    async def feedback(request: Request):
        return {"local_execute": await request.json()}

    @app.get("/work")
    def work():
        return {"local": True}

    install_work_hub(
        app,
        SimpleNamespace(
            work_hub_url=hub_url,
            work_hub_environment="prod",
            bridge_environment="prod",
            api_port=8000,
        ),
        transport=transport,
    )
    app.add_middleware(CORSMiddleware, allow_origins=["https://product.example"], allow_methods=["*"], allow_headers=["*"])
    return TestClient(app)


def test_all_three_entries_use_same_hub_without_forwarding_credentials():
    requests = []

    def respond(request):
        requests.append(request)
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers
        return httpx.Response(202, json={"backlogId": "same-durable-queue"})

    client = build(httpx.MockTransport(respond))
    payload = {
        "source": "whatsapp",
        "source_key": "stable",
        "instruction": "Cambiar texto",
    }
    assert client.post(
        "/api/v1/work/backlog",
        json=payload,
        headers={"authorization": "unrelated-product-token", "origin": "https://product.example"},
    ).json()["backlogId"]
    assert json.loads(requests[0].content) == payload
    assert requests[0].url.path == "/work/backlog"
    feedback = {
        "executionMode": "backlog",
        "batchId": "stable-feedback",
        "items": [{"comment": "Mantener captura"}],
    }
    assert (
        client.post("/feedback-batches/start-session", json=feedback).status_code == 202
    )
    assert json.loads(requests[1].content) == feedback
    # El feedback directo también es del coordinador de PROD, no sólo el encolado.
    direct = {"executionMode": "execute"}
    assert (
        client.post("/feedback-batches/start-session", json=direct).status_code == 202
    )
    assert json.loads(requests[2].content) == direct
    assert len(requests) == 3
    assert client.get("/work", headers={"x-bridge-work-hop": "1"}).status_code == 503


def test_without_hub_stays_local_and_outage_returns_retryable_failure():
    def unavailable(request):
        raise httpx.ConnectError("offline", request=request)

    transport = httpx.MockTransport(unavailable)
    assert build(transport, hub_url="").get("/work").json() == {"local": True}
    response = build(transport).post(
        "/work/backlog", json={"source_key": "keep-this-key"}
    )
    assert response.status_code == 503
    assert "misma identidad" in response.json()["detail"]


def test_hub_must_be_the_prod_coordinator():
    with pytest.raises(ValueError, match="DEV work coordinator"):
        install_work_hub(
            FastAPI(),
            SimpleNamespace(
                work_hub_url="http://127.0.0.1:8118",
                work_hub_environment="dev",
                bridge_environment="prod",
                api_port=8000,
            ),
        )


def test_hub_cannot_proxy_back_to_itself():
    with pytest.raises(ValueError, match="point back to this backend"):
        install_work_hub(
            FastAPI(),
            SimpleNamespace(
                work_hub_url="http://127.0.0.1:8000",
                work_hub_environment="prod",
                bridge_environment="prod",
                api_port=8000,
            ),
        )


def test_forwarded_responses_keep_cors_for_feedback_consumers():
    client = build(httpx.MockTransport(lambda _: httpx.Response(202, json={'backlogId':'one'})))
    response = client.post('/feedback-batches/start-session',json={'executionMode':'backlog'},headers={'origin':'https://product.example'})
    assert response.headers['access-control-allow-origin'] == 'https://product.example'


@pytest.mark.parametrize("host", ["ok.test/work/x?", "ok.test/work/x#", "a@b/work?"])
def test_malformed_host_cannot_change_the_route(host):
    """GHSA-86qp-5c8j-p5mr: la ruta sale del pedido, nunca de la cabecera Host."""
    forwarded = []

    def respond(request):
        forwarded.append(request.url.path)
        return httpx.Response(200, json={"hub": True})

    client = build(httpx.MockTransport(respond))
    assert client.get("/health", headers={"host": host}).status_code == 404
    assert forwarded == []
    assert client.get("/work", headers={"host": "ok.test/health?"}).json() == {"hub": True}
    assert forwarded == ["/work"]
