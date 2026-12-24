"""De quién es cada tema: lo decide el proyecto, no quién lo pidió. La regla y todo lo que la usa (docs/duenos.md)."""
from __future__ import annotations

import json
import re
from datetime import timedelta

import pytest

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

@pytest.mark.parametrize("project,brief,app", [
    ("rd-gestion-hse", "Arreglar el audio del informe", None),
    ("nienfos-platform", "OBJETIVO: conectar el calendario de Sureste Automotores", None),
    ("nienfos-platform", "Sumar un botón para cancelar el turno", "Polo"),
])
def test_a_client_order_given_to_the_engineer_is_the_managers(team, project, brief, app):
    voice, delegation, bridge, clock = team
    turn = voice.submit_text("Ingeniera, el cliente quiere eso con letra grande")
    bridge.finish(turn.session_id, "Perfecto.")
    turn = voice.submit_text("Ingeniera, dale, mandalo a ejecutar")
    bridge.finish(turn.session_id, "Lo lanzo.")
    out = voice.launch_execution(role_id="ingeniera", project=project, brief=brief, app=app)  # Sin repetir la orden ni 409.
    assert out["role"] == "encargado" and "Encargado" in out["speech"]
    item = delegation.get(out["execution_id"])
    assert (item["role"], item["asked_by"]) == ("encargado", "ingeniera")
    exec_text = next(s["exec"] for s in bridge.submitted if s["session_id"] == out["session_id"])
    assert "letra grande" in exec_text  # La charla textual va igual.

    bridge.finish(out["session_id"], CLOSED)
    delegation.refresh()
    assert delegation.pending_by_role() == {"encargado": 1, "vendedora": 0, "tesorero": 0, "ingeniera": 0}
    assert delegation.next_notice(role_id="ingeniera") is None
    assert delegation.next_notice(role_id="encargado")["role_id"] == "encargado"
    [result] = delegation.results(role_id="encargado")
    opened = voice.open_result(result["id"])
    assert opened.role.id == "encargado" and brief in bridge.submitted[-1]["exec"]


def test_platform_work_stays_with_the_engineer_even_if_asked_to_the_manager(team):
    voice, delegation, bridge, _ = team
    child = _launch(voice, bridge, "nienfos-platform", "Sumar el medidor de mensajes al SDK", role="Ingeniera")
    other = _launch(voice, bridge, "nienfos-platform", "Que el Bridge avise antes de reiniciar", role="Encargado")
    assert {i["session_id"]: i["role"] for i in delegation.board()} == {child: "ingeniera", other: "ingeniera"}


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
    _launch(voice, bridge, "sureste", "Subir la portada nueva", role="Ingeniera")
    _launch(voice, bridge, "nienfos-platform", "Sumar el medidor al SDK", role="Ingeniera")
    mine, theirs = delegation.board_context("ingeniera"), delegation.board_context("encargado")
    assert "Sumar el medidor" in mine and "Subir la portada" not in mine and mine.count("\nDe otros roles") + mine.startswith("De otros") == 1
    assert "Subir la portada" in theirs and "Sumar el medidor" not in theirs


# -- pasarle un tema al otro ----------------------------------------------------------------------

def test_a_handoff_takes_the_talk_and_is_not_an_order(team):
    voice, delegation, bridge, clock = team
    turn = voice.submit_text("Ingeniera, en Leif quiero que el alumno vea su deuda")
    bridge.finish(turn.session_id, "Se lo paso al Encargado.")
    before = len(bridge.submitted)
    out = voice.hand_over(role_id="ingeniera", project=None, app="Leif", text="Que el alumno vea su deuda en la pantalla de inicio")
    assert out["role"] == "encargado" and len(bridge.submitted) == before and delegation.board() == []  # No lanzó nada.
    clock[0] += timedelta(minutes=11)
    assert delegation.next_notice(role_id="ingeniera") is None and delegation.next_notice(role_id="encargado")["role_id"] == "encargado"
    [notice] = delegation.results(role_id="encargado")
    assert notice["kind"] == "novedad" and "Leif" in notice["speech"]
    opened = voice.open_result(notice["id"])
    told = bridge.submitted[-1]["exec"]
    assert opened.role.id == "encargado" and "quiero que el alumno vea su deuda" in told and "no es una orden" in told
    bridge.finish(opened.session_id, "Haría esto.")
    with pytest.raises(PermissionError):  # Abrir el tema tampoco autoriza a lanzarlo.
        voice.launch_execution(role_id="encargado", project="nienfos-platform", app="Leif", brief="Mostrar la deuda del alumno")
    assert delegation.pending_by_role()["encargado"] == 0


