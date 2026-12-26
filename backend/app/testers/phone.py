"""Celulares como los escribe la gente → como los pide WhatsApp (549 + característica + número)."""
from __future__ import annotations

import re

AREAS_3 = frozenset("""220 221 223 230 236 237 249 260 261 263 264 266 280 291 294 297 298 299 336 341 342 343 345 348 351 353 358 362 364
370 376 379 380 381 383 385 387 388""".split())


class BadPhone(ValueError):
    """El motivo es para mostrarle a Bruno."""


def _area(local: str) -> int:
    return 2 if local.startswith("11") else 3 if local[:3] in AREAS_3 else 4


def normalize(raw: str) -> str:
    text = (raw or "").strip()
    if re.search(r"[^\d\s()+.\-/]", text):
        raise BadPhone("El celular lleva sólo números.")
    digits = re.sub(r"\D", "", text)
    if not digits:
        raise BadPhone("Falta el celular.")
    abroad = text.startswith("+") or digits.startswith("00")
    if digits.startswith("00"):
        digits = digits[2:]
    if abroad and not digits.startswith("54"):
        if not 8 <= len(digits) <= 15:
            raise BadPhone("Ese celular de otro país no parece completo.")
        return digits
    if digits.startswith("54") and len(digits) >= 12:
        digits = digits[2:]
    digits = digits.removeprefix("0")
    if len(digits) == 11 and digits.startswith("9"):
        digits = digits[1:]
    digits = digits.removeprefix("0")
    if len(digits) == 12:  # Característica + 15 + número.
        at = _area(digits)
        if digits[at:at + 2] == "15":
            digits = digits[:at] + digits[at + 2:]
    if len(digits) < 10:
        raise BadPhone("Falta la característica: por ejemplo 11 o 280, y después el número.")
    if len(digits) != 10 or digits[0] not in "123" or (digits[0] == "1" and digits[1] != "1"):
        raise BadPhone("Ese celular no parece argentino. Revisalo, o empezá con + si es de otro país.")
    return "549" + digits


def pretty(phone: str) -> str:
    if not (phone.startswith("549") and len(phone) == 13):
        return f"+{phone}"
    local = phone[3:]
    at = _area(local)
    return f"{local[:at]} {local[at:-4]}-{local[-4:]}"
