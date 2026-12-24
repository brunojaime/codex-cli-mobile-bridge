"""Codex simulado (app-server y exec) para reinicios: anota lo que recibe en SCRIPTED_CODEX_LOG y tarda SCRIPTED_CODEX_STEPS × 0,1 s."""
import json
import os
import sys
import threading
import time

log = open(os.environ["SCRIPTED_CODEX_LOG"], "a", buffering=1)
steps = int(os.environ.get("SCRIPTED_CODEX_STEPS", "20"))
if "exec" in sys.argv:
    asked = sys.stdin.read()
    if "chat title" in asked:  # El título del chat lo pide el Bridge aparte.
        sys.exit(0)
    log.write("START\n" + asked.replace("\n", " ")[-200:] + "\n")


def emit(obj):
    print(json.dumps(obj), flush=True)


if "exec" in sys.argv:
    out = sys.argv[sys.argv.index("-o") + 1]
    emit({"type": "thread.started", "thread_id": "thread-exec"})
    for i in range(steps):
        emit({"type": "item.completed", "item": {"id": f"c{i}", "type": "command_execution", "command": f"paso {i}", "exit_code": 0}})
        time.sleep(0.1)
    with open(out, "w") as f:
        f.write("respuesta de exec")
    emit({"type": "turn.completed"})
    log.write("END\n")
    sys.exit(0)

steers: list[str] = []
seen: list[str] = []


def turn():
    emit({"method": "turn/started", "params": {"threadId": "thread-1", "turn": {"id": "turn-1"}}})
    for i in range(steps):
        emit({"method": "item/agentMessage/delta", "params": {"itemId": "final", "delta": f"parte{i} "}})
        time.sleep(0.1)
    text = "".join(f"parte{i} " for i in range(steps)) + "".join(f"[{s}]" for s in steers)
    emit({"method": "item/completed", "params": {"item": {"id": "final", "type": "agentMessage", "phase": "final_answer", "text": text}}})
    emit({"method": "turn/completed", "params": {"turn": {"id": "turn-1"}}})


for line in sys.stdin:
    request = json.loads(line)
    if "chat title" in line:
        break
    seen.append(request["method"])
    if request["method"] == "turn/start":
        log.write("\n".join(["START", *seen]) + "\n")
    elif request["method"] == "turn/steer":
        log.write("turn/steer\n")
    if request["method"] in {"thread/start", "thread/resume"}:
        emit({"id": request["id"], "result": {"thread": {"id": "thread-1"}}})
    elif request["method"] == "turn/start":
        emit({"id": request["id"], "result": {}})
        threading.Thread(target=turn).start()
    elif request["method"] == "turn/steer":
        steers.append(request["params"]["input"][0]["text"])
        emit({"id": request["id"], "result": {}})
    elif "id" in request:
        emit({"id": request["id"], "result": {}})