def test_a_handoff_is_refused_when_it_is_not_of_another_role(team):
    voice, delegation, bridge, _ = team
    with pytest.raises(ValueError):
        voice.hand_over(role_id="ingeniera", project="sureste", app=None, text="Cambiar la portada del sitio")  # Sin charla.
    turn = voice.submit_text("Ingeniera, sumá el medidor")
    bridge.finish(turn.session_id, "Sí.")
    for text in ("Sumar el medidor de mensajes al SDK", "Ordenar los turnos de la semana"):
        with pytest.raises(ValueError):
            voice.hand_over(role_id="ingeniera", project="nienfos-platform", app=None, text=text)
    assert delegation.results() == []


def test_the_same_topic_handed_twice_is_one_pending(team):
    voice, delegation, bridge, _ = team
    turn = voice.submit_text("Ingeniera, en Sureste falta el botón")
    bridge.finish(turn.session_id, "Va.")
    for text in ("Falta el botón de llamar", "Falta el botón de llamar, y en verde"):
        voice.hand_over(role_id="ingeniera", project="sureste", app=None, text=text)
    assert [r["request"] for r in delegation.results(role_id="encargado")] == ["Falta el botón de llamar, y en verde"]


# -- lo que ya estaba abierto ---------------------------------------------------------------------

def _old_board(tmp_path, delegation, bridge):
    """El tablero como lo dejaba la versión anterior: todo de quien lo lanzó."""
    ids = {}
    for name, project, brief in (("corre", "rd-gestion-hse", "Arreglar el audio"), ("decide", "nienfos-platform", "OBJETIVO: calendario de Sureste"),
                                 ("listo", "patsa", "Cambiar el ingreso"), ("visto", "polo-barber", "Cambiar el color"), ("sdk", "nienfos-platform", "Medidor en el SDK")):
        ids[name] = delegation.launch(project, brief, role="ingeniera")
    bridge.finish(ids["decide"].session_id, "DECISIÓN: ¿Lo paso a producción?")
    for name in ("listo", "visto"):
        bridge.finish(ids[name].session_id, CLOSED)
    delegation.refresh()
    path = tmp_path / "delegations.json"
    data = json.loads(path.read_text())
    for record in data["delegations"]:
        record["role"] = "ingeniera"
        record.pop("asked_by"), record.pop("app")
    for notice in data["notices"]:
        notice["role_id"], notice["announced_at"] = "ingeniera", "2026-12-23T10:00:00+00:00"
        if notice["delegation_id"] == ids["visto"].delegation_id:
            notice["seen_at"] = "2026-12-23T10:00:00+00:00"
    path.write_text(json.dumps(data))
    return {k: v.delegation_id for k, v in ids.items()}


def test_open_work_moves_to_its_owner_without_stopping_or_telling_twice(tmp_path, team):
    voice, delegation, bridge, _ = team
    ids = _old_board(tmp_path, delegation, bridge)
    sent, before = len(bridge.submitted), json.loads((tmp_path / "delegations.json").read_text())
    moved = delegation.reassign_open()
    assert {m["id"] for m in moved} == {ids["corre"], ids["decide"], ids["listo"]}
    board = {i["id"]: i for i in delegation.board()}
    assert {n: board[i]["role"] for n, i in ids.items()} == {"corre": "encargado", "decide": "encargado", "listo": "encargado", "visto": "ingeniera", "sdk": "ingeniera"}
    assert delegation.pending_by_role() == {"encargado": 2, "vendedora": 0, "tesorero": 0, "ingeniera": 0}
    # Ni un mensaje, ni un aviso nuevo, ni se vuelve a anunciar lo anunciado.
    after = json.loads((tmp_path / "delegations.json").read_text())
    assert len(bridge.submitted) == sent
    strip = lambda rows, *keys: [{k: v for k, v in r.items() if k not in keys} for r in rows]  # noqa: E731
    assert strip(after["notices"], "role_id") == strip(before["notices"], "role_id")
    assert strip(after["delegations"], "role", "asked_by") == strip(before["delegations"], "role", "asked_by")
    assert delegation.reassign_open() == []  # Otro arranque no hace nada.
    # Al terminar, el resultado va al dueño, una sola vez.
    bridge.finish(board[ids["corre"]]["session_id"], CLOSED)
    delegation.refresh(), delegation.refresh()
    assert [r["delegation_id"] for r in delegation.results(role_id="encargado")].count(ids["corre"]) == 1
    assert delegation.results(role_id="ingeniera") == []


