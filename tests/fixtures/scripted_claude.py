"""Claude simulado para reinicios: sigue el guion que viene en el mensaje y anota cada renglón que recibe.

LOG=<archivo> obligatorio. Pasos: STREAM=<n> (n partes de 0,1 s), TOOL=<s> (herramienta que tarda), STEER (espera
un mensaje agregado), PERMISSION (pide permiso y espera), BG=<s> (deja una tarea de fondo que termina <s> después de
contestar), AMBIENTE (una tarea del propio Claude, que no termina nunca), HUERFANA (el chat se retoma con una tarea vieja: Claude la cierra con un resultado vacío antes de empezar), CALL=<archivo> (pide lo que dice ahí, {url, body}, desde un comando). Al final responde y espera que le cierren la entrada.
Como el Claude real (medido con la 2.1.355): con la entrada cerrada sigue hasta que terminan sus tareas de fondo, y al
terminar una abre un turno para contarlo. Un mensaje agregado con DEMORA=<s> tarda eso en contestarse y se puede interrumpir;
con SUBAGENTE lo de fondo es un subagente y una interrupción también lo corta (medido con el real);
con TOMA=<s> tarda eso en tomarlo, y con PIDE pide permiso antes de contestar.
"""

import json
import queue
import re
import subprocess
import sys
import threading
import time

first = sys.stdin.readline()
text = json.loads(first)["message"]["content"][0]["text"]
if "chat title" in text:  # El título del chat lo pide el Bridge aparte.
    print(json.dumps({"type": "result", "is_error": False, "result": "Prueba", "session_id": "title"}), flush=True)
    sys.exit(0)
if "LOG=" not in text:  # El revisor recibe el resultado, no el guion.
    print(json.dumps({"type": "result", "is_error": False, "result": "revisado", "session_id": "review"}), flush=True)
    sys.exit(0)
text = text[text.rindex("LOG="):]  # Sólo el pedido actual, no el historial.
log = open(re.search(r"LOG=(\S+)", text).group(1), "a", buffering=1)
log.write("START\n" + first)
session = sys.argv[sys.argv.index("--resume") + 1] if "--resume" in sys.argv else "scripted-session"
answer = []


def emit(obj):
    print(json.dumps({"session_id": session, **obj}), flush=True)


def read():
    line = sys.stdin.readline()
    if line:
        log.write(line)
    return json.loads(line) if line else None


def echo(payload):
    emit({"type": "user", "isReplay": True, "uuid": payload.get("uuid"), "message": payload["message"]})


kind = "local_agent" if "SUBAGENTE" in text else "local_bash"


def tasks(*ids):
    emit({"type": "system", "subtype": "background_tasks_changed", "tasks": [
        {"task_id": i, "task_type": kind, **({"ambient": True} if i == "propia" else {})} for i in ids]})


background = None
emit({"type": "system", "subtype": "init"})
if "HUERFANA" in text:
    emit({"type": "result", "is_error": False, "result": "", "num_turns": 0, "origin": {"kind": "task-notification"}})
    time.sleep(0.5)
    emit({"type": "system", "subtype": "init"})
