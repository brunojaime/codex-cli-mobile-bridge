"""«Mostrar»: pedidos de muestra hechos desde el front, sin IA hasta enviar.

Flujo (decisión de Bruno, 13/12/2026):
- El front elige a quién (mostrame / mostranos / mostrale) y cómo (formas) y
  crea el pedido. El Bridge le manda al agente del chat una instrucción fija.
- El agente prepara la muestra y la entrega (``deliver``) con su token.
- Mostrame: se envía a Bruno por WhatsApp y queda en el chat.
- Mostranos / Mostrale: primero se le muestra a Bruno (WhatsApp + chat) con
  «Aprobar». Cada iteración crea una versión nueva y la anterior queda
  reemplazada. Sólo al aprobar se envía al cliente (correo y grupo de WhatsApp
  del proyecto, según lo configurado).
"""

from __future__ import annotations

import base64
import fcntl
import json
import mimetypes
import secrets
import smtplib
import sqlite3
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Any

AUDIENCES: dict[str, str] = {
    "me": "Mostrame",
    "both": "Mostranos",
    "client": "Mostrale",
}

# id → (nombre, qué tiene que preparar el agente, audiencias, sólo a medida)
FORMS: dict[str, tuple[str, str, frozenset[str], bool]] = {
    "parte": ("Parte", "Parte de tarea con nienfos-parte (resumen, capturas, GIF, link y qué quedó sin comprobar).", frozenset({"me"}), False),
    "guia": ("Guía", "Guía paso a paso con capturas de DEV y la marca roja de dónde tocar.", frozenset({"me", "both", "client"}), False),
    "video": ("Video", "Video corto del recorrido real en DEV (skill local-feature-videos).", frozenset({"me", "both", "client"}), False),
    "tutorial": ("Tutorial", "Tutorial para la biblioteca de tutoriales de la app (@nienfos/tutorials). Sólo proyectos a medida.", frozenset({"me", "both", "client"}), True),
    "novedad": ("Novedad", "Novedad dentro de la app con capturas recuadradas. Sólo proyectos a medida. Dejala preparada, no la actives.", frozenset({"me", "both", "client"}), True),
    "probar": ("Probar", "Link directo a la pantalla en DEV o QA, con el rol y cómo entrar.", frozenset({"me", "both", "client"}), False),
    "recorrido": ("Recorrido", "Recorrido guiado sobre los botones reales. Si la app todavía no lo tiene, decilo y ofrecé la forma más cercana.", frozenset({"me", "both", "client"}), False),
    "demo": ("Demo", "Acceso con datos de ejemplo. Si la app todavía no lo tiene, decilo y ofrecé la forma más cercana.", frozenset({"me", "both", "client"}), False),
    "whatsapp": ("WhatsApp", "Texto corto para WhatsApp con el GIF o el link.", frozenset({"me", "both", "client"}), False),
    "antes_despues": ("Antes y después", "Dos capturas lado a lado: antes y después.", frozenset({"me", "both", "client"}), False),
}

MAX_FILES = 10
MAX_FILE_BYTES = 16 * 1024 * 1024
FINAL_STATUSES = {"delivered", "sent", "send_failed"}


class ShowRequestError(ValueError):
    pass


class ShowRequestMissing(ShowRequestError):
    pass


class ShowRequestConflict(ShowRequestError):
    pass


class ShowRequestForbidden(ShowRequestError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _mask_email(value: str) -> str:
    local, _, domain = value.partition("@")
    return f"{local[:1]}…@{domain}" if domain else "…"


@dataclass
class DeliveryResult:
    channel: str
    status: str  # sent | failed | skipped
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"channel": self.channel, "status": self.status, "detail": self.detail}


