"""Los mensajes de los grupos tal como los guardó la cuenta que escucha, con sus audios, fotos y archivos. Sólo lectura, por ssh."""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

from backend.app.application.services.role_connectors import ConnectorError

ROOT = "~/Projects/codex-cli-mobile-bridge/.data/whatsapp_ingest"
MAX_FILE = 40 * 1024 * 1024
LIST = r'''
import json,os,sys
root,since=os.path.expanduser(sys.argv[1]),float(sys.argv[2])
inbox=os.path.join(root,"inbox"); os.listdir(inbox); rows=[]
keep=("message_id","group_id","group_subject","push_name","sender_role","sender_team_member","kind","text","received_at","whatsapp_timestamp","voice_note","original_filename","mime_type")
for base,dirs,files in os.walk(inbox):
    if "READY" not in files: continue
    dirs[:]=[]
    at=os.stat(os.path.join(base,"READY")).st_mtime
    if at<since: continue
    try: d=json.load(open(os.path.join(base,"message.json"),encoding="utf-8"))
    except (OSError,ValueError): continue
    if d.get("source")!="whatsapp-group": continue
    rows.append({k:d.get(k) for k in keep}|{"saved":at,"where":os.path.relpath(base,inbox),"files":sorted(f for f in files if f.split(".")[0] in ("audio-original","image-original","document-original","video-original","transcript"))})
rows.sort(key=lambda r:r["saved"])
print(json.dumps(rows[:500]))
'''
FETCH = r'''
import base64,json,os,sys
inbox=os.path.realpath(os.path.join(os.path.expanduser(sys.argv[1]),"inbox"))
base=os.path.realpath(os.path.join(inbox,sys.argv[2])); limit=int(sys.argv[3])
assert base.startswith(inbox+os.sep); out={}
for f in sorted(os.listdir(base)):
    p=os.path.join(base,f)
    if f.split(".")[0] in ("audio-original","image-original","document-original","video-original","transcript") and os.path.isfile(p) and os.path.getsize(p)<=limit:
        out[f]=base64.b64encode(open(p,"rb").read()).decode()
print(json.dumps(out))
'''


class GroupSource:
    """``equipo``: dónde vive la cuenta. «local»: en esta máquina, para los ensayos."""

    def __init__(self, config: dict) -> None:
        self._host, self._root = str(config.get("equipo") or "batata"), str(config.get("carpeta") or ROOT)

    def _run(self, script: str, *args: str, timeout: int = 60):
        if not re.fullmatch(r"[A-Za-z][\w.-]*", self._host) or any(not re.fullmatch(r"[\w~/.@+-]+", a) for a in (self._root, *args)):
            raise ConnectorError("configuracion", "La configuración de los grupos no es válida.")
        given = [self._root, *args]
        argv = [sys.executable, "-", *given] if self._host == "local" else [
            "ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", self._host, "python3 - " + " ".join(f"'{a}'" for a in given)]
        try:
            done = subprocess.run(argv, input=script, capture_output=True, text=True, timeout=timeout, check=False)
            return json.loads(done.stdout) if done.returncode == 0 else self._down()
        except (OSError, ValueError, subprocess.SubprocessError):
            return self._down()

    def _down(self):
        raise ConnectorError("sin_conexion", f"No pude leer los grupos en {self._host.capitalize()}: está apagada o no contesta.")

    def messages(self, since: float) -> list[dict]:
        """Los guardados desde ese momento (segundos), del más viejo al más nuevo."""
        return self._run(LIST, f"{since:.0f}")

    def files(self, where: str, into: Path) -> list[Path]:
        """Baja lo adjunto de un mensaje a ``into`` y devuelve lo que hay."""
        into.mkdir(parents=True, exist_ok=True, mode=0o700)
        out = []
        for name, data in self._run(FETCH, where, str(MAX_FILE), timeout=180).items():
            path = into / re.sub(r"[^\w.-]", "_", Path(name).name)
            path.write_bytes(base64.b64decode(data))
            path.chmod(0o600)
            out.append(path)
        return out
