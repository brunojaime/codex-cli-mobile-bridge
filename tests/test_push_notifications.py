import hashlib
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.push_notification_routes import install_push_notifications
from backend.app.application.services.push_notification_service import (
    PushNotificationService,
    PushError,
)
from backend.app.infrastructure.config.settings import Settings
from backend.app.infrastructure.persistence.sqlite_chat_repository import (
    SqliteChatRepository,
)
from backend.app.domain.entities.chat_session import ChatSession


@pytest.fixture
def service(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    database = tmp_path / "chat.sqlite"
    repo = SqliteChatRepository(
        database_path=str(database), projects_root=str(tmp_path)
    )
    repo.save_session(
        ChatSession(
            id="chat-a",
            title="Chat A",
            workspace_path=str(workspace),
            workspace_name="Project A",
        )
    )
    settings = Settings(
        _env_file=None,
        chat_store_path=str(database),
        projects_root=str(tmp_path),
        pipeline_quality_enabled=False,
    )
    return PushNotificationService(settings)


def device(service, verified=True):
    credential = "a" * 43
    stamp = int(time.time() * 1000)
    with service.connect() as db:
        db.execute(
            "INSERT INTO bridge_push_installations VALUES(?,?,1,?,?,?)",
            (
                "phone",
                hashlib.sha256(credential.encode()).hexdigest(),
                stamp if verified else None,
                stamp,
                stamp,
            ),
        )
    return service.authenticate(credential)


def test_enrollment_only_accepts_private_tailnet_and_no_browser_origin():
    assert PushNotificationService.trusted_network("100.65.0.2")
    assert PushNotificationService.trusted_network("127.0.0.1")
    assert PushNotificationService.trusted_network("fd7a:115c:a1e0::12")
    assert not PushNotificationService.trusted_network("8.8.8.8")
    assert not PushNotificationService.trusted_network(
        "100.65.0.2", "https://evil.example"
    )


def test_revoked_devices_lose_authority_and_queued_pushes(service):
    current = device(service)
    service.revoke(current)
    with pytest.raises(PushError) as exc:
        service.authenticate("a" * 43)
    assert exc.value.status == 401


def test_project_read_does_not_read_other_installations(service):
    current = device(service)
    service.read(current, "chat-a", True)
    with service.connect() as db:
        reads = db.execute("SELECT * FROM bridge_push_reads").fetchall()
    assert len(reads) == 1
    assert reads[0]["installation_id"] == "phone"
    assert reads[0]["resource"].startswith("project:")


def test_logo_discovery_upload_and_path_escape(service, tmp_path):
    workspace = tmp_path / "project"
    (workspace / "assets/branding").mkdir(parents=True)
    original = workspace / "assets/branding/app_icon.png"
    original.write_bytes(b"\x89PNG\r\n\x1a\nexisting")
    assert service.logo("chat-a") == original
    uploaded = b"\xff\xd8\xff" + b"photo"
    service.upload_logo("chat-a", uploaded)
    assert service.logo("chat-a").read_bytes() == uploaded
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")
    with pytest.raises(PushError):
        service.set_logo("chat-a", "../outside.png")
    with pytest.raises(PushError):
        service.upload_logo("chat-a", b"<svg>not-an-image</svg>")


def test_persistent_rate_limit(service):
    for _ in range(3):
        service.limit("phone:test", 3)
    with pytest.raises(PushError) as exc:
        service.limit("phone:test", 3)
    assert exc.value.status == 429


def test_event_resolution_requires_the_installation_recipient(service):
    current = device(service)
    with pytest.raises(PushError):
        service.event(current, "not-addressed-to-this-device")


def test_public_enrollment_is_rejected_without_echoing_credentials(service):
    app = FastAPI()
    install_push_notifications(app, SimpleNamespace(settings=service.settings))
    client = TestClient(app, client=("8.8.8.8", 12345))
    response = client.post(
        "/notifications/devices",
        headers={"Authorization": "Bearer " + "a" * 43},
        json={
            "installationId": "invalid",
            "token": "private-token",
            "platform": "android",
        },
    )
    assert response.status_code == 403
    assert "private-token" not in response.text


def test_native_configuration_and_invalid_request_are_safe(service):
    app = FastAPI()
    install_push_notifications(app, SimpleNamespace(settings=service.settings))
    client = TestClient(app, client=("100.64.1.2", 12345))
    response = client.get("/notifications/config")
    assert response.status_code == 200
    assert response.json()["configured"] is False
    response = client.post(
        "/notifications/devices",
        json={"installationId": "bad", "token": "hidden", "platform": "android"},
    )
    assert response.status_code == 422
    assert "hidden" not in response.text


def test_backend_serves_notifications_only_when_opted_in(tmp_path):
    from backend.app.main import create_app

    def paths(**extra):
        app = create_app(
            Settings(
                _env_file=None,
                chat_store_backend="memory",
                audio_transcription_backend="disabled",
                projects_root=str(tmp_path),
                **extra,
            )
        )
        return set(app.openapi()["paths"])

    assert "/notifications/config" not in paths()
    mounted = paths(push_serve_in_backend=True)
    assert "/notifications/config" in mounted
    assert "/api/v1/notifications/config" in mounted


def _delegated_event(tmp_path, *, title, content, status="completed", role=None, origin_role=None, notices=None, car_jobs=None):
    import json

    from backend.app.domain.entities.chat_message import (
        ChatMessage,
        ChatMessageAuthorType,
        ChatMessageRole,
        ChatMessageStatus,
    )

    workspace = tmp_path / "patsa"
    workspace.mkdir(exist_ok=True)
    database = tmp_path / "chat.sqlite"
    state = tmp_path / "delegations.json"
    repo = SqliteChatRepository(database_path=str(database), projects_root=str(tmp_path))
    settings = Settings(
        _env_file=None,
        chat_store_path=str(database),
        projects_root=str(tmp_path),
        pipeline_quality_enabled=False,
        voice_mode_delegation_state_path=str(state),
        voice_mode_state_path=str(tmp_path / "voice.json"),
    )
    if car_jobs is not None:
        (tmp_path / "voice.json").write_text(json.dumps({"car_jobs": car_jobs}))
    service = PushNotificationService(settings)
    with service.connect():
        pass  # triggers before the message
    repo.save_session(
        ChatSession(id="child", title=title, workspace_path=str(workspace), workspace_name="patsa", origin_role=origin_role)
    )
    repo.save_message(
        ChatMessage(
            id="m1",
            session_id="child",
            role=ChatMessageRole.ASSISTANT,
            author_type=ChatMessageAuthorType.ASSISTANT,
            content=content,
            status=ChatMessageStatus(status),
            job_id="j1",
        )
    )
    if role is not None:
        state.write_text(json.dumps({"delegations": [{"id": "d1", "session_id": "child", "role": role, "project_name": "PATSA"}], "notices": notices or []}))
    current = device(service)
    now = int(time.time() * 1000)
    with service.connect() as db:
        event_id = db.execute("SELECT id FROM bridge_push_events WHERE message_id='m1'").fetchone()[0]
        db.execute(
            "INSERT INTO nienfos_push_outbox(id,app_id,environment,installation_id,fid,platform,user_id,tenant_id,session_id,event_id,title,body,path,expires_at,created_at,next_at) VALUES('o1','codex-mobile','dev','phone','f','android','u','t','phone',?,'t','b','/',?,?,?)",
            (event_id, now + 60000, now, now),
        )
    return service.event(current, event_id)


def test_delegated_event_carries_role_and_kind_for_the_listen_read_actions(tmp_path):
    event = _delegated_event(
        tmp_path,
        title="Encargo · Vendedora · armá el mensaje",
        content="Armé el borrador.\nDECISIÓN: ¿Se lo mando a los tres prospectos?",
        role="vendedora",
    )
    assert event["delegated"] is True
    assert event["notice_kind"] == "decision"
    assert event["role_id"] == "vendedora"
    assert event["title"] == "Vendedora · PATSA necesita tu decisión"
    assert event["role_label"] == "Vendedora"


def test_delegated_event_without_board_falls_back_to_the_encargado(tmp_path):
    event = _delegated_event(
        tmp_path,
        title="Encargo · algo",
        content="PARA BRUNO: Quedó en dev.",
    )
    assert event["delegated"] is True and event["notice_kind"] == "finished"
    assert event["role_id"] == "encargado"
    assert event["title"].startswith("Encargado · ")


def test_delegated_event_by_origin_metadata_without_prefix(tmp_path):
    event = _delegated_event(
        tmp_path,
        title="Login en azul",
        content="PARA BRUNO: Quedó en dev.\nEJECUCIÓN: TERMINADA",
        origin_role="tesorero",
    )
    assert event["delegated"] is True and event["role_id"] == "tesorero"
    assert event["title"] == "Tesorero · Terminó lo de PATSA"


def test_ordinary_chat_event_has_no_delegated_actions(tmp_path):
    event = _delegated_event(tmp_path, title="Chat normal", content="hola")
    assert "delegated" not in event and "role_id" not in event


def test_old_execution_chats_get_clean_title_and_origin(tmp_path):
    import sqlite3

    from backend.app.infrastructure.persistence.sqlite_chat_repository import SqliteChatRepository

    database = tmp_path / "old.sqlite"
    SqliteChatRepository(database_path=str(database), projects_root=str(tmp_path))
    with sqlite3.connect(database) as db:
        # Base de antes del cambio: sin columna origin_role.
        db.execute("ALTER TABLE sessions DROP COLUMN origin_role")
        for sid, title in (
            ("a", "Encargo · Ingeniera · Pedido de Bruno (por voz): subir la app…"),
            ("b", "Encargo · cambiar el login"),
            ("c", "Chat de Bruno"),
        ):
            db.execute(
                "INSERT INTO sessions(id,title,workspace_path,workspace_name,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (sid, title, str(tmp_path), "p", "2026-12-20T00:00:00+00:00", "2026-12-20T00:00:00+00:00"),
            )
    repo = SqliteChatRepository(database_path=str(database), projects_root=str(tmp_path))
    got = {s.id: (s.title, s.origin_role) for s in repo.list_sessions()}
    assert got == {
        "a": ("Subir la app…", "ingeniera"),
        "b": ("Cambiar el login", "encargado"),
        "c": ("Chat de Bruno", None),
    }
    cards = {c["id"]: c["origin_role"] for c in repo.list_session_cards(limit=10)}
    assert cards == {"a": "ingeniera", "b": "encargado", "c": None}


def test_delegated_event_names_the_pending_result_for_car_replies(tmp_path):
    event = _delegated_event(
        tmp_path,
        title="Encargo · Ingeniera · Android Auto",
        content="PARA BRUNO: Quedó en prueba interna.",
        role="ingeniera",
        notices=[
            {"id": "old", "session_id": "child", "seen_at": "2026-12-20T10:00:00"},
            {"id": "r2", "session_id": "child"},
            {"id": "other", "session_id": "otro"},
        ],
    )
    assert event["result_id"] == "r2"


ASKED = {"id": "r1", "session_id": "child", "kind": "finished", "title": "Botón de pago más grande", "created_at": "2026-12-24T10:20:00+00:00"}


def test_what_he_asked_for_is_named_and_two_go_together(tmp_path):
    one = lambda notices, **more: _delegated_event(  # noqa: E731
        tmp_path / str(len(notices)), title="Encargo · x", content="PARA BRUNO: Quedó en prueba.\nEJECUCIÓN: TERMINADA", role="encargado", notices=notices, **more)
    for n in (1, 2, 3):
        (tmp_path / str(n)).mkdir()
    event = one([ASKED])
    assert event["title"] == "Encargado · Lo que pediste terminó" and event["body"] == "Botón de pago más grande. Quedó en prueba."
    near = ASKED | {"id": "r0", "session_id": "otro", "title": "Fotos del menú", "created_at": "2026-12-24T10:12:00+00:00"}
    event = one([near, ASKED])
    assert event["title"] == "Tengo novedades de lo que me pediste" and event["result_id"] == "resumen"
    assert event["body"] == "Botón de pago más grande; Fotos del menú."
    # Lo automático, lo ya contado y lo de hace rato no se suman.
    event = one([near | {"automatic": True}, near | {"id": "r9", "told_at": "x"}, ASKED])
    assert event["result_id"] == "r1"


def test_what_ran_alone_never_rings(tmp_path):
    from backend.app.application.services import push_notification_service as push

    original, push.delegation_meta_for_session = push.delegation_meta_for_session, lambda *_: {"role_id": "ingeniera", "automatic": True}
    try:
        with pytest.raises(PushError, match="se cuenta en el resumen"):
            _delegated_event(tmp_path, title="Encargo · x", content="DECISIÓN: ¿Sigo?", role="ingeniera")
    finally:
        push.delegation_meta_for_session = original


def test_reply_asked_from_the_car_comes_back_as_a_message_from_the_role(tmp_path):
    event = _delegated_event(
        tmp_path,
        title="Voz · Ingeniera",
        content="**Sí**, ya quedó en prueba interna. Te llega el enlace por correo.",
        car_jobs=[{"job_id": "j1", "role_id": "ingeniera"}],
    )
    assert event["car_message"] is True
    assert event["role_id"] == "ingeniera"
    assert event["title"] == "Ingeniera"
    assert event["body"] == "Sí, ya quedó en prueba interna. Te llega el enlace por correo."
    assert "delegated" not in event


def test_ordinary_reply_is_not_a_car_message(tmp_path):
    event = _delegated_event(
        tmp_path, title="Voz · Ingeniera", content="hola",
        car_jobs=[{"job_id": "otro", "role_id": "ingeniera"}],
    )
    assert "car_message" not in event


def test_novelty_event_opens_the_pending_news_and_expires_when_seen(service, tmp_path):
    import json

    state = tmp_path / "delegations.json"
    service.settings.voice_mode_delegation_state_path = str(state)
    notice = {"id": "n1", "kind": "novedad", "role_id": "tesorero", "project_name": "Novedades",
              "summary": "Entró un cobro", "content": "- detalle", "seen_at": None}
    state.write_text(json.dumps({"delegations": [], "notices": [notice]}))
    current, now = device(service), int(time.time() * 1000)
    with service.connect() as db:
        db.execute("INSERT INTO bridge_push_events(id,event_key,session_id,message_id,job_id,kind,created_at) VALUES('e1','novelty:n1','chat-a','n1','n1','novelty',?)", (now,))
        db.execute(
            "INSERT INTO nienfos_push_outbox(id,app_id,environment,installation_id,fid,platform,user_id,tenant_id,session_id,event_id,title,body,path,expires_at,created_at,next_at) VALUES('o1','codex-mobile','dev','phone','f','android','u','t','phone','e1','t','b','/',?,?,?)",
            (now + 60000, now, now),
        )
    event = service.event(current, "e1")
    assert event["title"] == "Tesorero · Novedades" and event["body"] == "Entró un cobro"
    assert event["delegated"] and event["result_id"] == "n1" and event["session_id"] == "chat-a"
    assert all(event[k] for k in ("job_id", "message_id", "workspace_path"))  # La app los exige.
    # Juntarse con otro aviso no lo cancela ni le cambia el texto; lo urgente lo dice.
    state.write_text(json.dumps({"delegations": [], "notices": [notice | {
        "id": "n2", "joined": ["n1"], "summary": "Otra cosa", "pushes": {"n1": {"summary": "Se cayó algo", "urgent": True, "drafts": 0}}}]}))
    event = service.event(current, "e1")
    assert (event["title"], event["body"], event["result_id"]) == ("Tesorero · Urgente", "Se cayó algo", "n2")
    state.write_text(json.dumps({"delegations": [], "notices": [notice | {"seen_at": "2026-12-22"}]}))
    with pytest.raises(PushError):
        service.event(current, "e1")