class WhatsAppOutbound:
    """Cliente del servicio de WhatsApp (services/whatsapp_ingest, /api/outbound)."""

    def __init__(self, url: str | None, key: str | None, *, timeout: float = 60.0) -> None:
        self.url = (url or "").rstrip("/")
        self.key = key or ""
        self.timeout = timeout
        self._targets: tuple[float, dict[str, Any]] | None = None

    @property
    def configured(self) -> bool:
        return bool(self.url and self.key)

    def _call(self, method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        request = urllib.request.Request(
            f"{self.url}{path}",
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"content-type": "application/json", "x-outbound-key": self.key},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                body = json.loads(exc.read() or b"{}")
            except json.JSONDecodeError:
                body = {}
            return exc.code, body

    def targets(self) -> dict[str, Any] | None:
        if not self.configured:
            return None
        cached = self._targets
        if cached and time.monotonic() - cached[0] < 60:
            return cached[1]
        try:
            status, body = self._call("GET", "/api/outbound/targets")
        except (urllib.error.URLError, TimeoutError, OSError):
            return None
        if status != 200:
            return None
        self._targets = (time.monotonic(), body)
        return body

    def send(self, *, to: Any, text: str, documents: list[dict[str, str]], key: str) -> DeliveryResult:
        channel = "whatsapp_bruno" if to == "bruno" else "whatsapp_group"
        if not self.configured:
            return DeliveryResult(channel, "skipped", "WhatsApp sin configurar (SHOW_WHATSAPP_URL / SHOW_WHATSAPP_KEY)")
        try:
            status, body = self._call("POST", "/api/outbound", {"to": to, "text": text, "documents": documents, "idempotencyKey": key})
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return DeliveryResult(channel, "failed", f"Servicio de WhatsApp no responde ({type(exc).__name__})")
        if status == 200:
            return DeliveryResult(channel, "sent", str(body.get("target") or ""))
        return DeliveryResult(channel, "failed", str(body.get("error") or f"HTTP {status}"))


class EmailOutbound:
    def __init__(self, *, sender: str | None, host: str | None, port: int, username: str | None,
                 password: str | None, implicit_tls: bool, timeout: float = 20.0) -> None:
        self.sender = (sender or "").strip()
        self.host = (host or "").strip()
        self.port = port
        self.username = username
        self.password = password
        self.implicit_tls = implicit_tls
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.sender and self.host and self.username and self.password)

    def send(self, *, to: list[str], subject: str, text: str, files: list[tuple[str, bytes, str]]) -> DeliveryResult:
        if not self.configured:
            return DeliveryResult("email", "skipped", "Correo sin configurar (SHOW_EMAIL_*)")
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = ", ".join(to)
        message["Subject"] = subject
        message["Date"] = formatdate(localtime=False, usegmt=True)
        message["Message-ID"] = make_msgid(domain=self.sender.partition("@")[2] or None)
        message.set_content(text)
        for name, data, mime in files:
            maintype, _, subtype = mime.partition("/")
            message.add_attachment(data, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=name)
        try:
            smtp_class = smtplib.SMTP_SSL if self.implicit_tls else smtplib.SMTP
            with smtp_class(self.host, self.port, timeout=self.timeout) as smtp:
                if not self.implicit_tls:
                    smtp.starttls()
                smtp.login(self.username or "", self.password or "")
                refused = smtp.send_message(message)
        except Exception as exc:  # noqa: BLE001 - se informa sin credenciales
            detail = str(exc).replace(self.password or "\0", "***")
            return DeliveryResult("email", "failed", detail[:200])
        if refused:
            return DeliveryResult("email", "failed", f"Rechazados: {len(refused)}")
        return DeliveryResult("email", "sent", ", ".join(_mask_email(item) for item in to))