# -- el resumen de la charla anterior -------------------------------------------------------------

CARRY = "En Sureste falta el sí de Bruno. El radar corre a las 3.\n- Leif: faltan datos reales.\n- El medidor sirve para el SDK y para Leif."


def _sorter(system, prompt, timeout):
    """El modelo, de mentira: sólo dice de quién es cada frase numerada."""
    out = {"encargado": [], "ingeniera": [], "ambos": [], "ninguno": []}
    for n, text in re.findall(r"^(\d+)\. (.*)$", prompt, re.M):
        client, platform = re.search("Sureste|Leif|PATSA", text), re.search("radar|SDK", text)
        out["ambos" if client and platform else "encargado" if client else "ingeniera" if platform else "ninguno"].append(int(n))
    return json.dumps(out)


def _with_carry(tmp_path, voice, model, **carry):
    voice._summary_model = model
    state = voice._load_state()
    state["carry"] = carry
    voice._save_state(state)


def test_the_summary_is_split_word_for_word_and_nothing_is_lost(tmp_path, team):
    voice, _, bridge, clock = team
    talk = voice.submit_text("Encargado, ¿cómo venimos?")
    bridge.finish(talk.session_id, "Bien.")
    _with_carry(tmp_path, voice, _sorter, ingeniera=CARRY, encargado="PATSA quedó en dev.")
    assert voice.separate_carry() == ["ingeniera"]
    carry = voice._load_state()["carry"]
    assert "Sureste" not in carry["ingeniera"] and "faltan datos" not in carry["ingeniera"] and "El radar corre a las 3." in carry["ingeniera"]
    for piece in ("PATSA quedó en dev.", "En Sureste falta el sí de Bruno.", "- Leif: faltan datos reales."):
        assert piece in carry["encargado"]
    assert "El medidor sirve" in carry["ingeniera"] and "El medidor sirve" in carry["encargado"]  # Lo mezclado lo tienen los dos.
    assert voice.separate_carry() == [] and voice._load_state()["carry"] == carry  # No va y viene.
    # El Encargado, que ya estaba charlando, se entera una sola vez.
    for told in (True, False):
        clock[0] += timedelta(minutes=1)
        turn = voice.submit_text("Encargado, ¿qué falta?")
        assert ("faltan datos reales" in bridge.submitted[-1]["exec"]) is told
        bridge.finish(turn.session_id, "Eso.")


@pytest.mark.parametrize("answer", [None, "no sé", '{"encargado": [99], "ingeniera": [], "ambos": [], "ninguno": []}', '{"encargado": "x"}', "[1]"])
def test_if_the_model_fails_the_summary_stays_whole(tmp_path, team, answer):
    voice, *_ = team
    asked = []
    _with_carry(tmp_path, voice, lambda *a: asked.append(a) or answer, ingeniera=CARRY)
    assert voice.separate_carry() == [] and voice.separate_carry() == []
    assert voice._load_state()["carry"] == {"ingeniera": CARRY} and len(asked) == 1  # Y no insiste cada cinco segundos.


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


def test_going_back_returns_everything_to_who_asked(tmp_path, team):
    import runpy
    from pathlib import Path

    _, delegation, bridge, _ = team
    _old_board(tmp_path, delegation, bridge)
    path = tmp_path / "delegations.json"
    before = json.loads(path.read_text())
    delegation.reassign_open()
    after = json.loads(path.read_text())
    assert after != before
    assert len(runpy.run_path(str(Path(__file__).parents[1] / "scripts/devolver_duenos.py"))["give_back"](after)) == 3
    assert after == before
