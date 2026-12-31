"""El lector de la pantalla de uso: la fecha de reinicio con y sin año."""
import datetime
import importlib.util
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

spec = importlib.util.spec_from_file_location("uso_claude", Path(__file__).parents[1] / "scripts/uso_claude/uso_claude.py")
uso = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uso)
ZONE = "(America/Buenos_Aires)"


def at(*parts):
    return datetime.datetime(*parts, tzinfo=ZoneInfo("America/Buenos_Aires"))


@pytest.mark.parametrize("text,now,expected", [
    (f"Resets Jan 7, 2027 at 2am {ZONE}", at(2026, 12, 31, 9), "2027-01-07T02:00-03:00"),
    (f"Resets Jan 7 at 2am {ZONE}", at(2026, 12, 31, 9), "2027-01-07T02:00-03:00"),
    (f"Resets Dec 24 at 2am {ZONE}", at(2026, 12, 19, 9), "2026-12-24T02:00-03:00"),
    (f"Resets Dec 31, 2026 at 1:59am {ZONE}", at(2026, 12, 30, 9), "2026-12-31T01:59-03:00"),
    (f"Resets Dec 31 at 2am {ZONE}", at(2027, 1, 1, 0, 5), "2026-12-31T02:00-03:00"),  # Pantalla vieja recién cruzado el año.
    (f"Resets Jan 14 at 12pm {ZONE}", at(2027, 1, 7, 3), "2027-01-14T12:00-03:00"),
    (f"Resets 7:30pm {ZONE}", at(2026, 12, 31, 9), "2026-12-31T19:30-03:00"),
    (f"Resets 1am {ZONE}", at(2026, 12, 31, 9), "2027-01-01T01:00-03:00"),
])
def test_reset_date_with_and_without_year(text, now, expected):
    assert uso.reinicio_iso(text, now) == expected


def test_unknown_text_is_not_a_date():
    assert uso.reinicio_iso("Resets soon", at(2026, 12, 31, 9)) is None
    assert uso.reinicio_iso("", at(2026, 12, 31, 9)) is None


def test_spanish_text_and_screen():
    assert uso.reinicio_es(f"Resets Jan 7, 2027 at 2am {ZONE}") == "se reinicia el 7 ene a las 02:00"
    assert uso.reinicio_es(f"Resets Dec 24 at 2:30pm {ZONE}") == "se reinicia el 24 dic a las 14:30"
    screen = f"Current week (all models) ███ 4% used Resets Jan 7, 2027 at 2am {ZONE} Current week (Fable) 0% used Resets Jan 7, 2027 at 2am {ZONE}"
    bars = uso.interpretar(screen)
    assert bars["Current week (all models)"] == {"pct": 4, "reinicio": f"Resets Jan 7, 2027 at 2am {ZONE}"}
