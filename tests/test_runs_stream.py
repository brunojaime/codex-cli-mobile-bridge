"""El tablero de ejecuciones se lee una vez para todas las pantallas (caída de la Lenovo, 24/12/2026)."""
import asyncio
import time

from starlette.websockets import WebSocketState

from backend.app.infrastructure.realtime.job_stream_hub import JobStreamHub


class _Service:
    def __init__(self, seconds=0.0):
        self.reads, self.at_once, self.most, self.seconds = 0, 0, 0, seconds
        self.runs = [{"id": "a", "elapsed_seconds": 1}]
        self.fail = False

    def runs_overview(self):
        self.reads += 1
        self.at_once += 1
        self.most = max(self.most, self.at_once)
        time.sleep(self.seconds)
        self.at_once -= 1
        if self.fail:
            raise OSError("base ocupada")
        return {"runs": [{**run, "elapsed_seconds": self.reads} for run in self.runs]}


class _Screen:
    def __init__(self):
        self.client_state = self.application_state = WebSocketState.CONNECTED
        self.sent, self._gone = [], asyncio.Event()

    async def accept(self):
        pass

    async def send_json(self, payload):
        self.sent.append(payload)

    async def receive(self):
        await self._gone.wait()
        self.client_state = WebSocketState.DISCONNECTED
        return {"type": "websocket.disconnect"}

    async def close(self, *_, **__):
        self.application_state = WebSocketState.DISCONNECTED

    def leave(self):
        self._gone.set()


def _open(hub, service, count, **times):
    screens = [_Screen() for _ in range(count)]
    options = {"check_interval_seconds": 0.02, "heartbeat_seconds": 30.0, **times}
    return screens, [asyncio.create_task(hub.stream_runs(s, service=service, **options)) for s in screens]


async def _leave(screens, tasks):
    for screen in screens:
        screen.leave()
    await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)


async def _until(true, seconds=10):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "no pasó a tiempo"
        await asyncio.sleep(0.01)


def _kinds(screen):
    return [m["type"] for m in screen.sent]


def test_fifty_screens_share_one_read_at_a_time():
    async def run():
        service, hub = _Service(seconds=0.02), JobStreamHub(poll_interval_seconds=1)
        screens, tasks = _open(hub, service, 50)
        await _until(lambda: all(s.sent for s in screens) and service.reads >= 3)
        start, before = time.monotonic(), service.reads
        await asyncio.sleep(0.5)
        reads, turns = service.reads - before, (time.monotonic() - start) / 0.1
        await _leave(screens, tasks)
        assert service.most == 1
        assert reads <= turns + 2  # una lectura de 0,02 s cada 0,1 s, no una por pantalla
        assert all(s.sent[0]["type"] == "runs.overview" and len(s.sent) == 1 for s in screens)

    asyncio.run(run())


def test_a_screen_that_leaves_stops_asking_even_if_nothing_changes():
    async def run():
        service, hub = _Service(), JobStreamHub(poll_interval_seconds=1)
        screens, tasks = _open(hub, service, 3)
        await _until(lambda: all(s.sent for s in screens))
        await _leave(screens, tasks)
        reads = service.reads
        await asyncio.sleep(0.15)
        assert service.reads == reads

    asyncio.run(run())


def test_leaving_in_the_middle_of_a_read_does_not_cut_the_others():
    async def run():
        service, hub = _Service(seconds=0.1), JobStreamHub(poll_interval_seconds=1)
        screens, tasks = _open(hub, service, 2)
        await _until(lambda: service.at_once == 1)
        tasks[0].cancel()
        await _until(lambda: screens[1].sent)
        assert screens[1].sent and screens[1].sent[0]["type"] == "runs.overview"
        await _leave(screens, tasks)

    asyncio.run(run())


def test_changes_arrive_and_the_ping_follows_the_clock():
    async def run():
        service, hub = _Service(seconds=0.05), JobStreamHub(poll_interval_seconds=1)
        screens, tasks = _open(hub, service, 1, heartbeat_seconds=0.15)
        await _until(lambda: _kinds(screens[0]).count("ping") >= 2)
        service.runs = [{"id": "b", "elapsed_seconds": 1}]
        await _until(lambda: _kinds(screens[0]).count("runs.overview") == 2)
        await _leave(screens, tasks)
        assert [m for m in screens[0].sent if m["type"] == "runs.overview"][-1]["runs"][0]["id"] == "b"

    asyncio.run(run())


def test_a_failed_read_is_not_kept():
    async def run():
        service, hub = _Service(), JobStreamHub(poll_interval_seconds=1)
        service.fail = True
        screens, tasks = _open(hub, service, 2)
        results = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)
        assert all(isinstance(r, OSError) for r in results)
        service.fail = False
        screens, tasks = _open(hub, service, 1)
        await _until(lambda: screens[0].sent)
        await _leave(screens, tasks)
        assert screens[0].sent[0]["type"] == "runs.overview"

    asyncio.run(run())
