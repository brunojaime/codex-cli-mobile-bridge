"""El Bridge de las pruebas no sobrevive a las pruebas, aunque las corten a la mitad."""
import signal
import subprocess
import sys
import time

import pytest

from tests.bridge_process import ROOT, BridgeProcess

CUT = """import sys, time
from pathlib import Path
from tests.bridge_process import BridgeProcess
bridge = BridgeProcess(Path(sys.argv[1]))
bridge.start(); bridge.stop(); bridge.start()
print(bridge.process.pid, flush=True)
time.sleep(60)"""


def alive(pid: int) -> bool:
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


@pytest.mark.parametrize("cut", [signal.SIGTERM, signal.SIGKILL])
def test_it_closes_when_the_tests_are_cut(tmp_path, cut):
    tests = subprocess.Popen([sys.executable, "-c", CUT, str(tmp_path)], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    pid = 0
    try:
        pid = int(tests.stdout.readline())
        assert alive(pid)
        tests.send_signal(cut)
        tests.wait(10)
        end = time.monotonic() + 10
        while alive(pid) and time.monotonic() < end:
            time.sleep(.05)
        assert not alive(pid)
    finally:
        tests.kill()
        tests.wait(10)
        tests.stdout.close()
        if pid and alive(pid):
            subprocess.run(["kill", "-9", str(pid)])


def test_it_closes_when_a_test_forgets_it(tmp_path):
    bridge = BridgeProcess(tmp_path)
    bridge.start()
    assert alive(bridge.process.pid)
    BridgeProcess.close_all()  # Lo que hace ``conftest.py`` después de cada prueba.
    assert not alive(bridge.process.pid) and not BridgeProcess.opened
