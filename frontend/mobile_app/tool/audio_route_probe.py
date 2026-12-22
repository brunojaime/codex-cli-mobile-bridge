#!/usr/bin/env python3
"""Mide por dónde sale el audio de Equipo en un Android (emulador o teléfono).

Con el APK de tool/audio_route_probe.dart instalado y abierto:
    python3 tool/audio_route_probe.py speaker|earpiece|bluetooth ESCENARIO [SERIAL]
Escenarios: corto (frases + turno + interrupción), pausa (>6 s sin audio),
texto (escribiendo, sin micrófono), larga (frases de 16 s),
llamada (entra una llamada de teléfono; sólo emulador), fondo (ir a otra app y volver).
Para no pisar la app DEV instalada (otra firma), compilar con otro applicationId
en el flavor dev y su google-services.json, o pasar PROBE_APP. El emulador no trae
auricular: ver docs/equipo-salida-de-audio.md.
Lee `dumpsys audio` y AudioFlinger varias veces por segundo e imprime cada cambio; al final, qué
salidas tuvo el audio de voz mientras sonaba. Sale con 1 si hubo una distinta.
"""
import collections, http.server, json, os, queue, re, subprocess, sys, threading, time

APP = os.environ.get("PROBE_APP", "io.github.brunojaime.codexmobilebridge.probe")
WANTED = {"speaker": "speaker", "earpiece": "earpiece", "bluetooth": "bluetooth_sco"}
commands: "queue.Queue[str]" = queue.Queue()
polled = threading.Event()


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        polled.set()
        try:
            body = commands.get_nowait().encode()
        except queue.Empty:
            body = b""
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def adb(*args):
    base = ["adb"] + (["-s", SERIAL] if SERIAL else [])
    return subprocess.run(base + list(args), capture_output=True, text=True, timeout=20).stdout


def grab(text, pattern, default="-"):
    found = re.search(pattern, text)
    return found.group(1).strip() if found else default


def snapshot(pid):
    text = adb("shell", "dumpsys audio; echo =====; dumpsys media.audio_flinger")
    text, _, flinger = text.partition("\n=====\n")
    playing = set()
    for thread in re.split(r"\nOutput thread ", flinger)[1:]:
        tracks = re.search(r"\n  \d+ Tracks of which [1-9]\d* are active\n(.*?)\n  \d+ Effect", thread, re.S)
        # A voice track of our process is mixing there (the silent one of
        # VoiceAudioRoute too: same usage, same output).
        if tracks and re.search(rf"\byes\s+{pid}\b", tracks.group(1)):
            playing.add(grab(thread, r"Output devices: \S+ \(AUDIO_DEVICE_OUT_(\w+)").lower())
    voice = text[text.find("- STREAM_VOICE_CALL:"):][:500]
    client = re.search(r"\[CommunicationRouteClient: .*?type:(\w+)", text)
    return {
        "modo": grab(text, r"Actual mode = MODE_(\S+)"),
        "elegida": client.group(1) if client else "-",
        "activa": grab(text, r"Active communication device: .*?type:(\S+)"),
        "vol_voz": grab(voice, r"streamVolume:(\d+)"),
        "suena_por": ",".join(sorted(playing)) or "-",
    }


def steps(kind, output):
    talk = lambda **k: json.dumps({"do": "talk", **k})
    tap = lambda *a: (lambda: adb(*([] if a[0] == "emu" else ["shell"]), *a))
    yield 0, "abre", json.dumps({"do": "open", "output": output, "text": kind in ("texto", "larga")})
    if kind == "corto":
        yield 4, "habla (turno 1)", talk(think=1500, sentences=2)
        yield 15, "habla (turno 2)", talk(think=1500, sentences=5)
        yield 10, "interrumpe hablando", talk(think=1500, sentences=2)
        yield 14, "fin", None
    elif kind == "pausa":
        yield 12, "habla tras 12 s callado", talk(think=11000, sentences=2)
        yield 26, "habla otra vez", talk(think=1000, sentences=1)
        yield 10, "fin", None
    elif kind == "texto":
        write = lambda t: json.dumps({"do": "write", "think": t, "sentences": 15})
        yield 2, "escribe (respuesta larga)", write(1000)
        yield 47, "escribe tras una pausa", json.dumps({"do": "write", "think": 7000, "sentences": 2})
        yield 13, "fin", None
    elif kind == "larga":
        # One long sentence with the microphone off, after a silence.
        yield 1, "escribe (frases de 16 s)", json.dumps({"do": "write", "think": 500, "sentences": 3, "clip": 16})
        yield 38, "fin", None
    elif kind == "llamada":
        # A phone call during the reply (emulator only): it takes the audio
        # and, when it ends, the reply goes on where it was.
        yield 1, "escribe (frases de 16 s)", json.dumps({"do": "write", "think": 500, "sentences": 3, "clip": 16})
        yield 6, "entra una llamada", tap("emu", "gsm", "call", "5551234")
        yield 3, "atiende", tap("input", "keyevent", "CALL")
        yield 5, "corta", tap("emu", "gsm", "cancel", "5551234")
        yield 25, "fin", None
    elif kind == "fondo":
        yield 4, "habla", talk(think=1000, sentences=4)
        yield 6, "va al inicio", tap("input", "keyevent", "HOME")
        yield 14, "vuelve", tap("monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
        yield 3, "habla", talk(think=1500, sentences=2)
        yield 14, "fin", None


def wait_app():
    """The app asks for its next step five times a second."""
    for _ in range(100):
        if polled.is_set():
            return
        time.sleep(0.1)
    sys.exit(f"{APP} no pide pasos: ¿está instalado el APK de prueba?")


def main():
    output, kind = sys.argv[1], sys.argv[2]
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 8931), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    adb("shell", "am", "force-stop", APP)
    adb("logcat", "-c")
    adb("shell", "pm", "grant", APP, "android.permission.RECORD_AUDIO")
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    wait_app()
    pid = adb("shell", "pidof", APP).strip()
    start, last, seen, bad = time.time(), None, collections.Counter(), []

    def watch(seconds):
        nonlocal last
        until = time.time() + seconds
        while time.time() < until:
            now = snapshot(pid)
            if now["suena_por"] != "-":
                key = (now["suena_por"], now["vol_voz"], now["modo"])
                seen[key] += 1
                if any(not d.startswith(WANTED[output]) for d in now["suena_por"].split(",")):
                    bad.append(round(time.time() - start, 1))
            if now != last:
                print(f"{time.time() - start:6.1f}s  " + "  ".join(f"{k}={v}" for k, v in now.items()))
                last = now
            time.sleep(0.1)

    for wait, label, action in steps(kind, output):
        watch(wait)
        print(f"{time.time() - start:6.1f}s  >>> {label}")
        if callable(action):
            action()
        elif action:
            commands.put(action)
    print("PROBE", *re.findall(r"PROBE (?!command)(.*)", adb("logcat", "-d", "-s", "flutter:I")), sep="\n    ")
    print("mientras sonaba:", {" / ".join(k): v for k, v in seen.items()})
    print("SALIDA EQUIVOCADA en", bad) if bad else print("siempre por", output)
    print(adb("logcat", "-d", "-v", "time", "-s", "flutter:I", "VoiceAudioRoute:V"), file=open("/tmp/probe-logcat.txt", "w"))
    sys.exit(1 if bad or not seen else 0)


SERIAL = sys.argv[3] if len(sys.argv) > 3 else ""
if __name__ == "__main__":
    main()
