"""Claude simulado para reinicios: sigue el guion que viene en el mensaje y anota cada renglón que recibe.

LOG=<archivo> obligatorio. Pasos: STREAM=<n> (n partes de 0,1 s), TOOL=<s> (herramienta que tarda), STEER (espera
un mensaje agregado), PERMISSION (pide permiso y espera), CALL=<archivo> (pide lo que dice ahí, {url, body}, desde un comando). Al final responde y espera que le cierren la entrada.
"""

import json
import re
import subprocess
import sys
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
    emit({"type": "user", "uuid": payload.get("uuid"), "message": payload["message"]})


emit({"type": "system", "subtype": "init"})
for step, value in re.findall(r"\b(STREAM|TOOL|STEER|PERMISSION|CALL)(?:=([\d.]+(?!\S)|/\S+))?", text):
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
while (extra := read()) is not None:
    echo(extra)
    emit({"type": "result", "is_error": False, "result": "extra: " + extra["message"]["content"][0]["text"], "num_turns": 1})
log.write("END\n")
