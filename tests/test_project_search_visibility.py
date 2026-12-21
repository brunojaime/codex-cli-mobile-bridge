"""Forgiving project/chat search and hidden technical working copies."""

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.session_list_routes import build_session_list_router
from backend.app.domain.entities.chat_session import ChatSession
from backend.app.domain.text_search import matches_search, search_key, search_terms
from backend.app.domain.workspace_visibility import is_working_copy, selectable_workspaces
from backend.app.infrastructure.persistence.in_memory_chat_repository import InMemoryChatRepository
from backend.app.infrastructure.persistence.sqlite_chat_repository import SqliteChatRepository

DATE = datetime(2026, 12, 14, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "query",
    ["gestion", "gestión", "GESTIÓN", "nienfos gestión", "Gestion Nienfos",
     "nienfos-gestion", "nienfos_gestion", "nienfosgestion", "  nienfos   gestion  ", ""],
)
def test_matches_nienfos_gestion(query):
    assert matches_search(query, "nienfos-gestion")


@pytest.mark.parametrize("query", ["gestiones", "nienfos rd", "patsa"])
def test_rejects_unrelated(query):
    assert not matches_search(query, "nienfos-gestion")


def test_helpers_fold_and_split():
    assert search_key("Peluquerías-Ñandú_2") == "peluqueriasnandu2"
    assert search_terms(" Ñandú--gestión ") == ["nandu", "gestion"]


def test_working_copies_hidden_unless_requested(monkeypatch):
    monkeypatch.delenv("BRIDGE_WORKING_COPY_PREFIXES", raising=False)

    class W:
        def __init__(self, name):
            self.name, self.path = name, f"/p/{name}"

    items = [W(n) for n in ("nienfos-gestion", "work-peluquerias-sdk-latest",
                            "nienfos-operator-506be7673d20", "workshop", "peluquerias")]
    assert [w.name for w in selectable_workspaces(items)] == ["nienfos-gestion", "workshop", "peluquerias"]
    assert len(selectable_workspaces(items, include_copies=True)) == 5
    assert is_working_copy("Work-thecompany-revision")
    monkeypatch.setenv("BRIDGE_WORKING_COPY_PREFIXES", "tmp-")
    assert not is_working_copy("work-x") and is_working_copy("tmp-x")


@pytest.fixture(params=["sqlite", "memory"])
def repository(request, tmp_path):
    if request.param == "sqlite":
        return SqliteChatRepository(database_path=str(tmp_path / "h.db"), projects_root=str(tmp_path))
    return InMemoryChatRepository(projects_root=str(tmp_path))


def test_session_search_is_forgiving(repository):
    for i, (title, ws) in enumerate([("Mapa locales", "nienfos-gestion"),
                                     ("Logo", "peluquerias"),
                                     ("Diseño gestión", "patsa")]):
        repository.save_session(ChatSession(
            id=f"s{i}", title=title, workspace_path=f"/p/{ws}", workspace_name=ws,
            created_at=DATE, updated_at=DATE))
    app = FastAPI()
    app.include_router(build_session_list_router(lambda: repository))
    c = TestClient(app)

    def ids(q):
        return sorted(x["id"] for x in c.get("/sessions/page", params={"search": q}).json()["items"])

    assert ids("nienfos gestión") == ["s0"]
    assert ids("GESTION") == ["s0", "s2"]
    assert ids("diseno") == ["s2"]
    assert ids("peluquerías logo") == ["s1"]
    assert ids("nada") == []


def test_workspaces_endpoint_hides_copies(tmp_path, monkeypatch):
    monkeypatch.delenv("BRIDGE_WORKING_COPY_PREFIXES", raising=False)
    for name in ("nienfos-gestion", "work-peluquerias-sdk-latest", "nienfos-operator-abc", ".hidden"):
        (tmp_path / name).mkdir()
    repo = SqliteChatRepository(database_path=str(tmp_path / "h.db"), projects_root=str(tmp_path))
    from backend.app.api import routes

    class Service:
        def list_workspaces(self):
            return repo.list_workspaces()

    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_message_service] = lambda: Service()
    c = TestClient(app)
    assert [w["name"] for w in c.get("/workspaces").json()] == ["nienfos-gestion"]
    names = [w["name"] for w in c.get("/workspaces?include_copies=true").json()]
    assert names == ["nienfos-gestion", "nienfos-operator-abc", "work-peluquerias-sdk-latest"]
    # Validation paths still see every real folder.
    assert len(repo.list_workspaces()) == 3
