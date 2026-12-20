"""Botones de respuesta rápida: el rol propone opciones al pedir una decisión.

Simulan a Bruno tocando cada tipo de botón: el texto del botón llega como si lo
hubiera dicho y pasa por el mismo control de orden explícita.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.application.services.voice_decision_options import (
    extract_options,
    strip_options,
)
from backend.app.application.services.voice_delegation_service import is_explicit_order
from backend.app.application.services.voice_mode_service import (
    DECISION_RULES,
    VOICE_ROLES,
)
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app

from test_voice_delegation import _setup  # noqa: E402

ASK = "Ya lo revisé: falta el favicon en Polo. ¿Lo mando a ejecutar?"
MARKER = "[[opciones: Sí, mandalo | No]]"


# -- extracción ------------------------------------------------------------------

def test_extracts_options_and_hides_the_marker() -> None:
    text, options = extract_options(f"{ASK}\n\n{MARKER}")
    assert text == ASK
    assert options == ["Sí, mandalo", "No"]
    assert extract_options("Todo bien con PATSA, sin pendientes.") == (
        "Todo bien con PATSA, sin pendientes.", []
    )
    # Mayúsculas, espacios, comillas, repetidas, demasiadas y largas.
    _, options = extract_options(
        "¿Qué camino? [[ Opciones : «Camino corto» |  camino corto | Camino largo | "
        "Pasalo a QA | Todavía no | Quinta opción ]]"
    )
    assert options == ["Camino corto", "Camino largo", "Pasalo a QA", "Todavía no"]
    _, options = extract_options("¿Sí? [[opciones: Sí | " + "x" * 80 + "]]")
    assert options == []  # una sola opción válida no alcanza para botones
    assert extract_options("[[opciones: ]]") == ("", [])


def test_half_written_marker_never_reaches_speech() -> None:
    final = f"{ASK}\n\n{MARKER}"
    previous = ""
    for end in range(1, len(final) + 1):
        shown = strip_options(final[:end])
        assert "[[" not in shown and "opciones" not in shown.lower(), shown
        # Crece sólo al final: el teléfono sigue leyendo desde el mismo punto.
        assert ASK.startswith(shown.rstrip()) or shown.startswith(previous.rstrip())
        previous = shown
    assert strip_options(final) == ASK
    # Corchetes comunes no se tocan.
    assert strip_options("Usá la lista [a] y [b].") == "Usá la lista [a] y [b]."


# -- prompts de los roles -----------------------------------------------------------

@pytest.mark.parametrize("role", [r.id for r in VOICE_ROLES])
@pytest.mark.parametrize("output", [None, "read"])
def test_every_role_is_told_to_propose_options(tmp_path: Path, role: str, output) -> None:
    clock = [datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)]
    voice, _, bridge = _setup(tmp_path, clock)
    voice.submit_text("¿cómo va todo?", forced_role_id=role, output=output)
    prompt = bridge.submitted[-1]["exec"]
    assert DECISION_RULES in prompt
    assert "no se lee en voz alta ni se muestra" in prompt
    # El control de orden explícita sigue igual.
    assert "orden explícita" in prompt


# -- texto de los botones y orden explícita ------------------------------------------

def test_affirmative_buttons_are_orders_and_negative_ones_are_not() -> None:
    for option in (
        "Sí, mandalo", "Dale, pasalo a QA", "Pasalo a QA", "Mandalo con el camino corto",
        "Sí, hacelo", "Sí, publicalo en dev", "No, mandalo a Polo",
    ):
        assert is_explicit_order(option), option
    for option in (
        "No", "Todavía no", "No, dejalo para mañana", "Ahora no", "Esperá",
        "Opción A", "¿Qué cambia con el camino largo?", "No, seguí investigando",
    ):
        assert not is_explicit_order(option), option


# -- Bruno toca cada botón (servicio) ---------------------------------------------------

def _ask(voice, bridge, role: str, reply: str):
    turn = voice.submit_text("¿qué hacemos con el favicon de Polo?", forced_role_id=role)
    bridge.finish(turn.session_id, reply)
    return voice.job_view(turn.job_id)


@pytest.mark.parametrize("role", [r.id for r in VOICE_ROLES])
def test_tapping_yes_launches_and_no_does_not(tmp_path: Path, role: str) -> None:
    clock = [datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)

    view = _ask(voice, bridge, role, f"{ASK}\n{MARKER}")
    assert view["options"] == ["Sí, mandalo", "No"]
    assert "[[" not in view["spoken_text"] and "[[" not in view["response"]

    # Toca «No»: llega como su mensaje y no se puede lanzar nada.
    no = voice.submit_text("No", forced_role_id=role)
    assert no.role.id == role and bridge.submitted[-1]["exec"].endswith("Bruno dice: No")
    bridge.finish(no.session_id, "Dale, lo dejamos así.")
    assert voice.job_view(no.job_id)["options"] == []
    with pytest.raises(PermissionError):
        voice.launch_execution(role_id=role, project="polo-barber", brief="Favicon")

    # Vuelve a preguntar y toca «Sí, mandalo»: lanza.
    _ask(voice, bridge, role, f"{ASK}\n{MARKER}")
    yes = voice.submit_text("Sí, mandalo", forced_role_id=role)
    assert yes.role.id == role and yes.message == "Sí, mandalo"
    bridge.finish(yes.session_id, "Lo lanzo.")
    out = voice.launch_execution(role_id=role, project="polo-barber", brief="Favicon en Polo")
    assert out["action"] == "launched" and out["execution_id"]


def test_pass_to_qa_and_choosing_a_path(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)]
    voice, _, bridge = _setup(tmp_path, clock)

    # Elegir entre caminos: el botón dice la orden con el camino elegido.
    view = _ask(
        voice, bridge, "ingeniera",
        "Hay dos caminos: el corto toca sólo la app, el largo también el SDK. ¿Cuál mando?\n"
        "[[opciones: Mandalo con el camino corto | Mandalo con el camino largo | Todavía no]]",
    )
    assert view["options"] == [
        "Mandalo con el camino corto", "Mandalo con el camino largo", "Todavía no"
    ]
    pick = voice.submit_text(view["options"][0], forced_role_id="ingeniera")
    assert "Bruno dice: Mandalo con el camino corto" in bridge.submitted[-1]["exec"]
    bridge.finish(pick.session_id, "Lo lanzo con el camino corto.")
    launched = voice.launch_execution(
        role_id="ingeniera", project="nienfos-platform", brief="Camino corto"
    )

    # Terminó la ejecución; el rol pregunta si pasa a QA y Bruno toca el botón.
    view = _ask(
        voice, bridge, "ingeniera",
        "Quedó en dev y probado. ¿Lo paso a QA?\n[[opciones: Dale, pasalo a QA | Todavía no]]",
    )
    assert view["options"] == ["Dale, pasalo a QA", "Todavía no"]
    later = voice.submit_text("Todavía no", forced_role_id="ingeniera")
    bridge.finish(later.session_id, "Listo, queda en dev.")
    with pytest.raises(PermissionError):
        voice.message_execution(launched["execution_id"], "pasalo a QA", role_id="ingeniera")
    qa = voice.submit_text("Dale, pasalo a QA", forced_role_id="ingeniera")
    bridge.finish(qa.session_id, "Le aviso al chat de la ejecución.")
    sent = voice.message_execution(launched["execution_id"], "pasalo a QA", role_id="ingeniera")
    assert sent["execution_id"] == launched["execution_id"]
    assert bridge.steered or any("pasalo a QA" in x["exec"] for x in bridge.submitted)


def test_options_only_when_the_reply_finished(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)]
    voice, _, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("¿lo mandamos?", forced_role_id="encargado")
    job = bridge.jobs[turn.job_id]
    job.response = f"{ASK}\n[[opciones: Sí, man"
    view = voice.job_view(turn.job_id)
    assert view["status"] == "running" and view["options"] == []
    assert view["spoken_text"] == ASK and "[[" not in view["response"]
    # Un bloque ya cerrado (commentary) tampoco lo deja ver.
    job.activities = [{"kind": "commentary", "title": f"{ASK}\n{MARKER}"}]
    job.response = f"{ASK}\n{MARKER}"
    view = voice.job_view(turn.job_id)
    assert view["commentary"] == [ASK] and view["spoken_text"] == ASK
    assert view["options"] == []
    bridge.finish(turn.session_id, f"{ASK}\n{MARKER}")
    assert voice.job_view(turn.job_id)["options"] == ["Sí, mandalo", "No"]


# -- de punta a punta contra la app ----------------------------------------------------------

def test_buttons_against_the_api(tmp_path: Path) -> None:
    projects = tmp_path / "projects"
    (projects / "nienfos-platform").mkdir(parents=True)
    (projects / "demo-encargo").mkdir()
    settings = Settings(
        codex_command=f"python3 {Path('tests/fixtures/fake_codex.py').resolve()}",
        codex_use_exec=False,
        ai_provider="codex",
        agent_default_model=None,
        projects_root=str(projects),
        codex_workdir=str(projects / "nienfos-platform"),
        chat_store_backend="memory",
        bridge_environment="dev",
        execution_timeout_seconds=10,
        poll_interval_seconds=0,
        audio_transcription_backend="disabled",
        voice_mode_state_path=str(tmp_path / "voice.json"),
        voice_mode_delegation_state_path=str(tmp_path / "delegations.json"),
        voice_mode_summary_model=None,
    )
    client = TestClient(create_app(settings))

    def say(text: str, role: str = "encargado") -> dict:
        turn = client.post("/voice/turn/text", json={"text": text, "role_id": role})
        assert turn.status_code == 202, turn.text
        deadline = time.time() + 10
        while time.time() < deadline:
            view = client.get(f"/voice/jobs/{turn.json()['job_id']}").json()
            if view["status"] in {"completed", "failed"}:
                return view
            time.sleep(0.05)
        raise AssertionError("job did not finish")

    plain = say("responder: El README de demo encargo tiene dos líneas.")
    assert plain["options"] == []

    def launch():
        return client.post(
            "/voice/executions",
            json={"role": "encargado", "project": "demo-encargo", "brief": "Agregar una línea"},
        )

    asked = say(f"responder: {ASK}\n{MARKER}")
    assert asked["options"] == ["Sí, mandalo", "No"]
    assert "[[" not in asked["spoken_text"] and "[[" not in asked["response"]
    assert asked["spoken_text"] == ASK

    say("No")  # botón «No»
    assert launch().status_code == 409

    say("Sí, mandalo")  # botón «Sí, mandalo»
    launched = launch()
    assert launched.status_code == 200, launched.text
    execution_id = launched.json()["execution_id"]

    asked = say("responder: ¿Lo paso a QA?\n[[opciones: Dale, pasalo a QA | Todavía no]]")
    assert asked["options"] == ["Dale, pasalo a QA", "Todavía no"]
    say("Todavía no")
    follow = client.post(f"/voice/executions/{execution_id}/message", json={"text": "pasalo a QA"})
    assert follow.status_code == 409
    say("Dale, pasalo a QA")
    follow = client.post(f"/voice/executions/{execution_id}/message", json={"text": "pasalo a QA"})
    assert follow.status_code == 200, follow.text
