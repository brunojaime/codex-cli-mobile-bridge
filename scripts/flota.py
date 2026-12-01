#!/usr/bin/env python3
"""flota — registro local de equipos asociados a este Bridge.

El registro vive fuera del repo, en ~/.config/codex-bridge/flota.json (permisos 600), y lo usan
la flota del Bridge (/fleet) y `relevo`. Sin registro el Bridge funciona solo, como siempre.

    flota listar                       equipos del registro (sin mostrar la clave)
    flota estado                       estado de cada equipo vía /fleet/status (con la clave)
    flota asociar NOMBRE --app-url URL --tailnet-bridge URL [--bridge URL ...] [opciones]
    flota quitar NOMBRE
    flota clave nueva | huella         genera la clave compartida o muestra su huella
    flota importar ARCHIVO.json        toma equipos y reglas de un JSON (conserva la clave)
    flota copiar NOMBRE [--ssh DEST]   copia el registro (con la clave) a otro equipo por ssh
    flota ruta                         dónde está el registro

La clave nunca se imprime: sólo su huella (sha256, 12 caracteres).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

KEY_HEADER = "X-Fleet-Key"


def registry_file() -> Path:
    return Path(os.environ.get("FLEET_REGISTRY")
                or os.environ.get("FLEET_HOSTS_FILE")
                or os.environ.get("RELEVO_HOSTS_FILE")
                or Path.home() / ".config" / "codex-bridge" / "flota.json")


def read() -> dict:
    path = registry_file()
    if not path.exists():
        return {"version": 3, "hosts": {}}
    return json.loads(path.read_text())


def write(data: dict) -> None:
    path = registry_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".flota-", suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def fingerprint(key: str | None) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12] if key else "—"


def self_name(hosts: dict) -> str | None:
    forced = os.environ.get("FLEET_SELF_HOST")
    if forced:
        return forced
    me = socket.gethostname().lower()
    return next((n for n, c in hosts.items()
                 if any(me == h.lower() for h in c.get("match_hostnames", []))), None)


# ------------------------------------------------------------------ comandos
def cmd_ruta(_args) -> int:
    path = registry_file()
    print(f"{path} ({'existe' if path.exists() else 'no existe: el Bridge funciona solo'})")
    return 0


def cmd_listar(args) -> int:
    data = read()
    hosts = data.get("hosts") or {}
    if args.json:
        safe = {k: v for k, v in data.items() if k != "fleet_key"}
        safe["fleet_key_fingerprint"] = fingerprint(data.get("fleet_key"))
        print(json.dumps(safe, indent=2, ensure_ascii=False))
        return 0
    if not hosts:
        print(f"Sin equipos asociados ({registry_file()}). Este Bridge funciona solo.")
        return 0
    me = self_name(hosts)
    order = (data.get("fleet") or {}).get("order") or list(hosts)
    confirm = set((data.get("fleet") or {}).get("confirm_hosts") or [])
    print(f"Registro: {registry_file()} · clave {fingerprint(data.get('fleet_key'))}")
    for name in order + [n for n in hosts if n not in order]:
        cfg = hosts.get(name)
        if not cfg:
            continue
        flags = [f for f, on in (("acá", name == me), ("pregunta antes", name in confirm),
                                 ("espejo", cfg.get("mirror")), ("deshabilitado", cfg.get("enabled") is False)) if on]
        print(f"- {name:8} {cfg.get('label', name):8} {cfg.get('tailnet_bridge') or '—'}"
              f"{'  [' + ', '.join(flags) + ']' if flags else ''}")
    return 0


def _status(url: str, key: str | None, socks: str | None) -> tuple[int, dict | str]:
    cmd = ["curl", "-sS", "-m", "10", "-w", "\n%{http_code}"]
    if socks:
        cmd += ["--socks5-hostname", socks]
    conf = None
    try:
        if key:
            fd, conf = tempfile.mkstemp(prefix="flota-", suffix=".curl")
            with os.fdopen(fd, "w") as fh:
                fh.write(f'header = "{KEY_HEADER}: {key}"\n')
            cmd += ["-K", conf]
        res = subprocess.run(cmd + [url.rstrip("/") + "/fleet/status"], capture_output=True, text=True,
                             timeout=15)
    finally:
        if conf:
            Path(conf).unlink(missing_ok=True)
    body, _, code = res.stdout.rpartition("\n")
    try:
        return int(code or 0), json.loads(body)
    except ValueError:
        return int(code or 0), (res.stderr or body).strip()[-120:]


def cmd_estado(_args) -> int:
    data = read()
    hosts = data.get("hosts") or {}
    if not hosts:
        print("Sin equipos asociados. Este Bridge funciona solo.")
        return 0
    me = self_name(hosts)
    socks = (hosts.get(me) or {}).get("socks5")
    worst = 0
    for name, cfg in hosts.items():
        url = ((cfg.get("bridges") or [None])[0] if name == me else None) or cfg.get("tailnet_bridge")
        if not url:
            print(f"- {name:8} sin URL")
            continue
        code, st = _status(url, data.get("fleet_key"), None if name == me else socks)
        if code == 200 and isinstance(st, dict):
            mem = (st.get("memory") or {}).get("available_pct")
            print(f"- {name:8} ok · {st.get('commit', '?')[:7]} · memoria libre {mem}% · "
                  f"{'cargado' if st.get('overloaded') else 'libre'}")
        elif code == 403:
            worst = 1
            print(f"- {name:8} rechaza la clave (no tiene el mismo registro)")
        elif code == 404:
            worst = 1
            print(f"- {name:8} responde, pero sin flota (sin registro o versión vieja)")
        else:
            worst = 1
            print(f"- {name:8} no responde ({code or st})")
    return worst


def cmd_asociar(args) -> int:
    data = read()
    hosts = data.setdefault("hosts", {})
    cfg = dict(hosts.get(args.nombre) or {})
    for field, value in (("label", args.label), ("app_url", args.app_url),
                         ("tailnet_bridge", args.tailnet_bridge), ("projects_root", args.projects_root),
                         ("landing_workspace", args.landing_workspace), ("socks5", args.socks5),
                         ("syncthing_device", args.syncthing), ("ssh", args.ssh)):
        if value is not None:
            cfg[field] = value
    if args.bridge:
        cfg["bridges"] = args.bridge
    if args.hostname:
        cfg["match_hostnames"] = args.hostname
    cfg.setdefault("label", args.nombre.capitalize())
    if not (cfg.get("tailnet_bridge") or cfg.get("bridges")):
        print("Falta --tailnet-bridge o --bridge", file=sys.stderr)
        return 2
    hosts[args.nombre] = cfg
    fleet = data.setdefault("fleet", {})
    order = fleet.setdefault("order", [])
    if args.nombre not in order:
        order.append(args.nombre)
    confirm = fleet.setdefault("confirm_hosts", [])
    if args.preguntar and args.nombre not in confirm:
        confirm.append(args.nombre)
    if args.no_preguntar and args.nombre in confirm:
        confirm.remove(args.nombre)
    if not data.get("fleet_key"):
        data["fleet_key"] = secrets.token_urlsafe(32)
        print(f"Clave de flota nueva (huella {fingerprint(data['fleet_key'])}).")
    write(data)
    print(f"Asociado «{args.nombre}». Copiá el registro a los demás equipos con `flota copiar`.")
    return 0


def cmd_quitar(args) -> int:
    data = read()
    if args.nombre not in (data.get("hosts") or {}):
        print(f"«{args.nombre}» no está en el registro", file=sys.stderr)
        return 1
    del data["hosts"][args.nombre]
    fleet = data.get("fleet") or {}
    for key in ("order", "confirm_hosts"):
        if args.nombre in (fleet.get(key) or []):
            fleet[key].remove(args.nombre)
    write(data)
    print(f"Quitado «{args.nombre}». Sigue teniendo la clave: si no es de confianza, "
          "`flota clave nueva` y volvé a copiar el registro a los demás.")
    return 0


def cmd_clave(args) -> int:
    data = read()
    if args.accion == "nueva":
        data["fleet_key"] = secrets.token_urlsafe(32)
        write(data)
        print(f"Clave nueva (huella {fingerprint(data['fleet_key'])}). Copiá el registro a todos los equipos.")
    else:
        print(fingerprint(data.get("fleet_key")))
    return 0


def cmd_importar(args) -> int:
    src = json.loads(Path(args.archivo).read_text())
    data = read()
    data["version"] = 3
    data["hosts"] = src["hosts"]
    if src.get("fleet"):
        data["fleet"] = src["fleet"]
    if src.get("fleet_key") and not data.get("fleet_key"):
        data["fleet_key"] = src["fleet_key"]
    data.setdefault("fleet_key", secrets.token_urlsafe(32))
    write(data)
    print(f"Importados {len(data['hosts'])} equipos en {registry_file()} · clave {fingerprint(data['fleet_key'])}")
    return 0


def cmd_copiar(args) -> int:
    data = read()
    cfg = (data.get("hosts") or {}).get(args.nombre) or {}
    dest = args.ssh or cfg.get("ssh")
    if not dest:
        print(f"Sin destino ssh para «{args.nombre}»: usá --ssh usuario@equipo", file=sys.stderr)
        return 2
    remote = ("umask 077 && mkdir -p ~/.config/codex-bridge && chmod 700 ~/.config/codex-bridge && "
              "cat > ~/.config/codex-bridge/.flota-nueva.json && "
              "mv ~/.config/codex-bridge/.flota-nueva.json ~/.config/codex-bridge/flota.json && "
              "chmod 600 ~/.config/codex-bridge/flota.json")
    res = subprocess.run(["ssh", "-o", "ConnectTimeout=10", dest, remote],
                         input=json.dumps(data, indent=2, ensure_ascii=False) + "\n", text=True)
    if res.returncode == 0:
        print(f"Registro copiado a {args.nombre} (clave {fingerprint(data.get('fleet_key'))}).")
    return res.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flota", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ruta").set_defaults(fn=cmd_ruta)
    p = sub.add_parser("listar")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_listar)
    sub.add_parser("estado").set_defaults(fn=cmd_estado)
    p = sub.add_parser("asociar")
    p.add_argument("nombre")
    p.add_argument("--label")
    p.add_argument("--app-url")
    p.add_argument("--tailnet-bridge", help="URL con la que los otros equipos llegan a su Bridge PROD")
    p.add_argument("--bridge", action="append", help="URL local de sus Bridges (la primera es PROD)")
    p.add_argument("--hostname", action="append", help="nombre de máquina (para reconocerse)")
    p.add_argument("--projects-root")
    p.add_argument("--landing-workspace")
    p.add_argument("--socks5")
    p.add_argument("--syncthing")
    p.add_argument("--ssh", help="destino ssh para `flota copiar`")
    p.add_argument("--preguntar", action="store_true", help="preguntar antes de usarlo (como la Lenovo)")
    p.add_argument("--no-preguntar", action="store_true")
    p.set_defaults(fn=cmd_asociar)
    p = sub.add_parser("quitar")
    p.add_argument("nombre")
    p.set_defaults(fn=cmd_quitar)
    p = sub.add_parser("clave")
    p.add_argument("accion", choices=["nueva", "huella"])
    p.set_defaults(fn=cmd_clave)
    p = sub.add_parser("importar")
    p.add_argument("archivo")
    p.set_defaults(fn=cmd_importar)
    p = sub.add_parser("copiar")
    p.add_argument("nombre")
    p.add_argument("--ssh")
    p.set_defaults(fn=cmd_copiar)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
