"""Las cuentas del presupuesto, sin archivos ni red: entran lecturas de /usage y consumo por conversación, sale cuánto queda.

Regla de Bruno (23/12/2026), en puntos del cupo semanal:
- Cada día hay 10 para sus chats y 100/7 − 10 ≈ 4,3 para lo automático.
- Lo que sobra (de chats o de automático) pasa a lo automático del día siguiente; los chats vuelven a empezar en 10.
- Si los chats se pasan, se descuenta de lo automático de los días que siguen, nunca de los 10 de chats.
- El último día se usa todo; cerca del reinicio también se libera lo que sobró de chats, salvo que Bruno esté chateando.
De ahí sale una sola fórmula: automático de hoy = libre al empezar − 10 × días que quedan (con hoy) − 4,3 × días posteriores.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from backend.app.novelties.dates import ART

DAYS = 7
FRESH = timedelta(minutes=16)            # La lectura es cada 5 minutos: con tres perdidas no se arranca nada.
IDLE = timedelta(minutes=20)             # Sin mensajes de Bruno en este rato, la reserva del último día se puede liberar.
RELEASE = timedelta(hours=5)             # Desde cuándo, antes del reinicio, se va liberando la reserva de chats.
FLOOR = 1.0                              # Lo que nunca se libera: el porcentaje viene entero y tarde.
BIG_DROP = 20
SAMPLE = 6                               # Puntos recientes con los que se calcula cuánto vale un punto.


@dataclass(frozen=True)
class Reading:
    at: datetime
    used: int
    reset: datetime | None = None


@dataclass(frozen=True)
class Spend:
    at: datetime
    usd: float
    automatic: bool
    session: str = ""


@dataclass(frozen=True)
class Budget:
    ok: bool                             # Se puede decidir con este dato.
    why: str                             # Por qué no, en palabras de Bruno.
    used: int = 0
    free: float = 0
    day: int = 0                         # 1 a 7
    days_left: int = 0                   # Con hoy.
    day_start: datetime | None = None
    reset: datetime | None = None
    chats_today: float = 0
    chats_used: float = 0
    chats_left: float = 0
    auto_today: float = 0
    auto_used: float = 0
    auto_left: float = 0                 # Puede ser negativo: hay que frenar.
    released: float = 0                  # Lo que se liberó de la reserva de chats.
    usd_per_point: float | None = None
    read_at: datetime | None = None


def edges(reset: datetime) -> list[datetime]:
    """Los siete días de la semana que termina en ``reset``: ocho límites. Se cortan a la medianoche de Bruno; el pedacito que sobra
    porque el reinicio no es a medianoche se junta con el día vecino (con reinicio a las 2, el último día sigue hasta las 2)."""
    reset = reset.astimezone(ART)
    start = reset - timedelta(days=DAYS)
    skip = 1 if start.time() > time(12) else 0
    inner = [datetime.combine(start.date() + timedelta(days=i + skip), time(0), ART) for i in range(1, DAYS)]
    return [start, *inner, reset]


def steady(readings: list[Reading]) -> list[Reading]:
    """Saca las lecturas raras. Una baja vale si ya pasó el reinicio, si es grande o si se repite; si no, se ignora."""
    rows = list({r.at.replace(second=0, microsecond=0): r for r in sorted(readings, key=lambda r: r.at)}.values())  # Una por minuto.
    out: list[Reading] = []
    for i, row in enumerate(rows):
        if out and row.used < out[-1].used:
            last = out[-1]
            again = [r.used for r in rows[i + 1:i + 3]]
            if not ((last.reset and row.at >= last.reset) or (again and last.used - row.used >= BIG_DROP and again[0] < last.used)
                    or (len(again) == 2 and max(again) < last.used)):
                continue
        out.append(row)
    return out


def grown(rows: list[Reading], since: datetime, until: datetime | None = None) -> float:
    """Cuánto subió el uso en un tramo. Después de un reinicio se cuenta desde cero; cualquier otra baja es una corrección y resta."""
    total, last = 0.0, None
    for row in rows:
        if until and row.at > until:
            break
        if last is None:
            # Sin lectura anterior no se sabe qué era de antes: se toma como punto de partida.
            step = 0
        elif (last.reset and row.at >= last.reset) or (last.used - row.used >= BIG_DROP and row.used <= 5):
            step = row.used
        else:
            step = row.used - last.used
        if row.at >= since:
            total += step
        last = row
    return max(0.0, total)


def point_price(rows: list[Reading], spends: list[Spend]) -> float | None:
    """Dólares de lista por punto, con los últimos puntos gastados: lo que vale un punto cambia con las promociones."""
    since, points = None, 0.0
    for before, row in reversed(list(zip(rows, rows[1:]))):
        since, points = before.at, points + grown([before, row], row.at)
        if points >= SAMPLE:
            break
    usd = sum(s.usd for s in spends if since and since <= s.at <= rows[-1].at)
    return usd / points if points >= 1 and usd > 0 else None


def compute(readings: list[Reading], spends: list[Spend] | None, now: datetime, *, last_chat: datetime | None = None,
            chats: float = 10.0) -> Budget:
    rows = steady([r for r in readings if r.at <= now])
    if not rows:
        return Budget(False, "Todavía no hay lecturas del uso de Claude.")
    last = rows[-1]
    if last.reset is None:
        return Budget(False, "La pantalla de uso no dijo cuándo se renueva la semana.")
    if now >= last.reset:
        return Budget(False, "La semana se acaba de renovar: espero la primera lectura nueva.")
    limits = edges(last.reset)
    index = next((i for i in range(DAYS) if limits[i] <= now < limits[i + 1]), None)
    if index is None:
        return Budget(False, "El día de reinicio no coincide con la fecha de hoy.")
    start, left = limits[index], DAYS - index
    free = 100.0 - last.used
    today = grown(rows, start)
    auto = sum(s.usd for s in spends or [] if s.at >= start and s.automatic)
    every = sum(s.usd for s in spends or [] if s.at >= start)
    auto_used = today * auto / every if every else 0.0
    chats_used = today - auto_used
    share = 100.0 / DAYS - chats
    auto_today = max(0.0, free + today - chats * left - share * (left - 1))
    chats_left = max(0.0, chats - chats_used)
    # Primero la cuota de hoy; y nunca lo que hace falta para los chats de hoy y de los días que siguen.
    auto_left = min(auto_today - auto_used, free - chats_left - chats * (left - 1))
    released = 0.0
    if left == 1:
        remaining = last.reset - now
        if remaining < RELEASE and (last_chat is None or now - last_chat >= IDLE):
            keep = min(chats_left, max(FLOOR, chats_left * (remaining / RELEASE)))
            released = chats_left - keep
        auto_left = free - (chats_left - released)
    problem = ""
    if now - last.at > FRESH:
        problem = "El dato de uso está viejo: no arranco nada hasta tener uno nuevo."
    elif spends is None:
        problem = "No pude leer cuánto gastó cada chat: no arranco nada."
    return Budget(not problem, problem, last.used, free, index + 1, left, start, last.reset, chats, chats_used, chats_left - released,
                  auto_today, auto_used, auto_left, released, point_price(rows, spends or []), last.at)
