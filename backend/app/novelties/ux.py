"""El UX que se le exige a todo lo que la búsqueda arma: referencias antes de construir y dos revisiones ajenas antes de mostrarlo.

Acá no se juzga nada: se comprueba que el estudio y las revisiones existan, que sean de esa app y que hayan dado bien. Las hacen
``nienfos-uat probar`` (a ciegas) y ``nienfos-uat comparar`` (contra las referencias), en la plataforma.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from datetime import datetime
from pathlib import Path

from backend.app.novelties.model import clean

INSIDE, OUTSIDE = "rubro", "afuera"
MEASURES = ("pasos", "claridad", "aspecto")
FEW, MANY = 2, 4                       # Referencias mínimas: para algo chico y para un enlatado.
FORMAT = "nienfos.revision-ux/1"


def study(raw: object, pages: dict[str, str], *, canned: bool, screenless_ok: bool) -> tuple[dict, str]:
    """El estudio de antes. Devuelve lo que se guarda y qué falta (vacío si está completo)."""
    raw = raw if isinstance(raw, dict) else {}
    without = clean(str(raw.get("sin_pantalla") or ""), 200)
    if screenless_ok and len(without) >= 10:
        return {"sin_pantalla": without}, ""
    seen, rows = set(), []
    for r in raw.get("referencias") if isinstance(raw.get("referencias"), list) else []:
        if not isinstance(r, dict) or pages.get(r.get("url")) not in ("leida", "bloquea") or r.get("de") not in (INSIDE, OUTSIDE) or r["url"] in seen:
            continue
        row = {k: clean(str(r.get(k) or ""), 240) for k in ("producto", "hace_bien", "quejas", "tomamos")} | {"url": r["url"], "de": r["de"]}
        if row["producto"] and row["hace_bien"] and row["tomamos"]:
            seen.add(r["url"])
            rows.append(row)
    steps = raw.get("pasos") if isinstance(raw.get("pasos"), dict) else {}
    kept = {"referencias": rows[:8], "recorrido": clean(str(raw.get("recorrido") or ""), 200), "pasos": {k: steps.get(k) for k in ("hoy", "propuesto")}}
    least = MANY if canned else FEW
    if len(rows) < least:
        return kept, f"faltan referencias de productos que ya funcionan: {len(rows)} completas y que abran, hacen falta {least}"
    if {r["de"] for r in rows} != {INSIDE, OUTSIDE}:
        return kept, "las referencias tienen que ser del rubro y también de afuera"
    if not any(r["quejas"] for r in rows):
        return kept, "falta de qué se quejan los usuarios de esos productos"
    if not kept["recorrido"] or not all(type(v) is int and v > 0 for v in kept["pasos"].values()):
        return kept, "falta el recorrido principal con los pasos de hoy y los propuestos"
    if kept["pasos"]["propuesto"] > kept["pasos"]["hoy"]:
        return kept, "propone más pasos que los de hoy"
    return kept, ""


def host(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").lower()


def reviewed(root: Path, path: str, *, link: str, since: datetime) -> tuple[dict, str]:
    """Las dos revisiones de después, leídas del informe. Devuelve un resumen y por qué no alcanza (vacío si pasó)."""
    if not re.fullmatch(r"docs/[\w./-]+\.json", path or "") or ".." in path:
        return {}, "falta «revision_ux»: el revision-ux.json dentro de docs/ que dejan la prueba a ciegas y la comparación"
    base = root.resolve()
    at = (base / path).resolve()
    if base not in at.parents or not at.is_file() or at.stat().st_size > 1_000_000:
        return {}, f"no existe {path} en el proyecto de la plataforma"
    try:
        body = json.loads(at.read_text(encoding="utf-8"))
        blind, against = body["ciega"], body["comparacion"]
        if body.get("formato") != FORMAT:
            return {}, "la revisión de UX no tiene el formato esperado"
        if host(body["app"]) != host(link) or not host(link):
            return {}, "la revisión de UX es de otra dirección"
        for name, part in (("prueba a ciegas", blind), ("comparación", against)):
            if datetime.fromisoformat(part["terminada"].replace("Z", "+00:00")) < since:
                return {}, f"la {name} es de antes de armar esto"
            report = (at.parent / part["informe"]).resolve()
            if at.parent not in report.parents or not report.is_file():
                return {}, f"falta el informe de la {name}"
        done, total = blind["objetivos"]["logrados"], blind["objetivos"]["total"]
        if blind["veredicto"] != "listo" or not total or done < total:
            return {}, f"la prueba a ciegas no pasó: {done} de {total} objetivos, veredicto «{clean(str(blind['veredicto']), 20)}»"
        if against["parece_ia"] is not False:
            return {}, "el que comparó dice que parece hecho con IA"
        if len(set(against["referencias"])) < FEW:
            return {}, f"se comparó con {len(set(against['referencias']))} referencia; hacen falta {FEW}"
        if worse := [m for m in MEASURES if against[m] not in ("igual", "mejor")]:
            return {}, f"quedó peor que las referencias en {', '.join(worse)}"
        if not any(p.suffix in (".png", ".jpg", ".jpeg", ".webp") for p in at.parent.rglob("*")):
            return {}, "la revisión de UX no trae capturas"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return {}, f"la revisión de UX está incompleta ({type(exc).__name__})"
    return {"informe": path, "ciega": f"{done} de {total} objetivos", **{m: against[m] for m in MEASURES}}, ""