class ShowRequestService:
    def __init__(
        self,
        message_service: Any,
        db_path: Path,
        *,
        targets_file: Path,
        whatsapp: WhatsAppOutbound,
        email: EmailOutbound,
        api_base_url: str,
        submit: Callable[..., Any] | None = None,
    ) -> None:
        self.message_service = message_service
        self.db_path = Path(db_path)
        self.targets_file = Path(targets_file)
        self.whatsapp = whatsapp
        self.email = email
        self.api_base_url = api_base_url.rstrip("/")
        self._submit = submit or message_service.submit_message
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS show_requests (
                  id TEXT PRIMARY KEY, session_id TEXT NOT NULL, workspace_path TEXT,
                  project TEXT, audience TEXT NOT NULL, forms TEXT NOT NULL, note TEXT,
                  token TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS show_requests_session ON show_requests(session_id);
                CREATE TABLE IF NOT EXISTS show_versions (
                  request_id TEXT NOT NULL, version INTEGER NOT NULL, summary TEXT NOT NULL,
                  files TEXT NOT NULL, links TEXT NOT NULL, status TEXT NOT NULL,
                  bruno_delivery TEXT, client_delivery TEXT, created_at TEXT NOT NULL,
                  approved_at TEXT, PRIMARY KEY (request_id, version)
                );
                """
            )

    # ---- persistencia ----------------------------------------------------
    @contextmanager
    def _db(self):
        lock_path = self.db_path.with_suffix(".lock")
        with open(lock_path, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            db = sqlite3.connect(self.db_path)
            db.row_factory = sqlite3.Row
            try:
                yield db
                db.commit()
            finally:
                db.close()
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _row(self, db: sqlite3.Connection, request_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM show_requests WHERE id = ?", (request_id,)).fetchone()
        if row is None:
            raise ShowRequestMissing("Pedido inexistente.")
        return row

    def _public(self, db: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        versions = [
            {
                "version": v["version"],
                "summary": v["summary"],
                "files": json.loads(v["files"]),
                "links": json.loads(v["links"]),
                "status": v["status"],
                "brunoDelivery": json.loads(v["bruno_delivery"] or "[]"),
                "clientDelivery": json.loads(v["client_delivery"] or "[]"),
                "createdAt": v["created_at"],
                "approvedAt": v["approved_at"],
            }
            for v in db.execute(
                "SELECT * FROM show_versions WHERE request_id = ? ORDER BY version", (row["id"],)
            )
        ]
        forms = json.loads(row["forms"])
        return {
            "id": row["id"],
            "sessionId": row["session_id"],
            "project": row["project"],
            "audience": row["audience"],
            "audienceLabel": AUDIENCES[row["audience"]],
            "forms": forms,
            "formLabels": [FORMS[f][0] for f in forms if f in FORMS],
            "note": row["note"] or "",
            "status": row["status"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "versions": versions,
            "latest": versions[-1] if versions else None,
            "needsApproval": row["status"] == "awaiting_approval",
        }

    # ---- configuración de destinos ----------------------------------------
    def _targets(self) -> dict[str, Any]:
        try:
            data = json.loads(self.targets_file.read_text())
        except (OSError, json.JSONDecodeError):
            return {}
        projects = data.get("projects") if isinstance(data, dict) else None
        return projects if isinstance(projects, dict) else {}

    def _client_target(self, project: str | None) -> dict[str, Any]:
        entry = self._targets().get(project or "", {}) if project else {}
        emails = [e for e in entry.get("emails", []) if isinstance(e, str) and "@" in e]
        return {"clientName": entry.get("clientName") or project or "", "emails": emails}

    def channels(self, project: str | None) -> dict[str, Any]:
        targets = self.whatsapp.targets()
        whatsapp_ok = targets is not None
        group = bool(whatsapp_ok and project and project in (targets.get("projects") or {}))
        client = self._client_target(project)
        missing: list[str] = []
        if not self.whatsapp.configured:
            missing.append("WhatsApp: falta SHOW_WHATSAPP_URL / SHOW_WHATSAPP_KEY en el Bridge")
        elif not whatsapp_ok:
            missing.append("WhatsApp: el servicio no responde")
        elif not group:
            missing.append("WhatsApp: el proyecto no tiene grupo vinculado")
        if not client["emails"]:
            missing.append("Correo: el proyecto no tiene correos del cliente en show-targets")
        if not self.email.configured:
            missing.append("Correo: falta la cuenta de envío (SHOW_EMAIL_*)")
        return {
            "bruno": {"whatsapp": self.whatsapp.configured and whatsapp_ok, "chat": True},
            "client": {
                "name": client["clientName"],
                "email": [_mask_email(e) for e in client["emails"]] if self.email.configured else [],
                "whatsappGroup": group,
            },
            "missing": missing,
        }

    def options(self, session_id: str) -> dict[str, Any]:
        session = self.message_service.get_session(session_id)
        project = getattr(session, "workspace_name", None)
        return {
            "project": project,
            "audiences": [{"id": k, "label": v} for k, v in AUDIENCES.items()],
            "forms": [
                {"id": k, "label": v[0], "audiences": sorted(v[2]), "onlyCustomProjects": v[3]}
                for k, v in FORMS.items()
            ],
            "channels": self.channels(project),
        }

    # ---- pedido -------------------------------------------------------------
    def _instruction(self, request_id: str, token: str, audience: str, forms: list[str], note: str) -> str:
        lines = [
            f"[Bridge · Mostrar {request_id}] {AUDIENCES[audience]}: "
            + ", ".join(FORMS[f][0] for f in forms) + ".",
        ]
        if note:
            lines.append(f"Qué mostrar: {note}")
        else:
            lines.append("Qué mostrar: lo último que trabajamos en este chat.")
        lines.append("Prepará:")
        lines += [f"- {FORMS[f][0]}: {FORMS[f][1]}" for f in forms]
        lines.append(
            f"Guardá los archivos dentro del proyecto, en docs/mostrar/{request_id}/. "
            "Usá DEV o QA con datos de prueba, nunca datos de personas reales."
        )
        if audience == "me":
            lines.append("Es para Bruno: puede llevar detalle técnico y lo que quedó sin comprobar.")
        else:
            lines.append(
                "Es para el cliente: con su marca, sin nada interno, sin jerga ni datos de prueba que confundan. "
                "Primero lo ve Bruno; al cliente se le envía recién cuando Bruno aprieta «Aprobar». "
                "No le envíes nada al cliente vos."
            )
        lines.append(
            "Cuando esté listo, entregalo con este comando (summary: dos o tres líneas para Bruno; "
            "files: rutas relativas al proyecto, hasta 10, 16 MB cada una; links: https opcionales):"
        )
        lines.append(
            f"curl -sS -X POST {self.api_base_url}/show-requests/{request_id}/deliver "
            f"-H 'content-type: application/json' -H 'x-show-token: {token}' "
            "-d '{\"summary\": \"…\", \"files\": [\"docs/mostrar/"
            f"{request_id}/…\"], \"links\": []}}'"
        )
        lines.append("Si el comando falla, decilo en tu respuesta con el error; no lo saltees.")
        return "\n".join(lines)

    def create(self, *, session_id: str, audience: str, forms: list[str], note: str = "") -> dict[str, Any]:
        if audience not in AUDIENCES:
            raise ShowRequestError("Audiencia inválida.")
        clean = [f for f in dict.fromkeys(forms) if f in FORMS]
        if not clean or len(clean) != len(forms):
            raise ShowRequestError("Elegí al menos una forma válida.")
        invalid = [FORMS[f][0] for f in clean if audience not in FORMS[f][2]]
        if invalid:
            raise ShowRequestError(f"No disponible para {AUDIENCES[audience]}: {', '.join(invalid)}.")
        note = (note or "").strip()[:2000]
        session = self.message_service.get_session(session_id)
        if session is None:
            raise ShowRequestMissing("Chat inexistente.")
        request_id = uuid.uuid4().hex[:12]
        token = secrets.token_urlsafe(24)
        now = _now()
        with self._db() as db:
            db.execute(
                "INSERT INTO show_requests VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (request_id, session_id, getattr(session, "workspace_path", None),
                 getattr(session, "workspace_name", None), audience, json.dumps(clean), note,
                 token, "working", now, now),
            )
        display = f"{AUDIENCES[audience]} · {', '.join(FORMS[f][0] for f in clean)}"
        if note:
            display += f"\n{note}"
        self._submit(
            display,
            session_id=session_id,
            execution_message=self._instruction(request_id, token, audience, clean, note),
        )
        return self.get(request_id)

    def get(self, request_id: str) -> dict[str, Any]:
        with self._db() as db:
            return self._public(db, self._row(db, request_id))

    def list(self, session_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM show_requests WHERE session_id = ? ORDER BY created_at DESC LIMIT 20",
                (session_id,),
            ).fetchall()
            return [self._public(db, row) for row in rows]

    def pending_reminder(self, session_id: str | None) -> str | None:
        """Nota para el agente cuando Bruno sigue iterando un pedido sin aprobar."""
        if not session_id:
            return None
        with self._db() as db:
            row = db.execute(
                "SELECT id, token FROM show_requests WHERE session_id = ? AND status IN ('working','awaiting_approval') "
                "AND audience != 'me' ORDER BY created_at DESC LIMIT 1",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        return (
            f"[Bridge · Mostrar {row['id']}] Hay una muestra para el cliente esperando la aprobación de Bruno. "
            "Si este mensaje cambia lo que se muestra, al terminar volvé a entregarla con el mismo comando "
            f"(x-show-token: {row['token']}); queda como versión nueva para aprobar."
        )

    # ---- entrega del agente ---------------------------------------------------
    def _read_files(self, workspace: str | None, files: list[str]) -> list[tuple[str, str, bytes, str]]:
        if len(files) > MAX_FILES:
            raise ShowRequestError(f"Hasta {MAX_FILES} archivos.")
        if files and not workspace:
            raise ShowRequestError("El chat no tiene proyecto: no se pueden adjuntar archivos.")
        root = Path(workspace or ".").resolve()
        out = []
        for rel in files:
            path = (root / rel).resolve()
            if root not in path.parents or not path.is_file():
                raise ShowRequestError(f"Archivo inválido: {rel}")
            size = path.stat().st_size
            if size == 0 or size > MAX_FILE_BYTES:
                raise ShowRequestError(f"Tamaño inválido: {rel}")
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            out.append((str(path.relative_to(root)), path.name, path.read_bytes(), mime))
        return out

    @staticmethod
    def _documents(files: list[tuple[str, str, bytes, str]]) -> list[dict[str, str]]:
        return [
            {"filename": name, "mimetype": mime, "base64": base64.b64encode(data).decode()}
            for _, name, data, mime in files
        ]

    def deliver(self, request_id: str, token: str | None, *, summary: str, files: list[str], links: list[str]) -> dict[str, Any]:
        summary = (summary or "").strip()
        if not summary or len(summary) > 1500:
            raise ShowRequestError("El resumen es obligatorio (hasta 1500 caracteres).")
        links = [link for link in links if isinstance(link, str)]
        if any(not link.startswith("https://") for link in links) or len(links) > 10:
            raise ShowRequestError("Los links tienen que ser https (hasta 10).")
        with self._db() as db:
            row = self._row(db, request_id)
            if not token or not secrets.compare_digest(token, row["token"]):
                raise ShowRequestForbidden("Token inválido.")
            if row["status"] in {"sent", "sending"}:
                raise ShowRequestConflict("El pedido ya se envió; pedí uno nuevo desde el front.")
            read = self._read_files(row["workspace_path"], files)
            version = (db.execute("SELECT COALESCE(MAX(version),0) FROM show_versions WHERE request_id = ?", (request_id,)).fetchone()[0]) + 1
            db.execute("UPDATE show_versions SET status = 'superseded' WHERE request_id = ? AND status = 'pending'", (request_id,))
            needs_approval = row["audience"] != "me"
            db.execute(
                "INSERT INTO show_versions (request_id, version, summary, files, links, status, created_at) VALUES (?,?,?,?,?,?,?)",
                (request_id, version, summary, json.dumps([r[0] for r in read]), json.dumps(links),
                 "pending" if needs_approval else "delivered", _now()),
            )
            audience, project, forms = row["audience"], row["project"], json.loads(row["forms"])
        # A Bruno siempre: WhatsApp (si está configurado) + el chat (tarjeta).
        header = f"{project or 'Bridge'} · {AUDIENCES[audience]} · {', '.join(FORMS[f][0] for f in forms)}"
        if needs_approval:
            header += f"\nVersión {version} para aprobar. Al cliente se le envía cuando aprietes «Aprobar» en el chat."
        text = "\n".join([header, "", summary, *links])
        result = self.whatsapp.send(to="bruno", text=text, documents=self._documents(read), key=f"show-{request_id}-v{version}-bruno")
        status = "awaiting_approval" if needs_approval else ("delivered" if result.status != "failed" else "send_failed")
        with self._db() as db:
            db.execute(
                "UPDATE show_versions SET bruno_delivery = ? WHERE request_id = ? AND version = ?",
                (json.dumps([result.to_dict(), {"channel": "chat", "status": "sent", "detail": ""}]), request_id, version),
            )
            db.execute("UPDATE show_requests SET status = ?, updated_at = ? WHERE id = ?", (status, _now(), request_id))
        return self.get(request_id)

    # ---- aprobación -----------------------------------------------------------
    def approve(self, request_id: str, version: int) -> dict[str, Any]:
        with self._db() as db:
            row = self._row(db, request_id)
            if row["audience"] == "me":
                raise ShowRequestConflict("Un «Mostrame» no se aprueba.")
            latest = db.execute(
                "SELECT * FROM show_versions WHERE request_id = ? ORDER BY version DESC LIMIT 1", (request_id,)
            ).fetchone()
            if latest is None:
                raise ShowRequestConflict("Todavía no hay nada para aprobar.")
            if latest["version"] != version:
                raise ShowRequestConflict("Hay una versión más nueva: revisala antes de aprobar.")
            if latest["status"] == "approved":
                return self._public(db, row)
            if latest["status"] != "pending":
                raise ShowRequestConflict("Esta versión no está para aprobar.")
            db.execute(
                "UPDATE show_versions SET status = 'approved', approved_at = ? WHERE request_id = ? AND version = ?",
                (_now(), request_id, version),
            )
            db.execute("UPDATE show_requests SET status = 'sending', updated_at = ? WHERE id = ?", (_now(), request_id))
            project, workspace = row["project"], row["workspace_path"]
            summary, files, links = latest["summary"], json.loads(latest["files"]), json.loads(latest["links"])
        try:
            read = self._read_files(workspace, files)
        except ShowRequestError as exc:
            with self._db() as db:
                db.execute(
                    "UPDATE show_versions SET client_delivery = ? WHERE request_id = ? AND version = ?",
                    (json.dumps([DeliveryResult("files", "failed", str(exc)).to_dict()]), request_id, version),
                )
                db.execute("UPDATE show_requests SET status = 'send_failed', updated_at = ? WHERE id = ?", (_now(), request_id))
            return self.get(request_id)
        client = self._client_target(project)
        text = "\n".join([summary, *links])
        results: list[DeliveryResult] = []
        if client["emails"]:
            results.append(self.email.send(
                to=client["emails"],
                subject=f"{client['clientName'] or project}: novedades",
                text=text,
                files=[(name, data, mime) for _, name, data, mime in read],
            ))
        else:
            results.append(DeliveryResult("email", "skipped", "Sin correos del cliente configurados"))
        targets = self.whatsapp.targets()
        if targets is not None and project in (targets.get("projects") or {}):
            results.append(self.whatsapp.send(
                to={"project": project}, text=text, documents=self._documents(read),
                key=f"show-{request_id}-v{version}-group",
            ))
        else:
            results.append(DeliveryResult("whatsapp_group", "skipped", "El proyecto no tiene grupo de WhatsApp disponible"))
        sent = any(r.status == "sent" for r in results)
        with self._db() as db:
            db.execute(
                "UPDATE show_versions SET client_delivery = ? WHERE request_id = ? AND version = ?",
                (json.dumps([r.to_dict() for r in results]), request_id, version),
            )
            db.execute(
                "UPDATE show_requests SET status = ?, updated_at = ? WHERE id = ?",
                ("sent" if sent else "send_failed", _now(), request_id),
            )
        return self.get(request_id)

    def retry_after_failure(self, request_id: str) -> dict[str, Any]:
        """Tras configurar un canal, vuelve a dejar la última versión para aprobar."""
        with self._db() as db:
            row = self._row(db, request_id)
            if row["status"] != "send_failed" or row["audience"] == "me":
                raise ShowRequestConflict("Sólo se reintenta un envío al cliente que falló.")
            db.execute(
                "UPDATE show_versions SET status = 'pending' WHERE request_id = ? AND version = (SELECT MAX(version) FROM show_versions WHERE request_id = ?)",
                (request_id, request_id),
            )
            db.execute("UPDATE show_requests SET status = 'awaiting_approval', updated_at = ? WHERE id = ?", (_now(), request_id))
            return self._public(db, self._row(db, request_id))