emit({"type": "user", "isReplay": True, "uuid": "pedido", "message": json.loads(first)["message"]})
for step, value in re.findall(r"\b(STREAM|TOOL|STEER|PERMISSION|CALL|BG|AMBIENTE)(?:=([\d.]+(?!\S)|/\S+))?", text):
    if step == "STREAM":
        emit({"type": "stream_event", "event": {"type": "message_start"}})
        answer.append(" ".join(f"parte{i}" for i in range(int(value))))
        for i in range(int(value)):
            emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": f"parte{i} "}}})
            time.sleep(0.1)
        emit({"type": "assistant", "message": {"id": "m-stream", "content": [{"type": "text", "text": " ".join(answer)}]}})
    elif step == "TOOL":
        emit({"type": "assistant", "message": {"id": "m-tool", "content": [{"type": "tool_use", "id": "tool-1", "name": "Bash", "input": {"command": "sleep"}}]}})
        time.sleep(float(value))
        emit({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": "salida de la herramienta"}]}})
        answer.append("herramienta lista")
    elif step == "STEER":
        got = read()
        echo(got)
        answer.append("agregado: " + got["message"]["content"][0]["text"])
    elif step == "BG":
        background = float(value)
        tasks("fondo")
    elif step == "AMBIENTE":
        tasks("propia")
        answer.append("con tarea propia")
    elif step == "CALL":
        with open(value) as f:
            call = json.load(f)
        done = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-X", "POST", call["url"], "-H", "Content-Type: application/json", "-d", json.dumps(call["body"])],
                              capture_output=True, text=True)
        answer.append(f"respuesta {done.stdout}")
    else:
        emit({"type": "control_request", "request_id": "req-1", "request": {"subtype": "can_use_tool", "tool_name": "Bash", "input": {"command": "rm x"}, "description": "Borrar"}})
        got = read()
        answer.append("permiso: " + got["response"]["response"]["behavior"])
emit({"type": "result", "is_error": False, "result": " · ".join(answer) or "listo", "num_turns": 1, "usage": {"input_tokens": 10, "output_tokens": 5}})
lines = queue.Queue()
threading.Thread(target=lambda: [lines.put(line) for line in iter(read, None)] + [lines.put(None)], daemon=True).start()
ends = time.monotonic() + background if background is not None else None
closed = False
while not closed or ends is not None:
    try:
        extra = lines.get(timeout=0.05)
    except queue.Empty:
        extra = {}
    if extra is None:
        closed = True
        log.write("CERRADA\n")
    elif extra.get("type") == "user":
        said = extra["message"]["content"][0]["text"]
        time.sleep(float((re.search(r"TOMA=([\d.]+)", said) or [0, 0])[1]))
        images = sum(block["type"] == "image" for block in extra["message"]["content"])
        echo(extra)
        if "detuvo este pedido" in said:
            said = "Detenido"
        if "PIDE" in said:
            emit({"type": "control_request", "request_id": "req-2", "request": {"subtype": "can_use_tool", "tool_name": "Bash", "input": {"command": "rm x"}, "description": "Borrar"}})
            got, others = lines.get(), []
            while got and got["type"] != "control_response":
                others.append(got)
                got = lines.get()
            for other in others:
                lines.put(other)
            said = "permiso " + got["response"]["response"]["behavior"] if got else "sin respuesta"
        until = time.monotonic() + float((re.search(r"DEMORA=([\d.]+)", said) or [0, 0])[1])
        stopped, later = False, []
        while time.monotonic() < until and not stopped:
            try:
                got = lines.get(timeout=0.05)
                stopped = (got or {}).get("request", {}).get("subtype") == "interrupt"
                if stopped and kind == "local_agent":
                    ends = None
                    log.write("FONDO CORTADO\n")
                    tasks()
                if (got or {}).get("type") == "user" and "detuvo este pedido" in got["message"]["content"][0]["text"]:
                    echo(got)
                    said = "Detenido"
                    break
                if not stopped:
                    later.append(got)
            except queue.Empty:
                pass
        for got in later:  # Lo que llegó mientras contestaba queda para después, también si lo interrumpen.
            lines.put(got)
        emit({"type": "result", "is_error": stopped, "subtype": "error_during_execution" if stopped else "success", "num_turns": 1,
              "result": "" if stopped else "extra: " + said.split("User message:\n")[-1].split("\n\n")[0] + (f" (+{images} imagen)" if images else "")})
    if ends is not None and time.monotonic() >= ends:
        ends = None
        log.write("FONDO TERMINADO\n")
        tasks()
        emit({"type": "system", "subtype": "init"})
        emit({"type": "result", "is_error": False, "result": "terminó lo de fondo", "num_turns": 1, "origin": {"kind": "task-notification"}})
log.write("END\n")
