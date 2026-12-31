"""Le pide a Bruno que mire o abra algo y no le pasa la dirección. Un control sin modelo.

Sólo cuenta la frase que lo manda a él a una pantalla («mirá Arandela en el celular», «entrá a dev»). Si la respuesta trae
cualquier enlace, está bien: no se juzga si es el correcto. No frena nada. Medición y casos: docs/correcciones-repetidas.md.
"""
from __future__ import annotations

import re

_LINK = re.compile(r"https?://[^\s)>\]]+|\]\([^)\s]+\)|\b[\w-]+(?:\.[\w-]+)*\.(?:workers\.dev|com|ar|app|dev)\b(?:/\S*)?", re.I)
# Lo que se le pide a él. El acento distingue «mirá Arandela» de «la persona mira el video».
_ACT = (
    r"(?:mirá(?:lo|la|los|las)?|mirala|miralo|probá|probal[oa]s?|entrá|revisá|revisal[oa]s?|"
    r"que (?:l[oa]s? )?(?:mires|pruebes|revises|abras|veas)|abrí la (?:demo|portada|p[aá]gina|web)|"
    r"(?:ya|ahora) (?:l[oa]s? )?pod[eé]s (?:ver|abrir|probar|mirar|verl[oa]s?|abrirl[oa]s?|probarl[oa]s?|mirarl[oa]s?))"
)
# Algo que se abre con una dirección.
_SCREEN = (
    r"(?:\b(?:en|a) (?:el |tu |la |un )?(?:celular|tel[eé]fono|navegador|web|dev|qa)\b|"
    r"\bla (?:portada|web|demo|capacitaci[oó]n)\b|\bel (?:cat[aá]logo|sitio)\b)"
)
_ASK = re.compile(rf"(?<![\w«]){_ACT}(?!\w)[^.!?\n]{{0,80}}?{_SCREEN}|{_SCREEN}[^.!?\n]{{0,60}}?(?<![\w«]){_ACT}(?!\w)", re.I)
_QUOTED = re.compile(r"```.*?```|«[^»\n]*»|“[^”\n]*”|\"[^\"\n]*\"|\[\[opciones:.*?\]\]", re.S)
# Lo que todavía no toca, y lo que se prueba en la app del Bridge o en otra que ya tiene instalada: no llevan dirección.
_OTHER = re.compile(
    r"\bcuando (?:est[eé]n?|termine|quede|entres|llegue)\b|\bte (?:paso|mando|aviso)\b|\b(?:primero|despu[eé]s) lo paso\b|\bunos d[ií]as\b|"
    r"\b(?:actualiz[aá]\w*|instal[aá]\w*|versi[oó]n|build|compilaci[oó]n|Equipo|Bridge|WhatsApp|Tailscale|Facebook|Instagram|Mercado (?:Libre|Pago)|"
    r"correo|llamada|hablando|voz|audio|botones|Escuchar)\b|"
    r"\bpara que l[oa]s? veas\b|\b(?:l[oa]s? )?(?:publico|desarrollo|hago|armo) .*para que\b|\bya tenés la \d+",
    re.I,
)


def missing_link(text: str) -> str | None:
    """La frase que lo manda a mirar algo sin decirle dónde, o nada."""
    if not text or _LINK.search(text):
        return None
    for sentence in re.split(r"(?<=[.!?:])\s+|\s+(?=¿)|\n+", _QUOTED.sub(" ", text)):
        if sentence.startswith("¿"):
            continue
        if _ASK.search(sentence) and not _OTHER.search(sentence):
            return re.sub(r"\s+", " ", sentence).strip()[:240]
    return None
