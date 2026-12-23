"""Ataques conocidos a la librería web: se prueban contra la versión instalada, no contra el número de versión."""
import asyncio

import pytest
from starlette.requests import Request
from starlette.routing import compile_path


def form(charset: str, body: bytes):
    raw = b'--X\r\nContent-Disposition: form-data; name="a"\r\n\r\n' + body + b"\r\n--X--\r\n"
    messages = iter([{"type": "http.request", "body": raw, "more_body": False}])

    async def receive():
        return next(messages)

    kind = f"multipart/form-data; boundary=X; charset={charset}".encode()
    scope = {"type": "http", "method": "POST", "path": "/", "headers": [(b"content-type", kind)], "query_string": b""}

    async def read():
        return (await Request(scope, receive).form())["a"]

    return asyncio.run(read())


@pytest.mark.parametrize("charset", ["punycode", "idna", "latin-1"])
def test_whoever_sends_a_form_does_not_choose_how_it_is_decoded(charset):
    """GHSA-g2cf-gvmv-xqv6: con «punycode» el costo crecía al cuadrado del tamaño y frenaba el Bridge."""
    assert form(charset, "ñandú".encode()) == "ñandú"


def test_a_route_does_not_accept_a_trailing_newline():
    """GHSA-r9ph-x68w-rx5r."""
    assert compile_path("/health")[0].match("/health")
    assert not compile_path("/health")[0].match("/health\n")
