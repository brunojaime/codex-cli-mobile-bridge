"""Día y hora de una reunión escritos en castellano. Sin modelo: o está claro, o no hay fecha."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from backend.app.novelties.model import plain

ART = ZoneInfo("America/Argentina/Buenos_Aires")
_DAYS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}
_MONTHS = {m: i + 1 for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split())} | {"setiembre": 9}
_MEETING = re.compile(
    r"\b(reunion|reunir\w*|reunamos|reunimos|juntamos|juntemos|juntar\w*|juntada|videollamada|llamada|meet|call|zoom|"
    r"nos vemos|agendamos|agendar|agendemos|cita|entrevista)\b")
_HOUR = re.compile(
    r"(?:\ba las? |\btipo |\bde |^|\s)(\d{1,2})(?:[:.](\d{2}))?\s*(hs?\b|horas?\b|am\b|pm\b|de la (?:manana|tarde|noche)\b)?")


def talks_about_meeting(text: str) -> bool:
    return bool(_MEETING.search(plain(text)))


def _dates(text: str, today: date) -> set[date]:
    found: set[date] = set()
    for word, days in (("pasado manana", 2), ("hoy", 0)):
        if re.search(rf"\b{word}\b", text):
            found.add(today + timedelta(days=days))
    without = re.sub(r"\bpasado manana\b|\b(?:de|a|por|en) la manana\b", " ", text)
    if re.search(r"\bmanana\b", without):
        found.add(today + timedelta(days=1))
    explicit = False
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", text):
        explicit |= _add(found, today, int(m[1]), int(m[2]), m[3])
    for m in re.finditer(r"\b(\d{1,2}) de (" + "|".join(_MONTHS) + r")\b", text):
        explicit |= _add(found, today, int(m[1]), _MONTHS[m[2]], None)
    for name, index in _DAYS.items():
        m = re.search(rf"\b{name}\b(?: (\d{{1,2}})\b(?!\s*(?:[:.]\d|hs?\b|horas?\b|am\b|pm\b)))?", text)
        if not m:
            continue
        away = (index - today.weekday()) % 7
        if m[1]:
            for ahead in range(0, 62):
                day = today + timedelta(days=ahead)
                if day.day == int(m[1]) and day.weekday() == index:
                    found.add(day)
                    break
            else:
                return set()  # «jueves 25» y ese día no es jueves: no está claro.
        elif explicit:
            if any(d.weekday() != index for d in found):
                return set()
        elif away == 0:
            return set()  # «el martes» dicho un martes: ¿hoy o el que viene?
        else:
            found.add(today + timedelta(days=away))
    return found


def _add(found: set[date], today: date, day: int, month: int, year: str | None) -> bool:
    try:
        when = date(int(year) + (2000 if len(year) == 2 else 0) if year else today.year, month, day)
        if not year and when < today:
            when = date(today.year + 1, month, day)
    except ValueError:
        return False
    found.add(when)
    return True


def meeting_time(text: str, now: datetime) -> datetime | None:
    """La fecha y hora exactas, sólo si el texto trae una sola de cada una. Ante la duda, ``None``."""
    words = plain(text)
    today = now.astimezone(ART).date()
    dates = _dates(words, today)
    if len(dates) != 1:
        return None
    bare = re.sub(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|\b\d{1,2} de (?:" + "|".join(_MONTHS) + r")\b|"
                  r"\b(?:" + "|".join(_DAYS) + r") \d{1,2}\b(?!\s*(?:[:.]\d|hs?\b|horas?\b|am\b|pm\b))", " ", words)
    if re.search(r"\b\d{1,2}(?:[:.]\d{2})?\s*(?:hs?)?\s*(?:a|o|y)\s*(?:las? )?\d{1,2}\b", bare):
        return None  # «de 10 a 11», «10 u 11»: más de una hora.
    hours: set[tuple[int, int]] = set()
    for m in _HOUR.finditer(bare):
        lead, unit = m.group(0).strip(), (m[3] or "")
        if not (m[2] or unit or lead.startswith(("a la", "tipo"))):
            continue  # Un número suelto no es una hora.
        hour, minute = int(m[1]), int(m[2] or 0)
        rest = bare[m.end():m.end() + 20]
        late = unit == "pm" or "tarde" in unit or "noche" in unit or re.match(r"\s*de la (tarde|noche)", rest)
        early = unit == "am" or "manana" in unit or re.match(r"\s*de la manana", rest)
        if late and hour < 12:
            hour += 12
        elif not early and hour < 8:
            return None  # «a las 5» puede ser de la tarde: no se adivina.
        if hour > 23 or minute > 59:
            return None
        hours.add((hour, minute))
    if len(hours) != 1:
        return None
    hour, minute = hours.pop()
    day = dates.pop()
    at = datetime(day.year, day.month, day.day, hour, minute, tzinfo=ART)
    return at if at > now else None


_SAID = re.compile(r"\b(el) (?:lunes|martes|miércoles|jueves|viernes|sábado|domingo) (\d{1,2})/(\d{1,2})\b", re.I)


def friendly(text: str, now: datetime) -> str:
    """«el jueves 24/12» → «mañana», según el día en que se cuenta."""
    today = now.astimezone(ART).date()
    names = {(today + timedelta(days=d)).timetuple()[1:3]: name for d, name in ((-1, "ayer"), (0, "hoy"), (1, "mañana"))}

    def swap(m: re.Match) -> str:
        name = names.get((int(m[3]), int(m[2])))
        return m[0] if name is None else name.capitalize() if m[1][0] == "E" else name
    return _SAID.sub(swap, text)
