"""Cuándo una computadora está en un punto crítico.

Un pico no es un problema: cada aviso exige que se sostenga, y para irse tiene que mejorar con margen. Así la línea
del Panel no aparece y desaparece. Los números están en docs/estado-equipos.md.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

DISK_GB, DISK_OK_GB = 20, 22  # Lo acordó Bruno (23/12/2026).
MEM_HOLD = 180
AVERAGE = 300   # Procesador y temperatura se miran promediados en 5 minutos…
HOLD = 300      # …y ese promedio tiene que seguir alto otros 5.
GAP = 180       # Más de esto sin medir (equipo dormido) y se empieza de cero.
CPU_PCT, CPU_OK_PCT = 92, 80
HOT_MAC, HOT_LINUX = 100, 95


def hot_limit(sample: dict[str, Any]) -> int:
    """Grados a partir de los que está al límite: el del chip menos 5, sin pasar de 95."""
    if sample.get("system") == "macos":
        return HOT_MAC
    top = (sample.get("temperature") or {}).get("max_celsius")
    return min(HOT_LINUX, top - 5) if top else HOT_LINUX


def _number(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def judge(sample: dict[str, Any], cpu: float | None, heat: float | None) -> dict[str, tuple[bool, bool]]:
    """Por tema: (está mal, está claramente bien). Ni una cosa ni la otra: sigue como estaba."""
    out: dict[str, tuple[bool, bool]] = {}
    free = (sample.get("disk") or {}).get("free_gb")
    if free is not None:
        out["disk"] = (free < DISK_GB, free >= DISK_OK_GB)
    memory = sample.get("memory") or {}
    left = memory.get("available_pct")
    if left is not None:
        if sample.get("system") == "macos":
            critical = memory.get("pressure") == "critical"
            out["memory"] = (critical or left < 12, not critical and left >= 20)
        else:
            swapping = (memory.get("swap_used_pct") or 0) >= 90
            out["memory"] = (left < 10 or (left < 15 and swapping), left >= 18)
    if cpu is not None:
        out["cpu"] = (cpu >= CPU_PCT, cpu < CPU_OK_PCT)
    limit, brake = hot_limit(sample), (sample.get("temperature") or {}).get("thermal") in {"heavy", "critical"}
    if heat is not None or brake:
        value = heat if heat is not None else 0
        out["heat"] = (brake or value >= limit, not brake and value < limit - 7)
    return out


HOLDS = {"disk": (60, 0), "memory": (MEM_HOLD, 120), "cpu": (HOLD, 120), "heat": (HOLD, 120)}


@dataclass
class _Topic:
    active: bool = False
    since: float | None = None    # Desde cuándo está activo.
    turning: float | None = None  # Desde cuándo apunta a cambiar.


@dataclass
class Watch:
    topics: dict[str, _Topic] = field(default_factory=dict)
    history: deque = field(default_factory=lambda: deque(maxlen=400))
    sample: dict[str, Any] = field(default_factory=dict)

    def _mean(self, index: int, now: float) -> float | None:
        """Promedio de los últimos 5 minutos; None si todavía no hay 5 minutos medidos."""
        rows = [r for r in self.history if r[0] >= now - AVERAGE - 5]
        values = [r[index] for r in rows if r[index] is not None]
        if not values or now - rows[0][0] < AVERAGE * .8:
            return None
        return sum(values) / len(values)

    def feed(self, sample: dict[str, Any]) -> None:
        now = sample["ts"]
        if self.history and not 0 <= now - self.history[-1][0] <= GAP:
            self.history.clear()
            for topic in self.topics.values():
                topic.turning = None
        self.sample = sample
        self.history.append((now, (sample.get("cpu") or {}).get("busy_pct"), (sample.get("temperature") or {}).get("celsius")))
        verdicts = judge(sample, self._mean(1, now), self._mean(2, now))
        for name, (enter, leave) in HOLDS.items():
            topic, (bad, good) = self.topics.setdefault(name, _Topic()), verdicts.get(name, (False, False))
            if not (good if topic.active else bad):
                topic.turning = None
                continue
            topic.turning = topic.turning if topic.turning is not None else now
            if now - topic.turning >= (leave if topic.active else enter):
                topic.active = not topic.active
                topic.since, topic.turning = (now if topic.active else None), None

    def alerts(self) -> list[dict[str, Any]]:
        disk, memory, heat = (self.sample.get(k) or {} for k in ("disk", "memory", "temperature"))
        texts = {
            "disk": f"quedan {_number(disk.get('free_gb') or 0)} GB libres",
            "memory": "la memoria está al límite" + (f": {memory['available_pct']} % libre" if memory.get("available_pct") is not None else ""),
            "cpu": "el procesador está al tope hace rato",
            "heat": "está muy caliente" + (f": {heat['celsius']} °C" if heat.get("celsius") is not None else ""),
        }
        return [{"kind": k, "text": texts[k], "since": self.topics[k].since} for k in HOLDS if k in self.topics and self.topics[k].active]
