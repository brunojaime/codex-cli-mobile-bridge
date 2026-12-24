"""Mide esta computadora. Sin permisos de administrador y casi sin costo: se corre cada 30 s.

Lo que no se puede leer queda en None: la app dice «sin dato», nunca un cero.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

GB = 1024 ** 3
MAC = platform.system() == "Darwin"
SYS = Path("/sys/class/hwmon")
PROC = Path("/proc")


def disk_path() -> Path:
    data = Path("/System/Volumes/Data")
    return data if MAC and data.exists() else Path.home()


def disk(path: Path | None = None) -> dict[str, Any]:
    """Como `df`: libre es lo que puede usar este usuario."""
    usage = shutil.disk_usage(path or disk_path())
    return {"total_gb": round(usage.total / GB, 1), "free_gb": round(usage.free / GB, 1)}


# ------------------------------------------------------------------ memoria
def _sysctl(name: str) -> bytes | None:
    libc = ctypes.CDLL(None, use_errno=True)
    size = ctypes.c_size_t(0)
    if libc.sysctlbyname(name.encode(), None, ctypes.byref(size), None, 0) or not size.value:
        return None
    raw = ctypes.create_string_buffer(size.value)
    return raw.raw[: size.value] if not libc.sysctlbyname(name.encode(), raw, ctypes.byref(size), None, 0) else None


def _sysctl_int(name: str) -> int | None:
    raw = _sysctl(name)
    return int.from_bytes(raw, sys.byteorder) if raw else None


def memory_linux(meminfo: str, pressure: str = "") -> dict[str, Any]:
    info = {m[1]: int(m[2]) * 1024 for m in re.finditer(r"^(\w+):\s+(\d+) kB", meminfo, re.MULTILINE)}
    total, free = info.get("MemTotal"), info.get("MemAvailable")
    swap, swap_free = info.get("SwapTotal", 0), info.get("SwapFree", 0)
    stall = re.search(r"some .*?avg60=([\d.]+)", pressure)
    return {
        "total_gb": round(total / GB, 1) if total else None,
        "available_gb": round(free / GB, 1) if free is not None else None,
        "available_pct": round(100 * free / total) if total and free is not None else None,
        "swap_used_gb": round((swap - swap_free) / GB, 1),
        "swap_used_pct": round(100 * (swap - swap_free) / swap) if swap else 0,
        "pressure": None,
        "stall_pct": float(stall[1]) if stall else None,
    }


# Lo dice el propio sistema: es su «presión de memoria», no la memoria «usada».
MAC_PRESSURE = {1: "normal", 2: "warning", 4: "critical"}


def memory_mac(read: Callable[[str], int | None] = _sysctl_int, raw: Callable[[str], bytes | None] = _sysctl) -> dict[str, Any]:
    total, level = read("hw.memsize"), read("kern.memorystatus_level")
    swap = raw("vm.swapusage")
    swap_total, _, swap_used = (int.from_bytes(swap[i:i + 8], sys.byteorder) for i in (0, 8, 16)) if swap and len(swap) >= 24 else (0, 0, 0)
    return {
        "total_gb": round(total / GB, 1) if total else None,
        "available_gb": round(total * level / 100 / GB, 1) if total and level is not None else None,
        "available_pct": level,
        "swap_used_gb": round(swap_used / GB, 1),
        "swap_used_pct": round(100 * swap_used / swap_total) if swap_total else 0,
        "pressure": MAC_PRESSURE.get(read("kern.memorystatus_vm_pressure_level") or 0),
        "stall_pct": None,
    }


def memory() -> dict[str, Any]:
    if MAC:
        return memory_mac()
    stall = PROC / "pressure/memory"
    return memory_linux((PROC / "meminfo").read_text(), stall.read_text() if stall.exists() else "")


# ------------------------------------------------------------------ procesador
def cpu_ticks() -> tuple[int, int] | None:
    """(ocupado, total) desde que arrancó."""
    if MAC:
        libc = ctypes.CDLL(None)
        libc.mach_host_self.restype = ctypes.c_uint32
        ticks, count = (ctypes.c_uint32 * 4)(), ctypes.c_uint32(4)  # usuario, sistema, libre, nice
        host = libc.mach_host_self()
        failed = libc.host_statistics(ctypes.c_uint32(host), 3, ticks, ctypes.byref(count))
        libc.mach_port_deallocate(ctypes.c_uint32.in_dll(libc, "mach_task_self_"), ctypes.c_uint32(host))
        return None if failed else (sum(ticks) - ticks[2], sum(ticks))
    values = [int(v) for v in (PROC / "stat").read_text().split("\n", 1)[0].split()[1:9]]
    return sum(values) - values[3] - values[4], sum(values)


def cpu_busy(before: tuple[int, int] | None, now: tuple[int, int] | None) -> int | None:
    if not before or not now:
        return None
    busy, total = (now[0] - before[0]) % 2**32, (now[1] - before[1]) % 2**32
    return min(100, round(100 * busy / total)) if total else None


# ------------------------------------------------------------------ temperatura
def temperature_linux(root: Path = SYS) -> dict[str, Any]:
    """El sensor del procesador, no el más alto que haya (el del disco suele marcar más)."""
    best: tuple[int, float, float | None] | None = None
    for chip in sorted(root.glob("hwmon*")):
        try:
            name = (chip / "name").read_text().strip()
        except OSError:
            continue
        if name not in {"coretemp", "k10temp", "zenpower", "cpu_thermal"}:
            continue
        for file in chip.glob("temp*_input"):
            stem = str(file)[: -len("_input")]
            try:
                label = Path(stem + "_label").read_text().strip() if Path(stem + "_label").exists() else ""
                value = int(file.read_text()) / 1000
                limit = int(Path(stem + "_crit").read_text()) / 1000 if Path(stem + "_crit").exists() else None
            except (OSError, ValueError):
                continue
            whole = 1 if label.startswith(("Package", "Tctl", "Tdie")) or name == "cpu_thermal" else 0
            if best is None or (whole, value) > best[:2]:
                best = (whole, value, limit)
    return {"celsius": round(best[1]) if best else None, "max_celsius": round(best[2]) if best and best[2] else None, "thermal": None}


THERMAL = {0: "normal", 1: "moderate", 2: "heavy", 3: "critical", 4: "critical"}


def _mac_sensors() -> list[float]:
    """Los sensores del chip (Apple Silicon) por la misma vía que usan los monitores sin contraseña."""
    P = ctypes.c_void_p
    cf, io = (ctypes.CDLL(ctypes.util.find_library(n)) for n in ("CoreFoundation", "IOKit"))

    def fn(lib, name, out, *args):
        found = getattr(lib, name)
        found.restype, found.argtypes = out, args
        return found

    text = fn(cf, "CFStringCreateWithCString", P, P, ctypes.c_char_p, ctypes.c_uint32)
    number = fn(cf, "CFNumberCreate", P, P, ctypes.c_long, P)
    table = fn(cf, "CFDictionaryCreate", P, P, P, P, ctypes.c_long, P, P)
    count = fn(cf, "CFArrayGetCount", ctypes.c_long, P)
    item = fn(cf, "CFArrayGetValueAtIndex", P, P, ctypes.c_long)
    copy = fn(cf, "CFStringGetCString", ctypes.c_bool, P, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32)
    create = fn(io, "IOHIDEventSystemClientCreate", P, P)
    match = fn(io, "IOHIDEventSystemClientSetMatching", ctypes.c_int, P, P)
    services = fn(io, "IOHIDEventSystemClientCopyServices", P, P)
    prop = fn(io, "IOHIDServiceClientCopyProperty", P, P, P)
    event = fn(io, "IOHIDServiceClientCopyEvent", P, P, ctypes.c_int64, ctypes.c_int32, ctypes.c_int64)
    value = fn(io, "IOHIDEventGetFloatValue", ctypes.c_double, P, ctypes.c_int32)
    utf8 = 0x08000100

    def string(s: str):
        return text(None, s.encode(), utf8)

    numbers = [ctypes.c_int32(0xFF00), ctypes.c_int32(5)]  # página y uso de los sensores de temperatura
    keys = (P * 2)(string("PrimaryUsagePage"), string("PrimaryUsage"))
    values = (P * 2)(*(number(None, 3, ctypes.byref(n)) for n in numbers))
    calls = [ctypes.addressof(ctypes.c_char.in_dll(cf, f"kCFTypeDictionary{k}CallBacks")) for k in ("Key", "Value")]
    client = create(None)
    match(client, table(None, keys, values, 2, *calls))
    found, product, out = services(client), string("Product"), []
    for i in range(count(found) if found else 0):
        service = item(found, i)
        name, buffer = prop(service, product), ctypes.create_string_buffer(128)
        if name:
            copy(name, buffer, 128, utf8)
        reading = event(service, 15, 0, 0)
        if reading and b"tdie" in buffer.value.lower():
            degrees = value(reading, 15 << 16)
            if 0 < degrees < 150:
                out.append(degrees)
    return out


def _mac_thermal() -> str | None:
    """El aviso térmico de macOS: cuánto se está frenando por calor."""
    libc, token, state = ctypes.CDLL(None), ctypes.c_int(0), ctypes.c_uint64(0)
    if libc.notify_register_check(b"com.apple.system.thermalpressurelevel", ctypes.byref(token)):
        return None
    failed = libc.notify_get_state(token, ctypes.byref(state))
    return None if failed else THERMAL.get(state.value)


def temperature_mac() -> dict[str, Any]:
    """En otro proceso: es una vía que Apple no documenta y no puede poner en riesgo al Bridge."""
    try:
        done = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), "temperatura"],
                              capture_output=True, text=True, timeout=5, check=True)
        data = json.loads(done.stdout)
        return {"celsius": data["celsius"], "max_celsius": None, "thermal": data["thermal"]}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return {"celsius": None, "max_celsius": None, "thermal": None}


def temperature() -> dict[str, Any]:
    return temperature_mac() if MAC else temperature_linux()


# ------------------------------------------------------------------ todo junto
class Probe:
    """Una medición completa. El procesador es el promedio desde la anterior; la temperatura en la Mac, cada minuto."""

    def __init__(self) -> None:
        self._ticks: tuple[int, int] | None = None
        self._heat: tuple[float, dict[str, Any]] | None = None
        self._lock = threading.Lock()

    def read(self) -> dict[str, Any]:
        def attempt(fn: Callable[[], Any], empty: Any) -> Any:
            try:
                return fn()
            except Exception:  # Un dato que falta no puede tapar los demás.
                return empty

        with self._lock:
            now = time.time()
            if self._ticks is None:
                self._ticks = attempt(cpu_ticks, None)
                time.sleep(.25)
            ticks = attempt(cpu_ticks, None)
            busy, self._ticks = cpu_busy(self._ticks, ticks), ticks
            if self._heat is None or not MAC or now - self._heat[0] >= 55:
                self._heat = (now, attempt(temperature, {"celsius": None, "max_celsius": None, "thermal": None}))
            return {
                "ts": now,
                "system": "macos" if MAC else "linux",
                "disk": attempt(disk, {"total_gb": None, "free_gb": None}),
                "memory": attempt(memory, {}),
                "cpu": {"busy_pct": busy, "cores": os.cpu_count(), "load_1m": round(os.getloadavg()[0], 1)},
                "temperature": self._heat[1],
            }


if __name__ == "__main__":
    if sys.argv[1:] == ["temperatura"]:
        heat = _mac_sensors()
        print(json.dumps({"celsius": round(max(heat)) if heat else None, "thermal": _mac_thermal()}))
    else:
        print(json.dumps(Probe().read(), indent=1))
