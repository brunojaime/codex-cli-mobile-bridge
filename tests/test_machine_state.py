"""Medición, avisos y lista de lo que ocupa una computadora (docs/estado-equipos.md)."""
from __future__ import annotations

import os
import json
import shutil
import sys
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.machine import cleaner, occupants, probe
from backend.app.machine.alerts import Watch
from backend.app.machine.occupants import Proc
from backend.app.machine.routes import Machine, install_machine

GB_KB = 1024 ** 2


# ------------------------------------------------------------------ medir
def test_linux_memory_uses_available_and_swap():
    found = probe.memory_linux("MemTotal:       16089168 kB\nMemFree:  1173796 kB\nMemAvailable:    6968836 kB\nSwapTotal:       7813116 kB\nSwapFree:        2512352 kB\n",
                               "some avg10=1.07 avg60=0.23 avg300=0.10 total=1\nfull avg10=0 avg60=9 avg300=0 total=1\n")
    assert (found["total_gb"], found["available_gb"], found["available_pct"]) == (15.3, 6.6, 43)
    assert (found["swap_used_gb"], found["swap_used_pct"], found["stall_pct"]) == (5.1, 68, .23)


def test_mac_memory_uses_pressure_not_used_ram():
    values = {"hw.memsize": 16 * 1024 ** 3, "kern.memorystatus_level": 39, "kern.memorystatus_vm_pressure_level": 2}
    swap = b"".join(int(v * 1024 ** 3).to_bytes(8, sys.byteorder) for v in (3, 1, 2))
    found = probe.memory_mac(values.get, lambda _n: swap)
    assert (found["pressure"], found["available_pct"], found["available_gb"], found["swap_used_gb"], found["swap_used_pct"]) == ("warning", 39, 6.2, 2.0, 67)
    assert probe.memory_mac(lambda _n: None, lambda _n: None)["available_pct"] is None


def _chip(root, index, name, temps):
    chip = root / f"hwmon{index}"
    chip.mkdir()
    (chip / "name").write_text(name)
    for i, (label, value, crit) in enumerate(temps, 1):
        (chip / f"temp{i}_input").write_text(str(value))
        if label:
            (chip / f"temp{i}_label").write_text(label)
        if crit:
            (chip / f"temp{i}_crit").write_text(str(crit))


def test_linux_temperature_is_the_processor_not_the_hottest_sensor(tmp_path):
    _chip(tmp_path, 0, "nvme", [("Composite", 97000, 87850)])
    _chip(tmp_path, 1, "coretemp", [("Core 0", 88000, 100000), ("Package id 0", 84000, 100000)])
    assert probe.temperature_linux(tmp_path) == {"celsius": 84, "max_celsius": 100, "thermal": None}


def test_no_sensor_is_no_data(tmp_path):
    assert probe.temperature_linux(tmp_path)["celsius"] is None


def test_cpu_is_the_average_between_readings():
    assert probe.cpu_busy((100, 1000), (150, 1100)) == 50
    assert probe.cpu_busy((2 ** 32 - 10, 2 ** 32 - 10), (40, 90)) == 50  # El contador de macOS da la vuelta.
    assert probe.cpu_busy(None, (1, 2)) is None


def test_this_computer_can_be_read():
    data = probe.Probe().read()
    assert abs(data["disk"]["free_gb"] - shutil.disk_usage(probe.disk_path()).free / probe.GB) < 1
    assert 0 < data["memory"]["available_pct"] <= 100 and 0 <= data["cpu"]["busy_pct"] <= 100


def test_a_broken_reading_does_not_hide_the_rest(monkeypatch):
    monkeypatch.setattr(probe, "memory", lambda: 1 / 0)
    data = probe.Probe().read()
    assert data["memory"] == {} and data["disk"]["free_gb"]


