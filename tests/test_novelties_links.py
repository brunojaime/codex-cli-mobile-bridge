"""Mandarlo a mirar algo sin pasarle la dirección (docs/correcciones-repetidas.md)."""
from __future__ import annotations

import pytest

from backend.app.novelties.links import missing_link
from tests.test_voice_team_chat import team  # noqa: F401

# Respuesta real del 27/12/2026. Lo siguiente que escribió Bruno fue «pasame url».
REAL = (
    "Lo que no anduvo: la copia de seguridad de esta madrugada no se hizo, porque Batata no tiene lugar. De vos necesito que "
    "mires Arandela en el celular y me digas qué te parece la portada y qué cambiarías."
)
URL = "https://arandela-dev.example.workers.dev"


def test_the_real_case_fails_and_the_corrected_one_passes() -> None:
    assert missing_link(REAL).startswith("De vos necesito que mires Arandela")
    assert missing_link(f"{REAL} Está acá: {URL}") is None
    assert missing_link(f"{REAL} [Abrir Arandela]({URL})") is None


@pytest.mark.parametrize("text", [
    "Mirala en tu celular y decime: ¿la paso a QA, sí o no?",
    "Sí, ya está en QA y listo para que lo pruebes.",
    "Falta que la pruebes en tu teléfono con cosas de la alacena.",
])
def test_other_real_misses(text: str) -> None:
    assert missing_link(text)


@pytest.mark.parametrize("text", [
    "",
    "El trabajador lo abre en el celular, mira las seis partes y recibe su credencial.",  # Lo hace otro.
    "Ahora entra a la app en dev y, si no lo logra, no se puntúa.",
    "Actualizá la app a la 223, entrá a Equipo y probalo en el teléfono.",  # La app del Bridge no tiene dirección.
    "En tu celular, entrá a WhatsApp y abrí Dispositivos vinculados.",
    "¿Mando a hacer el resumen en dev, para que lo pruebes unos días?",
    "Cuando esté en QA te paso el enlace para que lo pruebes.",
    "Lo desarrollo y lo publico en dev para que lo pruebes.",
    "El cartel dice «mirá la portada en tu celular» y está bien.",
])
def test_what_is_not_a_miss(text: str) -> None:
    assert missing_link(text) is None


def _turn(service, text: str, output: str = "read"):
    return service.submit_text(text, forced_role_id="ingeniera", output=output)


def test_the_next_turn_says_it_once_and_only_when_he_reads(team) -> None:  # noqa: F811
    make, bridge, _ = team
    service = make()
    mark = "sin pasarle la dirección"
    first = _turn(service, "¿cómo va?")
    assert mark not in bridge.submitted[-1]["exec"]
    bridge.finish(first.session_id, REAL)
    second = _turn(service, "bueno")
    assert mark in bridge.submitted[-1]["exec"] and "mires Arandela" in bridge.submitted[-1]["exec"]
    bridge.finish(second.session_id, f"Es ésta: {URL}")
    third = _turn(service, "gracias")
    assert mark not in bridge.submitted[-1]["exec"]
    bridge.finish(third.session_id, REAL)
    _turn(service, "contame", output="speak")
    assert mark not in bridge.submitted[-1]["exec"]


def test_the_result_of_an_execution_warns_the_role_before_he_hears_it(team) -> None:  # noqa: F811
    service = team[0]()
    assert "no trae la dirección" in service._result_block({"content": REAL})
    assert "no trae la dirección" not in service._result_block({"content": f"{REAL} {URL}"})
    assert "no trae la dirección" not in service._result_block({"content": "Quedó publicado y probado."})
