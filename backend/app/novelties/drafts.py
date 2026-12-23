"""El borrador que viaja con un aviso: a quién, asunto y texto, armados sin modelo con los datos de la fuente.

Acá no se manda nada ni se adivina una dirección: el borrador entra a la mesa de correos (``role_mail``) cuando Bruno abre el
aviso, y sale sólo con su «Sí, envialo». Un título o concepto que intenta dar órdenes no genera borrador.
"""
from __future__ import annotations

import re

from backend.app.novelties.model import clean, is_suspicious

MAIL = "correo"
_SIGN = "\n\nSaludos,\nBruno\nNienfos"
_ADDRESS = re.compile(r"[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+")


def guest_name(guest: dict) -> str:
    """Google no siempre trae el nombre: ahí viene el correo, y en un aviso va sólo lo de antes de la arroba."""
    name = str(guest.get("name") or guest.get("email") or "").strip()
    return clean(name.split("@")[0] if _ADDRESS.fullmatch(name) else name, 40) or "alguien"


def guest_address(guest: dict) -> str | None:
    return next((v.strip().lower() for v in (guest.get("email"), guest.get("name")) if isinstance(v, str) and _ADDRESS.fullmatch(v.strip())), None)


def _shown(text: str, limit: int) -> str:
    """Un dato de afuera dentro del correo. Si hubo que taparle algo, mejor no nombrarlo que mandar «(dato)»."""
    out = clean(text, limit)
    return "" if "(dato)" in out or "(enlace)" in out else out


def invitation(title: str, when: str, guests: list[dict], covers: list[list[str]]) -> dict | None:
    """Pedirle que confirme a quien no respondió la invitación."""
    if not guests or is_suspicious(title) or any(is_suspicious(str(g.get("name") or "")) for g in guests):
        return None
    name, found = _shown(title, 70), [a for a in map(guest_address, guests) if a]
    missing = [guest_name(g) for g in guests if not guest_address(g)]
    alone = guests[0].get("name") if len(guests) == 1 and not guest_address({"name": guests[0].get("name")}) else None
    hello = f"Hola {_shown(alone, 40).split()[0]}," if alone and _shown(alone, 40) else "Hola,"
    meeting = f"la reunión «{name}»" if name else "la reunión"
    return {"type": MAIL, "about": "invitacion", "contact": missing[0] if len(guests) == 1 and missing else "", "to": found, "missing": missing, "covers": covers,
            "subject": f"¿Confirmamos la reunión de {when}?".replace("de el ", "del "),
            "text": f"{hello}\n\nTe escribo para confirmar {meeting}, {when} (hora de Argentina). Todavía no vi la respuesta a la invitación del "
                    f"calendario.\n\n¿Te queda bien ese horario? Si no podés, decime cuál te sirve y lo cambiamos.{_SIGN}"}


def debt(client: str, rows: list[tuple[str, str, str]], covers: list[list[str]]) -> dict | None:
    """Un solo correo por cliente con todo lo vencido: (concepto, importe, día en que venció)."""
    if not rows or is_suspicious(client) or any(is_suspicious(r[0]) for r in rows):
        return None
    named = [(_shown(concept, 80), amount, day) for concept, amount, day in rows]
    if len(named) == 1:
        concept, amount, day = named[0]
        subject = f"Pago pendiente: {concept}" if concept else "Pago pendiente"
        what = f"Te escribo por el pago{f' de «{concept}»' if concept else ''} por {amount}, que venció {day}."
    else:
        subject = "Pagos pendientes"
        what = "Te escribo por estos pagos pendientes:\n\n" + "\n".join(f"- {concept or 'Pago'}: {amount}, venció {day}" for concept, amount, day in named)
    return {"type": MAIL, "about": "cobro", "contact": client, "to": [], "missing": [client], "covers": covers, "subject": subject,
            "text": f"Hola,\n\n{what}\n\nSi ya está pago, avisame y lo registro. Si no, ¿me decís para cuándo lo tenés previsto?{_SIGN}"}