# ------------------------------------------------------------------ avisos
def sample(ts, *, free=90, left=50, busy=20, heat=60, system="linux", swap=0, pressure=None, top=100, thermal=None):
    return {"ts": ts, "system": system, "disk": {"free_gb": free}, "memory": {"available_pct": left, "swap_used_pct": swap, "pressure": pressure},
            "cpu": {"busy_pct": busy}, "temperature": {"celsius": heat, "max_celsius": top, "thermal": thermal}}


def play(watch, start, minutes, **values):
    """Mide cada 30 s y devuelve qué avisos hubo en cada momento."""
    seen = []
    for step in range(int(minutes * 2)):
        watch.feed(sample(start + step * 30, **values))
        seen.append({a["kind"] for a in watch.alerts()})
    return seen, start + minutes * 60


def test_calm_computer_says_nothing():
    assert not any(play(Watch(), 0, 60)[0])


def test_disk_under_20_shows_and_does_not_flicker():
    watch = Watch()
    seen, t = play(watch, 0, 2, free=20)
    assert not any(seen)
    seen, t = play(watch, t, 3, free=19.4)
    assert not seen[0] and seen[-1] == {"disk"}
    assert watch.alerts()[0]["text"] == "quedan 19,4 GB libres"
    for i in range(40):  # Sube y baja alrededor del límite: sigue, sin titilar.
        watch.feed(sample(t + i * 30, free=19.8 if i % 2 else 20.6))
        assert [a["kind"] for a in watch.alerts()] == ["disk"]
    watch.feed(sample(t + 1200, free=26))  # Después de limpiar se va enseguida.
    assert watch.alerts() == []


def test_a_short_peak_is_not_an_alert():
    watch = Watch()
    _, t = play(watch, 0, 10)
    seen, t = play(watch, t, 4, busy=100, heat=99)
    assert not any(seen)
    assert not any(play(watch, t, 20)[0])


def test_cpu_and_heat_alert_when_they_last():
    watch = Watch()
    seen, t = play(watch, 0, 15, busy=97, heat=97)
    assert not any(seen[:18]) and seen[-1] == {"cpu", "heat"}
    assert "97 °C" in [a["text"] for a in watch.alerts()][1]
    seen, _ = play(watch, t, 10, busy=30, heat=70)
    assert seen[0] == {"cpu", "heat"} and seen[-1] == set()


@pytest.mark.parametrize("values,expected", [
    ({"left": 9}, True), ({"left": 13}, False), ({"left": 13, "swap": 95}, True), ({"left": 40, "swap": 99}, False),
    ({"system": "macos", "left": 39, "pressure": "warning"}, False), ({"system": "macos", "left": 39, "pressure": "critical"}, True),
    ({"system": "macos", "left": 11, "pressure": "warning"}, True),
])
def test_memory_limits(values, expected):
    seen, _ = play(Watch(), 0, 5, **values)
    assert not seen[0] and (seen[-1] == {"memory"}) is expected


def test_heat_limit_follows_the_chip_and_macos_notice():
    assert play(Watch(), 0, 20, heat=88, top=90)[0][-1] == {"heat"}
    assert not play(Watch(), 0, 20, heat=94, top=105)[0][-1]
    assert not play(Watch(), 0, 20, heat=97, top=None, system="macos")[0][-1]
    assert play(Watch(), 0, 20, heat=None, top=None, thermal="heavy", system="macos")[0][-1] == {"heat"}


def test_missing_data_and_sleep_do_not_invent_alerts():
    watch = Watch()
    play(watch, 0, 4, busy=99)
    watch.feed(sample(40000, busy=99))  # Se durmió: la cuenta empieza de nuevo.
    assert not watch.alerts()
    watch.feed({"ts": 40030, "system": "linux", "disk": {"free_gb": None}, "memory": {}, "cpu": {"busy_pct": None}, "temperature": {}})
    assert not watch.alerts()


