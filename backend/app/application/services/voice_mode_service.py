"""Modo voz: Bruno habla, un rol responde con su propia voz.

Cada rol tiene una sesión persistente del Bridge. La primera palabra del audio
elige el rol («Tesorero, ¿cuánto nos debe…?»). Si no nombra a nadie se sigue con
el rol de la última charla reciente, después se deduce por el tema y, si nada
coincide, atiende el Encargado.

Para que el contexto no crezca sin fin, cuando un rol pasa dos horas sin charla
su sesión se cierra con un resumen (lo último con detalle, lo anterior apretado)
y la siguiente charla arranca en una sesión nueva con ese resumen. Mientras el
agente trabaja, un modelo rápido contesta al instante un acuse corto.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from uuid import uuid4

DEFAULT_ROLE_ID = "encargado"
CONTINUITY_WINDOW = timedelta(minutes=15)
IDLE_ROTATION = timedelta(hours=2)
SUMMARY_MESSAGES = 16
SUMMARY_MESSAGE_CHARS = 1500
QUICK_TIMEOUT_SECONDS = 8.0
SUMMARY_TIMEOUT_SECONDS = 45.0

QuickModel = Callable[[str, str, float], str | None]


@dataclass(frozen=True, slots=True)
class VoiceRole:
    id: str
    name: str
    voice: str
    color_hex: str
    summary: str
    brief: str
    aliases: tuple[str, ...] = ()
    keywords: tuple[str, ...] = field(default_factory=tuple)


VOICE_ROLES: tuple[VoiceRole, ...] = (
    VoiceRole(
        id="encargado",
        name="Encargado",
        voice="es-AR-TomasNeural",
        color_hex="#4F8DFD",
        summary="Proyectos de clientes: delega cada pedido en el chat del proyecto y te avisa.",
        brief=(
            "Sos el Encargado de Nienfos. Te ocupás de los clientes ya firmados y "
            "sus aplicaciones, pero no hacés vos el trabajo de un proyecto: lo "
            "delegás en un chat de ese proyecto, esperás y le contás a Bruno cómo "
            "terminó. Si algo sirve para todas las apps, va a la Ingeniera; "
            "si es plata, al Tesorero; si es venta o un prospecto, a la Vendedora."
        ),
        aliases=("encargada", "encargao", "el encargado"),
        keywords=(),
    ),
    VoiceRole(
        id="vendedora",
        name="Vendedora",
        voice="es-AR-ElenaNeural",
        color_hex="#F2668B",
        summary="Ventas y clientes sin código: prospectos, WhatsApp, Instagram, reuniones.",
        brief=(
            "Sos la Vendedora de Nienfos, sin tocar código (como Mariano). Te "
            "ocupás de prospectos por conquistar, conversaciones y WhatsApp de "
            "clientes, Instagram y redes, reuniones y seguimiento. Los precios los "
            "pedís al Tesorero. Nunca mandes mensajes a terceros sin el sí de Bruno."
        ),
        aliases=("vendedor", "vendedoras", "ventas"),
        keywords=(
            "whatsapp", "instagram", "prospecto", "prospectos", "reunion",
            "reuniones", "venta", "ventas", "respondieron", "respondio", "redes",
        ),
    ),
    VoiceRole(
        id="tesorero",
        name="Tesorero",
        voice="es-UY-MateoNeural",
        color_hex="#2FBF71",
        summary="La plata: Gestión, cobros, deudas, facturas y precios.",
        brief=(
            "Sos el Tesorero de Nienfos. Te ocupás de la plata: Gestión, cobros, "
            "deudas, facturas, presupuestos y precios, pagos a Nienfos. No hablás "
            "con clientes (eso es de la Vendedora). Cobros reales, facturas con CAE "
            "en producción o cualquier movimiento de dinero requieren el sí de Bruno."
        ),
        aliases=("tesorera", "tesoreria", "tesoro"),
        keywords=(
            "cobro", "cobros", "cobrar", "factura", "facturas", "deuda", "deudas",
            "debe", "deben", "pago", "pagos", "plata", "precio", "precios",
            "presupuesto", "gestion",
        ),
    ),
    VoiceRole(
        id="ingeniera",
        name="Ingeniera",
        voice="es-UY-ValentinaNeural",
        color_hex="#B57BFF",
        summary="Plataforma interna: SDK, front y back comunes, Bridge; desarrolla y prueba.",
        brief=(
            "Sos la Ingeniera de Nienfos. Te ocupás de la plataforma interna: el "
            "SDK, front y back comunes, la fábrica de apps, el Bridge y cambios que "
            "afectan a todas las aplicaciones. Desarrollás y probás. Los cambios "
            "de un solo cliente son del Encargado."
        ),
        aliases=("ingeniero", "ingenieria", "ingenieras"),
        keywords=("sdk", "plataforma", "bridge", "fabrica", "paquete", "paquetes"),
    ),
)

VOICE_RULES = (
    "Bruno te habla por voz desde el celular, quizás manejando, y tu respuesta se "
    "va a escuchar en voz alta. Respondé en una a tres frases cortas, en "
    "castellano rioplatense, como en una charla. Nada de markdown, listas, "
    "rutas de archivos, código, URLs ni identificadores largos. Si la tarea "
    "lleva tiempo, hacela y al final contá el resultado en una frase. Todo lo "
    "que escribas se lee en voz alta, también el texto entre herramientas: no "
    "narres pasos técnicos, escribí sólo frases que le sirvan. Ya le avisaron "
    "que recibiste el pedido: no arranques con «dale, me fijo». Si necesitás "
    "su OK (producción, mensajes a terceros, plata real), preguntale sí o no y "
    "esperá."
)

DELEGATION_RULES = (
    "Delegación: si Bruno pide un cambio o una tarea en un proyecto, no lo hagas "
    "vos. Delegalo con una sola llamada: curl -s -X POST {bridge_url}/voice/delegations "
    "-H 'Content-Type: application/json' -d '{{\"project\": \"<carpeta del "
    "proyecto>\", \"request\": \"<pedido completo con todo lo que dijo>\", "
    "\"role\": \"{role_id}\"}}' y contale en una frase que se lo pasaste. Si va al mismo trabajo de un chat "
    "ya abierto, usá POST {bridge_url}/voice/delegations/<id>/message con "
    "{{\"text\": \"...\"}}. Para saber cómo va algo leé el tablero con "
    "GET {bridge_url}/voice/board, sin escribirle al chat del proyecto."
)

QUICK_ACK_SYSTEM = (
    "Sos {name} de Nienfos y Bruno te habla por voz desde el auto. Mientras "
    "otro agente hace el trabajo real, vos contestás al instante un acuse de "
    "recibo de 4 a 12 palabras en castellano rioplatense que muestre que "
    "entendiste el pedido (por ejemplo «Dale, me fijo cómo viene Peloteo»). "
    "Nunca inventes datos, estados ni resultados, y nunca digas que ya "
    "mandás, publicás o cobrás algo: decí que lo mirás o lo preparás. Si "
    "Bruno sólo agradece, "
    "saluda o dice ok, respondé exactamente un guion: -. Tu salida se lee en "
    "voz alta tal cual: sólo la frase, sin comillas ni explicaciones."
)

SUMMARY_SYSTEM = (
    "Resumís una charla por voz entre Bruno y {name} de Nienfos para que una "
    "sesión nueva la continúe sin releerla. Escribí en castellano, en texto "
    "plano y sin markdown, hasta 250 palabras, con dos partes: «Lo último:» "
    "con detalle de los temas recientes, qué se pidió, qué se hizo o probó, "
    "decisiones, promesas y pendientes con nombres de proyectos; y «Antes:» "
    "con lo anterior muy apretado, sólo lo que siga vigente. No inventes nada."
)



def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


_WORD = re.compile(r"[a-z0-9ñ]+")


def role_by_id(role_id: str | None) -> VoiceRole | None:
    return next((role for role in VOICE_ROLES if role.id == role_id), None)


def detect_named_role(transcript: str) -> tuple[VoiceRole | None, str]:
    """Return the role named at the start of the transcript and the rest."""
    stripped = transcript.strip()
    words = list(_WORD.finditer(_normalize(stripped)))
    if not words:
        return None, stripped
    # Look at the first three words: «Che, Tesorero, …» / «Hola Vendedora …».
    for word_match in words[:3]:
        word = word_match.group(0)
        for role in VOICE_ROLES:
            candidates = (_normalize(role.name), *(_normalize(a) for a in role.aliases))
            if word in candidates or difflib.get_close_matches(
                word, candidates, n=1, cutoff=0.8
            ):
                rest = stripped[word_match.end():].lstrip(" ,.:;!?-")
                return role, rest or stripped
    return None, stripped


def infer_role_by_topic(transcript: str) -> VoiceRole | None:
    words = set(_WORD.findall(_normalize(transcript)))
    best: tuple[int, VoiceRole] | None = None
    for role in VOICE_ROLES:
        # Platform words weigh more: «el SDK de pagos» is engineering work.
        weight = 2 if role.id == "ingeniera" else 1
        score = weight * len(words.intersection(role.keywords))
        if score and (best is None or score > best[0]):
            best = (score, role)
    return best[1] if best else None


@dataclass(slots=True)
class VoiceTurn:
    role: VoiceRole
    role_source: str  # named | selected | continued | notice | project | topic | default
    transcript: str
    message: str
    session_id: str
    job_id: str
    delegation_action: str | None = None
    delegation_id: str | None = None


class VoiceModeService:
    def __init__(
        self,
        *,
        message_service,
        transcribe: Callable[..., str],
        state_path: str,
        role_workspaces: dict[str, str] | None = None,
        language: str | None = "es",
        now: Callable[[], datetime] | None = None,
        quick_model: QuickModel | None = None,
        idle_rotation: timedelta = IDLE_ROTATION,
        run_in_background: Callable[[Callable[[], None]], None] | None = None,
        delegation=None,
        bridge_url: str | None = None,
    ) -> None:
        self._message_service = message_service
        self._transcribe = transcribe
        self._state_path = Path(state_path)
        self._role_workspaces = dict(role_workspaces or {})
        self._language = language
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._quick_model = quick_model
        self._idle_rotation = idle_rotation
        self._background = run_in_background or _start_daemon
        self._quick_replies: dict[str, str | None] = {}
        self._delegation = delegation
        self._bridge_url = bridge_url or "http://127.0.0.1:8000"
        self._local_replies: dict[str, dict] = {}

    @property
    def delegation(self):
        return self._delegation

    # -- state -------------------------------------------------------------
    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}

    def _save_state(self, state: dict) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._state_path)

    def roles(self) -> list[dict]:
        state = self._load_state()
        sessions = state.get("sessions", {})
        return [
            {
                "id": role.id,
                "name": role.name,
                "voice": role.voice,
                "color_hex": role.color_hex,
                "summary": role.summary,
                "session_id": sessions.get(role.id),
                "default": role.id == DEFAULT_ROLE_ID,
            }
            for role in VOICE_ROLES
        ]

    # -- turn --------------------------------------------------------------
    def resolve_role(
        self, transcript: str, *, forced_role_id: str | None = None
    ) -> tuple[VoiceRole, str, str]:
        forced = role_by_id(forced_role_id)
        named, rest = detect_named_role(transcript)
        if named is not None:
            return named, "named", rest
        if forced is not None:
            return forced, "selected", transcript.strip()
        # Un proyecto nombrado es trabajo del Encargado, aunque hable de cobros.
        if self._delegation is not None and self._delegation.is_project_sentence(transcript):
            return role_by_id(DEFAULT_ROLE_ID), "project", transcript.strip()
        state = self._load_state()
        last_role = role_by_id(state.get("last_role"))
        last_at_raw = state.get("last_at")
        if last_role is not None and last_at_raw:
            try:
                last_at = datetime.fromisoformat(last_at_raw)
            except ValueError:
                last_at = None
            if last_at is not None and self._now() - last_at <= CONTINUITY_WINDOW:
                focus = self._delegation_focus()
                if focus is not None and focus[1] > last_at:
                    # Acaba de escuchar el aviso de otro rol: sigue con ése.
                    return focus[0], "notice", transcript.strip()
                return last_role, "continued", transcript.strip()
        focus = self._delegation_focus()
        if focus is not None:
            return focus[0], "notice", transcript.strip()
        topical = infer_role_by_topic(transcript)
        if topical is not None:
            return topical, "topic", transcript.strip()
        return role_by_id(DEFAULT_ROLE_ID), "default", transcript.strip()

    def _delegation_focus(self) -> tuple[VoiceRole, datetime] | None:
        if self._delegation is None:
            return None
        try:
            focus = self._delegation.focus_role(CONTINUITY_WINDOW)
        except Exception:
            return None
        if not focus:
            return None
        role = role_by_id(focus[0])
        return (role, focus[1]) if role is not None else None

    def _ensure_session(self, role: VoiceRole, state: dict) -> tuple[str, str | None]:
        """Return (session_id, carried summary to inject when the session is new)."""
        sessions = state.setdefault("sessions", {})
        session_id = sessions.get(role.id)
        if session_id and self._message_service.get_session(session_id) is not None:
            return session_id, None
        session = self._message_service.create_session(
            title=f"Voz · {role.name}",
            workspace_path=self._role_workspaces.get(role.id),
        )
        sessions[role.id] = session.id
        return session.id, state.get("carry", {}).get(role.id)

    # -- rotation ------------------------------------------------------------
    def _role_idle(self, role_id: str, state: dict) -> bool:
        raw = state.get("role_last_at", {}).get(role_id)
        if not raw:
            return False
        try:
            last_at = datetime.fromisoformat(raw)
        except ValueError:
            return False
        return self._now() - last_at >= self._idle_rotation

    def _session_busy(self, session_id: str) -> bool:
        session = self._message_service.get_session(session_id)
        return session is not None and bool(
            getattr(session, "active_agent_run_id", None)
        )

    def _rotate_role(self, role: VoiceRole, state: dict) -> bool:
        sessions = state.setdefault("sessions", {})
        session_id = sessions.get(role.id)
        if not session_id or self._session_busy(session_id):
            return False
        previous = state.get("carry", {}).get(role.id)
        summary = self._summarize(role, session_id, previous)
        if summary:
            state.setdefault("carry", {})[role.id] = summary
        sessions.pop(role.id, None)
        state.setdefault("rotated", {})[role.id] = {
            "from_session": session_id,
            "at": self._now().isoformat(),
        }
        return True

    def rotate_idle_sessions(self) -> list[str]:
        """Close every role session idle for two hours, keeping a summary."""
        rotated: list[str] = []
        with self._lock:
            state = self._load_state()
            for role in VOICE_ROLES:
                if state.get("sessions", {}).get(role.id) and self._role_idle(
                    role.id, state
                ):
                    if self._rotate_role(role, state):
                        rotated.append(role.id)
            if rotated:
                self._save_state(state)
        return rotated

    def _conversation_lines(self, session_id: str) -> list[str]:
        try:
            messages = self._message_service.list_messages(session_id)
        except Exception:
            return []
        lines: list[str] = []
        for message in messages:
            content = " ".join(str(getattr(message, "content", "") or "").split())
            if not content:
                continue
            role = str(getattr(getattr(message, "role", ""), "value", getattr(message, "role", "")))
            speaker = "Bruno" if role == "user" else "Agente"
            lines.append(f"{speaker}: {content[:SUMMARY_MESSAGE_CHARS]}")
        return lines

    def _summarize(self, role: VoiceRole, session_id: str, previous: str | None) -> str | None:
        lines = self._conversation_lines(session_id)
        if not lines:
            return previous
        recent = lines[-SUMMARY_MESSAGES:]
        older = lines[:-SUMMARY_MESSAGES]
        parts: list[str] = []
        if previous:
            parts.append(f"Resumen de charlas anteriores:\n{previous}")
        if older:
            parts.append(
                "Intercambios más viejos de esta charla (apretalos):\n"
                + "\n".join(line[:300] for line in older[-30:])
            )
        parts.append("Lo más reciente (con detalle):\n" + "\n".join(recent))
        prompt = "\n\n".join(parts)
        if self._quick_model is not None:
            text = self._quick_model(
                SUMMARY_SYSTEM.format(name=f"el rol {role.name}"),
                prompt,
                SUMMARY_TIMEOUT_SECONDS,
            )
            if text and text.strip():
                return text.strip()
        # Sin modelo rápido: conservar textual lo último y lo previo.
        fallback = "Lo último:\n" + "\n".join(line[:400] for line in recent[-6:])
        if previous:
            fallback += f"\nAntes: {previous[:1200]}"
        return fallback

    # -- quick acknowledgement ----------------------------------------------
    def _quick_ack(self, role: VoiceRole, session_id: str, message: str, job_id: str) -> None:
        context = self._conversation_lines(session_id)[-5:-1]
        prompt = ""
        if context:
            prompt += "Charla reciente:\n" + "\n".join(line[:300] for line in context) + "\n\n"
        prompt += f"Bruno dice ahora: {message}"
        text = self._quick_model(
            QUICK_ACK_SYSTEM.format(name=f"el {role.name}" if role.name.endswith("o") else f"la {role.name}"),
            prompt,
            QUICK_TIMEOUT_SECONDS,
        ) if self._quick_model is not None else None
        self._quick_replies[job_id] = clean_quick_reply(text)
        if len(self._quick_replies) > 200:
            for key in list(self._quick_replies)[:100]:
                self._quick_replies.pop(key, None)

    def job_view(self, job_id: str) -> dict | None:
        local = self._local_replies.get(job_id)
        if local is not None:
            return dict(local)
        job = self._message_service.get_job(job_id)
        if job is None:
            return None
        commentary = [
            str(activity.get("title") or "")
            for activity in (getattr(job, "activities", None) or [])
            if activity.get("kind") == "commentary"
            and not activity.get("parent_id")
            and str(activity.get("title") or "").strip()
        ]
        status = getattr(job.status, "value", job.status)
        return {
            "job_id": job_id,
            "status": str(status),
            "response": job.response,
            "error": job.error,
            "latest_activity": job.latest_activity,
            "commentary": commentary,
            "quick_ready": job_id in self._quick_replies,
            "quick_reply": self._quick_replies.get(job_id),
        }

    def submit_text(
        self, transcript: str, *, forced_role_id: str | None = None
    ) -> VoiceTurn:
        transcript = (transcript or "").strip()
        if not transcript:
            raise ValueError("Empty voice message.")
        with self._lock:
            role, source, message = self.resolve_role(
                transcript, forced_role_id=forced_role_id
            )
            state = self._load_state()
            if state.get("sessions", {}).get(role.id) and self._role_idle(role.id, state):
                self._rotate_role(role, state)
            delegated = self._delegated_turn(role, source, transcript, message, state)
            if delegated is not None:
                return delegated
            session_id, carried = self._ensure_session(role, state)
            context = (
                f"Lo que venían hablando antes (resumen de la charla anterior):\n{carried}\n\n"
                if carried
                else ""
            )
            delegation_context = ""
            if self._delegation is not None:
                delegation_context = (
                    DELEGATION_RULES.format(bridge_url=self._bridge_url, role_id=role.id)
                    + "\n\n"
                    + self._delegation.board_context()
                    + "\n\n"
                )
            execution_message = (
                f"{role.brief}\n\n{VOICE_RULES}\n\n{delegation_context}{context}"
                f"Bruno dice: {message}"
            )
            job = self._message_service.submit_message(
                message,
                session_id=session_id,
                execution_message=execution_message,
            )
            now = self._now().isoformat()
            state["last_role"] = role.id
            state["last_at"] = now
            state.setdefault("role_last_at", {})[role.id] = now
            self._save_state(state)
        if self._quick_model is not None:
            self._background(
                lambda: self._quick_ack(role, session_id, message, job.id)
            )
        return VoiceTurn(
            role=role,
            role_source=source,
            transcript=transcript,
            message=message,
            session_id=session_id,
            job_id=job.id,
        )

    def _delegated_turn(
        self, role: VoiceRole, source: str, transcript: str, message: str, state: dict
    ) -> VoiceTurn | None:
        """A role answers from the board or hands long work to a project chat."""
        if self._delegation is None:
            return None
        try:
            reply = self._delegation.handle_turn(message, role=role.id)
        except Exception:
            logging.getLogger(__name__).exception("voice delegation failed")
            return None
        if reply is None:
            return None
        session_id = reply.session_id
        if not session_id:
            session_id, _ = self._ensure_session(role, state)
        job_id = f"voz-local-{uuid4().hex}"
        self._local_replies[job_id] = {
            "job_id": job_id,
            "status": "completed",
            "response": reply.speech,
            "error": None,
            "latest_activity": None,
            "commentary": [],
            "quick_ready": True,
            "quick_reply": None,
        }
        if len(self._local_replies) > 200:
            for key in list(self._local_replies)[:100]:
                self._local_replies.pop(key, None)
        now = self._now().isoformat()
        state["last_role"] = role.id
        state["last_at"] = now
        state.setdefault("role_last_at", {})[role.id] = now
        self._save_state(state)
        return VoiceTurn(
            role=role,
            role_source=source,
            transcript=transcript,
            message=message,
            session_id=session_id,
            job_id=job_id,
            delegation_action=reply.action,
            delegation_id=reply.delegation_id,
        )

    def submit_audio(
        self,
        audio_path: str,
        *,
        filename: str | None = None,
        content_type: str | None = None,
        forced_role_id: str | None = None,
    ) -> VoiceTurn:
        transcript = self._transcribe(
            Path(audio_path),
            filename=filename,
            content_type=content_type,
            language=self._language,
        ).strip()
        return self.submit_text(transcript, forced_role_id=forced_role_id)


def clean_quick_reply(text: str | None) -> str | None:
    """Keep the spoken acknowledgement only: one short line, no quotes."""
    if not text:
        return None
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    if not lines:
        return None
    line = lines[-1].strip(" \"'«»*`")
    if not line or line in {"-", "—", "–"} or len(line) > 140:
        return None
    return line


def _start_daemon(target: Callable[[], None]) -> None:
    threading.Thread(target=target, name="voice-quick", daemon=True).start()
