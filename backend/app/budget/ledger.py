"""Cuánto gastó cada conversación de Claude Code en esta máquina, leído de sus registros locales. Sin red ni modelo.

Corre solo (`python3 ledger.py [días]`) porque también se manda por ssh a las otras máquinas: nada más que la biblioteca estándar.
Imprime JSON: {"filas": [[sesión, tramo de 10 minutos en segundos, modelo, dólares de lista]]}. No lee ni guarda texto de nadie.
Los dólares son el precio público de la API: sirven sólo para comparar conversaciones entre sí, no son un gasto.
"""
import glob
import json
import os
import sys
import time
from datetime import datetime

# (entrada, escritura de caché 5 min, escritura 1 h, lectura de caché, salida) por millón de tokens.
# https://platform.claude.com/docs/en/about-claude/pricing, leído el 23/12/2026.
PRICES = {
    "fable-5-2": (8, 10, 16, .2, 40), "fable": (10, 12.5, 20, .25, 50), "opus": (4, 5, 8, .2, 20), "opus-5": (5, 6.25, 10, .5, 25), "opus-5-5": (4, 5, 8, .2, 20), "opus-5-6": (4, 5, 8, .2, 20),
    "sonnet": (2, 2.5, 4, .1, 10), "haiku": (.1, .125, .2, .01, .5),
}
BUCKET = 600


def price(model):
    known = [name for name in PRICES if name in model]
    return PRICES[max(known, key=len)] if known else PRICES["opus"]


def cost(model, usage):
    entry, short, long, read, out = price(model)
    made = usage.get("cache_creation") or {}
    hour = made.get("ephemeral_1h_input_tokens") or 0
    five = max(0, (usage.get("cache_creation_input_tokens") or 0) - hour)
    return ((usage.get("input_tokens") or 0) * entry + five * short + hour * long
            + (usage.get("cache_read_input_tokens") or 0) * read + (usage.get("output_tokens") or 0) * out) / 1e6


def read_file(path, since):
    """Un registro: {id del mensaje: [sesión, tramo, modelo, costo]}. El mismo mensaje aparece varias veces: vale el último."""
    found = {}
    with open(path, "rb") as stream:
        for line in stream:
            if b'"usage"' not in line or b'"assistant"' not in line:
                continue
            try:
                row = json.loads(line)
                message = row["message"]
                at = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
                if at < since or not isinstance(message.get("usage"), dict):
                    continue
                found["%s:%s" % (message.get("id"), row.get("requestId"))] = [
                    str(row.get("sessionId") or ""), int(at // BUCKET * BUCKET), str(message.get("model") or ""), cost(str(message.get("model") or ""), message["usage"])]
            except (ValueError, KeyError, TypeError):
                continue
    return found


def collect(root, days, cache_path):
    """Relee sólo los archivos que cambiaron. Una conversación retomada copia mensajes a otro archivo: se cuentan una vez."""
    since = time.time() - days * 86400
    try:
        with open(cache_path) as stream:
            cache = json.load(stream)
    except (OSError, ValueError):
        cache = {}
    kept = {}
    for path in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        try:
            stat = os.stat(path)
            if stat.st_mtime < since:
                continue
            old = cache.get(path)
            kept[path] = old if old and old[0] == [stat.st_size, stat.st_mtime] else [[stat.st_size, stat.st_mtime], read_file(path, since)]
        except OSError:
            continue
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    fd = os.open(cache_path + ".tmp", os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(kept, stream)
    os.replace(cache_path + ".tmp", cache_path)
    seen, totals = set(), {}
    for path in sorted(kept, key=lambda p: kept[p][0][1]):
        for id, (session, bucket, model, usd) in kept[path][1].items():
            if id in seen or bucket < since:
                continue
            seen.add(id)
            key = (session, bucket, model)
            totals[key] = totals.get(key, 0) + usd
    return [[*key, round(usd, 5)] for key, usd in sorted(totals.items())]


if __name__ == "__main__":
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    print(json.dumps({"filas": collect(os.path.join(base, "projects"), float(sys.argv[1]) if len(sys.argv) > 1 else 8,
                                       os.path.expanduser("~/.cache/nienfos-presupuesto/consumo.json"))}))
