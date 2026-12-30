"""Quién puede entregar el radar por la red privada."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.app.api import routes


@pytest.mark.parametrize("host,forwarded,ok", [("127.0.0.1", None, True), ("100.2.2.2", None, True), ("100.3.3.3", None, False), ("127.0.0.1", "100.2.2.2", False), ("100.2.2.2", "100.2.2.2", False)])
def test_the_door(monkeypatch, host, forwarded, ok):
    monkeypatch.setattr(routes, "_budget", lambda _c: SimpleNamespace(runs_from=lambda source, ip: (source, ip) == ("radar", "100.2.2.2")))
    request = SimpleNamespace(client=SimpleNamespace(host=host), headers={"x-forwarded-for": forwarded} if forwarded else {})
    if ok:
        return routes._radar_worker(request, None)
    with pytest.raises(HTTPException) as no:
        routes._radar_worker(request, None)
    assert no.value.status_code == 403
