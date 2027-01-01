"""Lo que pide Bruno queda con quien se lo pidió; lo que sale solo se reparte por tema (docs/duenos.md)."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from backend.app.application.services.voice_delegation_service import passes_to
from backend.app.application.services.voice_mode_service import detect_named_role
from backend.app.domain.topic_owner import Owners
from backend.app.novelties.desk import NoveltyDesk
from backend.app.novelties.model import MISSING
from tests.test_budget import Desk
from tests.test_fixes import Shop
from tests.test_novelties_adapters import NOW
from tests.test_voice_delegation import WORKSPACES, _launch, _setup

LISTED = {
    "clientes": {"RD Gestión": ["rd"], "Sureste Automotores": ["sureste"], "SEA": [], "Leif": []},
    "enlatados": {"Polo Barber": ["polo", "peluquerias"], "Peloteo": [], "Orilla": ["enlatado-balnearios"], "Vendelo": []},
    "plataforma": ["prueba-fabrica"],
}
OWNERS = Owners(lambda: LISTED, lambda: WORKSPACES)
CLOSED = "Listo.\nPARA BRUNO: quedó.\nEJECUCIÓN: TERMINADA"


@pytest.fixture
def team(tmp_path):
    clock = [NOW]
    voice, delegation, bridge = _setup(tmp_path, clock, owners=Owners(lambda: LISTED))
    return voice, delegation, bridge, clock


# -- la regla -------------------------------------------------------------------------------------

@pytest.mark.parametrize("kw,owner", [
    ({"folder": "rd-gestion-hse", "text": "Arreglar el audio"}, "encargado"),
    ({"folder": "polo-barber"}, "encargado"),
    ({"folder": "nienfos-platform", "text": "OBJETIVO (orden explícita de Bruno, 23/12): que Sureste Automotores use Google Calendar."}, "encargado"),
    ({"folder": "nienfos-platform", "text": "OBJETIVO: Arreglar la reserva de Peloteo"}, "encargado"),
    ({"folder": "nienfos-platform", "app": "peluquerias-dev"}, "encargado"),
    ({"folder": "nienfos-platform", "app": "sureste.nienfos.com"}, "encargado"),
    ({"folder": "nienfos-platform", "app": "enlatado-gimnasios"}, "encargado"),
    ({"folder": "nienfos-platform", "text": "En Sureste, usar la versión nueva del SDK"}, "encargado"),
    ({"folder": "nienfos-platform", "text": "OBJETIVO (orden de Bruno). Terminar la conexión de Sureste con su calendario."}, "encargado"),
    ({"folder": "nienfos-platform", "text": "sea (dev): 3 errores"}, "encargado"),
    ({"folder": "nienfos-platform", "app": "plataforma", "text": "Avisos de Sureste"}, "ingeniera"),
    ({"folder": "nienfos-platform", "text": "Sumar el medidor al SDK"}, "ingeniera"),
    ({"folder": "nienfos-platform", "text": "En el Equipo del Bridge, que el dueño lo decida el proyecto. Hoy lo de RD y Sureste lo cuenta otra."}, "ingeniera"),
    ({"folder": "nienfos-platform", "app": "prueba-fabrica"}, "ingeniera"),
])
def test_the_project_decides_whoever_asks(kw, owner):
    assert OWNERS.owner("ingeniera", **kw) == OWNERS.owner("encargado", **kw) == owner


@pytest.mark.parametrize("text", [
    "Ordenar los turnos de la semana", "", "Que o sea más rápido el listado", "Dejar la orilla del cartel más fina", "Pasar Sureste a lo último del SDK",
    "La minuta para el cliente: es para Sureste ahora y para todas las grabaciones futuras",
])
def test_what_is_not_clear_stays_with_who_asked(text):
    for role in ("ingeniera", "encargado"):
        assert OWNERS.owner(role, folder="nienfos-platform", text=text) == role


@pytest.mark.parametrize("role", ["vendedora", "tesorero"])
def test_sales_and_money_do_not_change(role):
    assert OWNERS.owner(role, folder="patsa", app="Bridge", text="Arreglar el SDK") == role
    assert OWNERS.of_news(role, app="sureste", title="Polo") == role


def test_a_broken_list_never_breaks_the_rule():
    for broken in ({}, {"clientes": None, "enlatados": ["x"], "plataforma": 3}, {"clientes": {"Leif": None}}):
        assert Owners(lambda b=broken: b, lambda: WORKSPACES).owner("ingeniera", folder="patsa") == "encargado"


def test_words_of_other_people_never_hand_news_to_the_engineer():
    assert OWNERS.of_news("encargado", title="Correo: «se rompió el SDK y el Bridge»") == "encargado"
    assert OWNERS.of_news("ingeniera", title="Error nuevo en Leif") == "encargado"
    assert OWNERS.of_news("encargado", app="conectores") == "ingeniera"


# -- ejecuciones ----------------------------------------------------------------------------------

def _asks(voice, bridge, role, project, brief, app=None):
    """Bruno charla con ``role``, le da la orden y ese rol lanza."""
    for said in (f"{role}, eso lo quiero con letra grande", f"{role}, dale, mandalo a ejecutar"):
        bridge.finish(voice.submit_text(said).session_id, "Perfecto.")
    return voice.launch_execution(role_id=role.lower(), project=project, brief=brief, app=app)


@pytest.mark.parametrize("role,project,brief,app", [
    ("Encargado", "nienfos-platform", "Publicar el posteo de cierre de año", "plataforma"),
    ("Encargado", "nienfos-platform", "Que el Bridge avise antes de reiniciar", None),
    ("Ingeniera", "rd-gestion-hse", "Arreglar el audio del informe", None),
    ("Ingeniera", "nienfos-platform", "OBJETIVO: conectar el calendario de Sureste Automotores", "Sureste"),
    ("Tesorero", "nienfos-platform", "Sumar los retiros de los socios a la caja", "plataforma"),
    ("Tesorero", "sureste", "Cargar la primera cuota", None),
    ("Vendedora", "polo-barber", "Preparar la demo para mostrar", "Polo"),
])
def test_what_bruno_asks_stays_with_who_he_asked(tmp_path, team, role, project, brief, app):
    voice, delegation, bridge, clock = team
    out, mine = _asks(voice, bridge, role, project, brief, app), role.lower()
    assert out["role"] == mine and "Te aviso" in out["speech"]
    item = delegation.get(out["execution_id"])
    assert (item["role"], item["asked_by"]) == (mine, None) and bridge.sessions[out["session_id"]].origin_role == mine
    assert not voice._load_state().get("handed")  # A nadie más le queda una nota de esto.

    # Avance, pregunta y resultado: siempre él. Un reinicio en el medio no lo mueve.
    pending = lambda: {r: n for r, n in delegation.pending_by_role().items() if n}  # noqa: E731
    assert brief in delegation.board_context(mine)
    for end in ("DECISIÓN: ¿Lo dejo así?", CLOSED):
        assert delegation.settle_owners() == []
        bridge.finish(out["session_id"], end)
        delegation.refresh()
        assert pending() == {mine: 1}
        [result] = delegation.results(role_id=mine)
        assert voice.open_result(result["id"]).role.id == mine
        bridge.finish(bridge.submitted[-1]["session_id"], "Eso.")
        if end != CLOSED:
            delegation.forward(out["execution_id"], "Sí, dejalo así", by_role=mine)


def test_without_an_order_nothing_is_launched_whoever_owns_it(team):
    voice, delegation, bridge, _ = team
    turn = voice.submit_text("Ingeniera, ¿cómo viene lo de Sureste?")
    bridge.finish(turn.session_id, "Bien.")
    for role in ("ingeniera", "encargado"):  # El Encargado ni siquiera tiene charla: tampoco pasa.
        with pytest.raises(PermissionError):
            voice.launch_execution(role_id=role, project="sureste", brief="Cambiar la portada del sitio")
    assert delegation.board() == []


def test_the_board_of_each_role_has_only_its_own(team):
    voice, delegation, bridge, _ = team
    _launch(voice, bridge, "sureste", "Subir la portada nueva", role="Encargado")
    _launch(voice, bridge, "nienfos-platform", "Sumar el medidor al SDK", role="Ingeniera")
    mine, theirs = delegation.board_context("ingeniera"), delegation.board_context("encargado")
    assert "Sumar el medidor" in mine and "Subir la portada" not in mine and mine.count("\nDe otros roles") + mine.startswith("De otros") == 1
    assert "Subir la portada" in theirs and "Sumar el medidor" not in theirs


# -- «pasáselo a…» ---------------------------------------------------------------------------------

@pytest.mark.parametrize("said,to", [
    ("Pasáselo al Tesorero", "tesorero"), ("pasale lo del posteo al Encargado", "encargado"), ("Dale, pasáselo a la Ingeniera y que lo mande", "ingeniera"),
    ("Que lo siga la Vendedora", "vendedora"), ("que la Ingeniera se ocupe", "ingeniera"), ("mandáselo a la ingeniera", "ingeniera"), ("Dáselo al tesorero", "tesorero"),
    ("sí, pasáselo", ""), ("mandalo a ejecutar", None), ("¿Se lo pasás a la Ingeniera?", None), ("no se lo pases a la Ingeniera", None),
    ("¿qué le pasa a la Ingeniera?", None), ("la Ingeniera me comentó de esto", None), ("pasalo a QA", None), ("", None),
])
def test_only_these_words_pass_something(said, to):
    assert passes_to(said) == to


def test_naming_who_gets_it_is_not_talking_to_them():
    assert detect_named_role("Pasáselo al Tesorero")[0] is None and detect_named_role("Tesorero, pasáselo a la Ingeniera")[0].id == "tesorero"
    assert detect_named_role("Che, Tesorero, ¿cuánto hay?")[0].id == "tesorero"


@pytest.mark.parametrize("when", ["corre", "pregunta", "terminó"])
def test_passing_an_execution_takes_its_question_and_result_and_lasts(team, when):
    voice, delegation, bridge, clock = team
    bridge.set_session_origin_role = lambda session_id, role: setattr(bridge.sessions[session_id], "origin_role", role)
    out = _asks(voice, bridge, "Encargado", "nienfos-platform", "Publicar el posteo de cierre de año", "plataforma")
    id = out["execution_id"]
    if when != "corre":
        bridge.finish(out["session_id"], "DECISIÓN: ¿Lo publico?" if when == "pregunta" else CLOSED)
        delegation.refresh()
    notices = delegation.results()
    with pytest.raises(PermissionError):  # Bruno no lo dijo.
        voice.hand_over(role_id="encargado", to="ingeniera", execution=id)
    turn = voice.submit_text("Pasáselo a la Ingeniera", forced_role_id="encargado")
    assert turn.role.id == "encargado"
    bridge.finish(turn.session_id, "Se lo paso.")
    with pytest.raises(PermissionError):  # Ni a otro que el que nombró.
        voice.hand_over(role_id="encargado", to="tesorero", execution=id)
    sent = len(bridge.submitted)
    assert voice.hand_over(role_id="encargado", to="ingeniera", execution=id)["speech"] == "Listo, se lo pasé a la Ingeniera: lo sigue y te lo cuenta ella."
    assert (delegation.get(id)["role"], delegation.get(id)["asked_by"]) == ("ingeniera", "encargado") and bridge.sessions[out["session_id"]].origin_role == "ingeniera"
    assert delegation.settle_owners() == [] and delegation.get(id)["role"] == "ingeniera"  # Un reinicio no lo devuelve.
    strip = lambda rows: [{k: v for k, v in n.items() if k != "role_id"} for n in rows]  # noqa: E731
    assert strip(delegation.results()) == strip(notices) and len(bridge.submitted) == sent  # Lo mismo, a nombre de otra: ni avisos ni mensajes nuevos.
    if when == "corre":
        bridge.finish(out["session_id"], CLOSED)
        delegation.refresh()
    assert {r: n for r, n in delegation.pending_by_role().items() if n} == {"ingeniera": 1}
    voice.submit_text("Ingeniera, ¿cómo viene?")
    assert "Bruno dijo que esto lo sigas vos" in bridge.submitted[-1]["exec"]


def test_automatic_work_he_passed_does_not_come_back_by_topic(team):
    voice, delegation, bridge, _ = team
    id = delegation.launch("sureste", "Revisar la portada del sitio", role="ingeniera", automatic="Portada de Sureste").delegation_id
    assert delegation.get(id)["role"] == "encargado"
    delegation.pass_to(id, "vendedora")
    assert delegation.settle_owners() == [] and delegation.get(id)["role"] == "vendedora"


def test_a_passed_talk_is_not_an_order(team):
    voice, delegation, bridge, clock = team
    for said in ("Ingeniera, en Leif quiero que el alumno vea su deuda", "Ingeniera, pasáselo al Encargado"):
        bridge.finish(voice.submit_text(said).session_id, "Se lo paso al Encargado.")
    before = len(bridge.submitted)
    out = voice.hand_over(role_id="ingeniera", app="Leif", text="Que el alumno vea su deuda en la pantalla de inicio")  # Sin «to»: lo dijo Bruno.
    assert out["role"] == "encargado" and len(bridge.submitted) == before and delegation.board() == []  # No lanzó nada.
    clock[0] += timedelta(minutes=11)
    assert delegation.next_notice(role_id="ingeniera") is None and delegation.next_notice(role_id="encargado")["role_id"] == "encargado"
    [notice] = delegation.results(role_id="encargado")
    assert notice["kind"] == "novedad" and "Leif" in notice["speech"]
    opened = voice.open_result(notice["id"])
    told = bridge.submitted[-1]["exec"]
    assert opened.role.id == "encargado" and "quiero que el alumno vea su deuda" in told and "no es una orden" in told and "le dijo a la Ingeniera" in told
    bridge.finish(opened.session_id, "Haría esto.")
    with pytest.raises(PermissionError):  # Abrir el tema tampoco autoriza a lanzarlo.
        voice.launch_execution(role_id="encargado", project="nienfos-platform", app="Leif", brief="Mostrar la deuda del alumno")
    assert delegation.pending_by_role()["encargado"] == 0


def test_nothing_is_passed_because_of_its_topic(team):
    voice, delegation, bridge, _ = team
    with pytest.raises(ValueError):
        voice.hand_over(role_id="ingeniera", to="encargado", project="sureste", text="Cambiar la portada del sitio")  # Sin charla.
    bridge.finish(voice.submit_text("Ingeniera, en Sureste cambiá la portada").session_id, "Sí.")
    with pytest.raises(PermissionError):
        voice.hand_over(role_id="ingeniera", to="encargado", project="sureste", text="Cambiar la portada del sitio")
    assert delegation.results() == []


def test_the_same_topic_passed_twice_is_one_pending(team):
    voice, delegation, bridge, _ = team
    bridge.finish(voice.submit_text("Ingeniera, pasáselo al Encargado").session_id, "Va.")
    for text in ("Falta el botón de llamar", "Falta el botón de llamar, y en verde"):
        voice.hand_over(role_id="ingeniera", to="encargado", project="sureste", text=text)
    assert [n["request"] for n in delegation.results(role_id="encargado")] == ["Falta el botón de llamar, y en verde"]


def test_an_order_to_one_role_does_not_approve_what_another_one_asks(team):
    voice, delegation, bridge, _ = team
    out = _asks(voice, bridge, "Encargado", "nienfos-platform", "Publicar el posteo de cierre de año", "plataforma")
    bridge.finish(out["session_id"], "DECISIÓN: ¿Lo publico?")
    delegation.refresh()
    bridge.finish(voice.submit_text("Ingeniera, sí").session_id, "¿A qué?")
    with pytest.raises(PermissionError):
        voice.message_execution(out["execution_id"], "Bruno dijo que sí", role_id="ingeniera")
    assert delegation.get(out["execution_id"])["status"] == "esperando_decision"


# -- lo que ya se había movido ---------------------------------------------------------------------

def _moved_board(tmp_path, delegation, bridge):
    """El tablero como lo dejaba la regla del 24/12: lo pedido, a nombre del dueño del tema."""
    ids = {}
    for name, role, project, brief, moved in (
            ("posteo", "encargado", "nienfos-platform", "Publicar el posteo de cierre de año", "ingeniera"), ("corre", "ingeniera", "rd-gestion-hse", "Arreglar el audio", "encargado"),
            ("visto", "ingeniera", "polo-barber", "Cambiar el color", "encargado"), ("suyo", "tesorero", "patsa", "Cargar la cuota", "tesorero")):
        ids[name] = (delegation.launch(project, brief, role=role), moved)
    solo = delegation.launch("sureste", "Revisar la portada del sitio", role="ingeniera", automatic="Portada de Sureste")
    bridge.finish(ids["posteo"][0].session_id, "DECISIÓN: ¿Lo publico?")
    bridge.finish(ids["visto"][0].session_id, CLOSED)
    delegation.refresh()
    path = tmp_path / "delegations.json"
    data = json.loads(path.read_text())
    roles = {out.delegation_id: moved for out, moved in ids.values()}
    for record in data["delegations"]:
        if (role := roles.get(record["id"])) and role != record["role"]:
            record.update(asked_by=record["role"], role=role)
    for notice in data["notices"]:
        notice.update(role_id=roles[notice["delegation_id"]], announced_at="2026-12-31T10:00:00+00:00", told_at="2026-12-31T10:00:00+00:00")
        if notice["delegation_id"] == ids["visto"][0].delegation_id:
            notice["seen_at"] = "2026-12-31T10:00:00+00:00"
    question = next(n["id"] for n in data["notices"] if n["delegation_id"] == ids["posteo"][0].delegation_id)
    data["briefing"] = {"id": "resumen-1", "mark": "", "made_at": "2026-12-31T10:00:00+00:00", "teller": "ingeniera", "opened_at": "2026-12-31T10:00:00+00:00", "still": [], "queue": [f"r:{question}"],
                        "segments": [{"kind": "decidir", "name": "Posteo", "text": "Publicar.", "refs": [f"r:{question}"], "lead": f"r:{question}", "role": "ingeniera", "asked": True, "told_at": "2026-12-31T10:00:00+00:00"}],
                        "front": {"ref": f"r:{question}", "refs": [f"r:{question}"], "delegation_id": ids["posteo"][0].delegation_id, "role": "ingeniera", "at": NOW.isoformat()}}
    path.write_text(json.dumps(data))
    return {k: v[0].delegation_id for k, v in ids.items()} | {"solo": solo.delegation_id}


def test_what_was_moved_goes_back_without_stopping_or_telling_twice(tmp_path, team):
    voice, delegation, bridge, _ = team
    ids = _moved_board(tmp_path, delegation, bridge)
    sent, before = len(bridge.submitted), json.loads((tmp_path / "delegations.json").read_text())
    moved = delegation.settle_owners()
    assert {m["id"]: (m["from"], m["to"]) for m in moved} == {ids["posteo"]: ("ingeniera", "encargado"), ids["corre"]: ("encargado", "ingeniera"), ids["visto"]: ("encargado", "ingeniera")}
    board = {i["id"]: i for i in delegation.board()}
    assert {n: board[i]["role"] for n, i in ids.items()} == {"posteo": "encargado", "corre": "ingeniera", "visto": "ingeniera", "suyo": "tesorero", "solo": "encargado"}
    # La pregunta sigue esperando, ahora con el Encargado. Ni un mensaje, ni un aviso nuevo, ni se vuelve a anunciar.
    assert delegation.pending_by_role() == {"encargado": 1, "vendedora": 0, "tesorero": 0, "ingeniera": 0} and board[ids["posteo"]]["question"] == "¿Lo publico?"
    after = json.loads((tmp_path / "delegations.json").read_text())
    assert len(bridge.submitted) == sent
    strip = lambda rows, *keys: [{k: v for k, v in r.items() if k not in keys} for r in rows]  # noqa: E731
    assert strip(after["notices"], "role_id") == strip(before["notices"], "role_id")
    assert strip(after["delegations"], "role", "asked_by") == strip(before["delegations"], "role", "asked_by")
    assert (after["briefing"]["front"]["role"], after["briefing"]["segments"][0]["role"]) == ("encargado", "encargado")
    assert delegation.settle_owners() == []  # Otro arranque no hace nada.
    # La respuesta de Bruno al Encargado llega a la ejecución, y el resultado se lo cuenta él, una sola vez.
    bridge.finish(voice.submit_text("Encargado, sí, publicalo").session_id, "Lo mando.")
    voice.message_execution(ids["posteo"], "Bruno dijo que sí", role_id="encargado")
    bridge.finish(board[ids["posteo"]]["session_id"], CLOSED)
    delegation.refresh(), delegation.refresh()
    assert [n["delegation_id"] for n in delegation.results(role_id="encargado")].count(ids["posteo"]) == 1 and delegation.results(role_id="ingeniera") == []


# -- lo que se habló con cada uno ------------------------------------------------------------------

def test_what_the_topics_took_from_a_talk_goes_back_once(team):
    voice, *_ = team
    note = lambda who, body: f"Te pasó {who} (de su charla con Bruno, 31/12):\n{body}"  # noqa: E731
    split, told = note("la Ingeniera", "Tres versiones de pantallas, para que elija."), note("la Ingeniera", "Algo viejo, ya contado.")
    launched = note("el Encargado", "Bruno le pidió esto y ya se lanzó (ejecución abc123); el resultado te llega a vos: Publicar el posteo")
    case = note("el Encargado", "El Bridge le mostró a Bruno el caso 7 de un grupo de cliente.")
    state = voice._load_state()
    state["carry"] = {"encargado": f"PATSA quedó en dev.\n\n{split}", "ingeniera": f"El radar corre a las 3.\n\n{launched}"}
    state["handed"] = {"encargado": [{"at": NOW.isoformat(), "text": split, "told": None}, {"at": NOW.isoformat(), "text": told, "told": "s1"}],
                       "ingeniera": [{"at": NOW.isoformat(), "text": launched, "told": None}, {"at": NOW.isoformat(), "text": case, "told": None}]}
    state["carry_split"] = {}
    voice._save_state(state)
    assert voice.settle_talks([{"id": "abc123", "from": "ingeniera", "to": "encargado"}])
    state = voice._load_state()
    assert state["carry"] == {"encargado": "PATSA quedó en dev.", "ingeniera": "El radar corre a las 3.\nTres versiones de pantallas, para que elija."}
    assert {r: [n["text"] for n in notes] for r, notes in state["handed"].items()} == {"encargado": [told], "ingeniera": [case]}
    assert not voice.settle_talks([]) and voice._load_state() == state


# -- novedades, fallas y lo automático ------------------------------------------------------------

def _news(source, *items, open=None):
    return {"source": source, "open": open, "items": [{"uid": f"u{n}", "role": "ingeniera", "level": "normal", "topic": f"{source}:x", "detail": "", **i} for n, i in enumerate(items)]}


def test_news_belong_to_the_app_not_to_the_source(tmp_path, team):
    _, delegation, _, clock = team
    desk = NoveltyDesk(path=tmp_path / "b.sqlite3", delegation=delegation, config=lambda: {"activo": True}, now=lambda: clock[0])
    desk.inbox.receive(_news("apps", {"title": "Error nuevo: no guarda el turno", "app": "peluquerias"}, {"title": "Error nuevo en conectores", "app": "conectores"},
                             {"title": "Error raro"}, open=[{"key": "k", "title": "Leif: 3 errores", "role": "ingeniera", "kind": MISSING}]))
    roles = lambda table: {r["title"]: r["role"] for r in desk.inbox._db.execute(f"SELECT title, role FROM {table}")}  # noqa: E731
    assert roles("items") == {"Error nuevo: no guarda el turno": "encargado", "Error nuevo en conectores": "ingeniera", "Error raro": "ingeniera"}
    assert roles("open") == {"Leif: 3 errores": "encargado"}


def test_untold_news_of_before_move_and_told_ones_stay(tmp_path, team):
    _, delegation, _, clock = team
    make = lambda: NoveltyDesk(path=tmp_path / "b.sqlite3", delegation=delegation, config=lambda: {"activo": True}, now=lambda: clock[0])  # noqa: E731
    desk = make()
    desk.inbox.receive(_news("correcciones", {"title": "Vendelo: ya guarda la foto"}, {"title": "Polo: ya avisa"}))
    desk.inbox._db.execute("UPDATE items SET role='ingeniera'")
    desk.inbox._db.execute("UPDATE items SET told_at='2026-12-23T10:00:00+00:00' WHERE title LIKE 'Polo%'")
    getattr(desk.inbox._db, "commit", lambda: None)()
    rows = {r["title"][:4]: (r["role"], r["told_at"]) for r in make().inbox._db.execute("SELECT * FROM items")}
    assert rows == {"Vend": ("encargado", None), "Polo": ("ingeniera", "2026-12-23T10:00:00+00:00")}


def test_a_fault_belongs_to_the_app_that_fails(tmp_path):
    shop = Shop(tmp_path)
    shop.delegation.owners._config = lambda: LISTED
    polo = shop.report(app="Polo", proyecto="polo-barber")["id"]
    sdk = shop.report(app="plataforma", falla="El publicador no avisa cuando falta la clave")["id"]
    asked = shop.report(app="Sureste", falla="No se ve el precio en la ficha", necesita=["produccion"])["id"]
    lines = {f["id"]: f["rol"] for v in shop.fixes.view().values() if isinstance(v, list) for f in v}
    assert lines == {polo: "encargado", sdk: "ingeniera", asked: "encargado"}
    assert [i["role"] for i in shop.told if "Sureste" in i["title"]] == ["encargado"]  # La pregunta también.
    assert [f["id"] for f in shop.fixes.view("ingeniera")["en_curso"]] == [sdk]
    assert "Polo" in shop.fixes.board_line("encargado") and "Polo" not in shop.fixes.board_line("ingeniera")


def test_automatic_work_on_a_client_is_the_managers(tmp_path):
    d = Desk(tmp_path)
    d.delegation.owners._config = lambda: LISTED
    client, sdk = d.add("Aviso de turno en Peloteo", "chico"), d.add("Medidor de mensajes en el SDK", "chico")
    d.tick()
    d.tick()
    role = lambda item: d.delegation.get(d.item(item["id"])["delegation"])["role"]  # noqa: E731
    assert (role(client), role(sdk)) == ("encargado", "ingeniera")