# ------------------------------------------------------------------ qué la ocupa
QEMU = "/Users/b/Library/Android/sdk/emulator/qemu/darwin-aarch64/qemu-system-aarch64"
SECRET = "sk-live-1234567890abcdefghijklmnopqrstuv"


def listing(procs, **kw):
    return occupants.group(procs, **{"jobs": {}, "held": {}, "ram_kb": 16 * GB_KB, "cores": 10, "me": 10, **kw})


def test_names_the_emulator_with_its_job_and_groups_children():
    procs = [
        Proc(10, 1, GB_KB // 2, 5, "python", "/x/BridgeProd/.venv/bin/python"),
        Proc(20, 10, 200_000, 10, "/bin/claude", f"claude --append {SECRET}"),
        Proc(21, 20, GB_KB, 90, "node", f"node wrangler dev --var KEY={SECRET}"),
        Proc(22, 21, GB_KB, 60, "/p/workerd", "workerd serve"),
        Proc(30, 1, GB_KB, 80, QEMU, "-avd polo_pixel"),
        Proc(40, 1, 3 * GB_KB, 1, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Proc(41, 40, 100_000, 1, "/Applications/Google Chrome.app/x/Google Chrome Helper (Renderer).app/y"),
        Proc(50, 1, 10_000, 0, "/usr/sbin/cfprefsd"),
    ]
    rows = listing(procs, jobs={20: {"title": "Lista de espera en Orilla"}}, held={"android": {"motivo": "probando Polo Barber", "pid": 20}})
    by = {r["name"]: r for r in rows}
    assert by["Emulador Android"]["detail"] == "probando Polo Barber"
    assert by["Lista de espera en Orilla"]["ram_gb"] == 2.2 and by["Lista de espera en Orilla"]["cpu_pct"] == 16
    assert "servidor de prueba" in by["Lista de espera en Orilla"]["detail"]
    assert by["Chrome"]["ram_gb"] == 3.1 and by["Bridge"]["ram_gb"] == .5
    assert SECRET not in json.dumps(rows) and "--" not in json.dumps(rows)
    assert not any("cfprefsd" in r["name"] for r in rows)


def test_emulator_and_simulator_are_listed_even_when_small_or_outside_the_job():
    big = [Proc(100 + i, 1, 2 * GB_KB, 50, f"/Applications/App{i}.app/x") for i in range(9)]
    rows = listing([*big, Proc(1000, 1, 1000, 0, QEMU), Proc(1001, 1, 1000, 0, "launchd_sim", "launchd_sim /x"),
                    Proc(1002, 1001, 5000, 0, "/L/CoreSimulator/Volumes/x.simruntime/y/SpringBoard")])
    by = {r["name"]: r for r in rows}
    assert len(rows) == occupants.SHOWN
    assert by["Emulador Android"]["detail"] == "encendido, sin nadie anotado" and "Simulador de iPhone" in by


def test_resident_simulator_service_is_not_a_running_simulator():
    rows = listing([Proc(5, 1, 3 * GB_KB, 0, "/L/PrivateFrameworks/CoreSimulator/x/CoreSimulatorService")])
    assert not any("Simulador" in r["name"] for r in rows)


def test_a_loose_test_server_says_which_copy_it_belongs_to():
    rows = listing([Proc(7, 1, GB_KB, 0, "node", f"node /home/b/Projects/work-polo-barber-uat/app/x.js --token {SECRET}")])
    assert rows[0]["name"] == "Pruebas de polo barber uat" and SECRET not in str(rows)


def test_a_reason_with_a_key_is_covered():
    assert SECRET not in occupants.plain(f"prueba con {SECRET}")
    assert "hunter2" not in occupants.plain("entrar con password: hunter2 en dev")
    assert occupants.plain("prueba a ciegas polo-barber sonnet") == "prueba a ciegas polo-barber sonnet"


def test_reads_the_real_processes_quickly():
    procs = occupants.processes()
    import os
    assert os.getpid() in {p.pid for p in procs}
    assert SECRET not in repr(Proc(1, 1, 1, 1, "x", SECRET))


# ------------------------------------------------------------------ API
@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("MACHINE_PROBE", "off")
    app = FastAPI()
    machine = install_machine(app, None)
    started = []
    machine._probe = lambda: sample(time.time(), free=12)
    machine._state, machine._start = tmp_path / "limpieza", lambda ident, state: started.append(ident)
    machine._occupants = lambda _c, ram_kb: [{"name": "Emulador Android"}]
    return TestClient(app), machine, started


def test_status_and_detail(api):
    client, _, _ = api
    status = client.get("/machine/status").json()
    assert status["disk"]["free_gb"] == 12 and status["alerts"] == [] and status["cleaning"] is False and "occupants" not in status
    detail = client.get("/api/v1/machine/detail").json()
    assert detail["occupants"] == [{"name": "Emulador Android"}] and detail["clean"] is None
    assert client.get("/machine/clean").json() == {"state": "none"}


def test_processes_that_cannot_be_read_do_not_break_the_detail(api):
    client, machine, _ = api
    machine._occupants = lambda *_a, **_k: 1 / 0
    detail = client.get("/machine/detail").json()
    assert detail["occupants"] is None and detail["disk"]["free_gb"] == 12


def test_only_one_cleaning_at_a_time_and_nothing_comes_from_the_app(api):
    client, machine, started = api
    first = client.post("/machine/clean", json={"path": "/", "command": "rm"})
    again = client.post("/machine/clean")
    assert first.status_code == again.status_code == 202
    assert len(started) == 1 and again.json()["id"] == first.json()["id"] == started[0]
    assert client.get("/machine/status").json()["cleaning"] is True


def test_a_cleaning_that_died_does_not_stay_forever(api):
    client, machine, started = api
    client.post("/machine/clean")
    file = machine._state / "estado.json"
    old = json.loads(file.read_text()) | {"started_at": 1, "launched_at": 1}
    file.write_text(json.dumps(old))
    assert client.get("/machine/clean").json()["state"] == "failed"
    client.post("/machine/clean")
    assert len(started) == 2
    file.write_text(json.dumps(old))
    with cleaner.lock(machine._state):  # Hay un proceso limpiando de verdad.
        assert client.get("/machine/clean").json()["state"] == "running"


def test_a_cleaning_that_cannot_start_says_so(api):
    client, machine, _ = api

    def broken(*_a):
        raise OSError("sin memoria")

    machine._start = broken
    assert client.post("/machine/clean").status_code == 503
    assert client.get("/machine/clean").json()["state"] == "failed"


def test_an_older_bridge_without_titles_still_lists_its_agents():
    class Process:
        pid = 77

    class Service:
        class _execution_provider:
            _processes = {"j1": Process()}

    assert occupants.running_jobs(type("C", (), {"message_service": Service()})()) == {77: {"title": "Un agente trabajando"}}
    assert occupants.running_jobs(object()) == {}


def test_the_bridge_exposes_it():
    from backend.app.main import create_app
    paths = set(create_app().openapi()["paths"])
    assert {"/machine/status", "/machine/detail", "/machine/clean", "/api/v1/machine/status"} <= paths


def test_measuring_is_cached_between_requests():
    calls = []
    machine = Machine(None, probe=lambda: calls.append(1) or sample(time.time()))
    machine.status(), machine.status()
    assert len(calls) == 1


def test_la_memoria_es_la_propia_y_no_la_residente():
    """La suma de residentes daba 17 GB de simulador en una Mac de 16."""
    from backend.app.machine import occupants

    mine = occupants._own_kb(os.getpid(), 1)
    assert mine == 1 if not occupants.MAC else 5_000 < mine < 4_000_000
    assert occupants._own_kb(2 ** 30, 123) == 123  # Ya no está, o no se puede leer: vale la residente.
