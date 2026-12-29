"""El único camino a WhatsApp: pedirle a la cuenta de Codex (Batata) un aviso para una persona. El texto lo arma y lo controla ella.

La clave vive allá y no viaja; el pedido va por la entrada del comando, así el celular no aparece en la lista de procesos.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request

from backend.app.application.services.role_connectors import ConnectorError

REMOTE = r'''
import json,os,re,urllib.request,urllib.error
p=json.loads(PEDIDO)
env=open(os.path.expanduser("~/.private/whatsapp-outbound.env")).read()
key=re.search(r'^WHATSAPP_OUTBOUND_KEY="?([^"\n]+)"?$',env,re.M).group(1)
r=urllib.request.Request("http://127.0.0.1:8787"+p["path"],data=None if p["body"] is None else json.dumps(p["body"]).encode(),headers={"x-outbound-key":key,"content-type":"application/json"})
try: a=urllib.request.urlopen(r,timeout=100).read()
except urllib.error.HTTPError as e: a=e.read()
print(a.decode())
'''


def hint(email: str | None) -> str:
    """«br•••@gmail.com»: alcanza para saber qué cuenta usar y no regala el correo si el celular estaba mal."""
    user, _, host = (email or "").partition("@")
    return f"{user[:2]}•••@{host}" if user and re.fullmatch(r"[a-z0-9.-]{3,60}", host) and re.fullmatch(r"[^\s@()]+", user) else ""


class WhatsApp:
    def __init__(self, config: dict) -> None:
        self._host = str(config.get("equipo") or "batata")
        self._lab = os.environ.get("TESTERS_LAB_WHATSAPP")  # Ensayo: una cuenta simulada en esta máquina.

    def _call(self, path: str, body: dict | None = None) -> dict:
        try:
            if self._lab:
                request = urllib.request.Request(self._lab + path, None if body is None else json.dumps(body).encode(), {"x-outbound-key": "laboratorio", "content-type": "application/json"})
                try:
                    with urllib.request.urlopen(request, timeout=100) as answer:
                        out = answer.read()
                except urllib.error.HTTPError as exc:
                    out = exc.read()
            else:
                if not re.fullmatch(r"[A-Za-z][\w.-]*", self._host):
                    raise ValueError
                script = f"PEDIDO={json.dumps({'path': path, 'body': body})!r}\n{REMOTE}"
                done = subprocess.run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", self._host, "python3 -"], input=script, capture_output=True, text=True, timeout=120, check=False)
                out = done.stdout if done.returncode == 0 else ""
            value = json.loads(out)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise ConnectorError("sin_conexion", "La cuenta de WhatsApp de Codex no responde.") from None
        if not isinstance(value, dict):
            raise ConnectorError("respuesta", "La cuenta de WhatsApp respondió algo que no entiendo.")
        return value

    def status(self, ids: list[str] = ()) -> dict:
        value = self._call("/api/testers" + ("?" + "&".join(f"id={i}" for i in ids) if ids else ""))
        if "mode" not in value:
            raise ConnectorError("respuesta", "La cuenta de WhatsApp todavía no sabe avisar a testers.")
        return value

    def mode(self, mode: str) -> None:
        if self._call("/api/testers/modo", {"mode": mode}).get("mode") != mode:
            raise ConnectorError("respuesta", "La cuenta de WhatsApp no aceptó el cambio de modo.")

    def send(self, row: dict) -> dict:
        return self._call("/api/testers/enviar", {"id": row["id"], "phone": row["phone"], "app": {"package": row["package"], "name": row["app"]},
                                                  "hint": hint(row["email"]), "retry": bool(row["retry"])})


class ReplyDesk(WhatsApp):
    """Los textos para un grupo de cliente: se dejan, se retiran y se pregunta qué pasó. Aprobarlos sólo lo hace Bruno, en su chat (docs/grupos-clientes.md)."""

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._lab = os.environ.get("CASOS_LAB_WHATSAPP")

    def offer(self, reply: dict) -> None:
        if self._call("/api/respuestas", reply).get("status") not in ("recibida", "ya_estaba"):
            raise ConnectorError("respuesta", "La cuenta de WhatsApp no aceptó el texto para el grupo.")

    def withdraw(self, id: str) -> None:
        self._call("/api/respuestas/retirar", {"id": id})

    def status(self) -> list[dict]:  # type: ignore[override]
        rows = self._call("/api/respuestas").get("replies")
        if not isinstance(rows, list):
            raise ConnectorError("respuesta", "La cuenta de WhatsApp todavía no sabe ofrecer respuestas para un grupo.")
        return rows
