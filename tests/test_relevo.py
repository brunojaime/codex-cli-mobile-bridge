import importlib.util
import subprocess
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "relevo", Path(__file__).resolve().parents[1] / "scripts" / "relevo.py"
)
relevo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(relevo)


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, text=True, capture_output=True).stdout.strip()


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "app"
    repo.mkdir()
    sh(repo, "git", "init", "-q", "-b", "main")
    sh(repo, "git", "config", "user.name", "t")
    sh(repo, "git", "config", "user.email", "t@example.invalid")
    (repo / ".gitignore").write_text("node_modules/\n")
    (repo / "a.txt").write_text("base\n")
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-qm", "base")
    sh(repo, "git", "remote", "add", "origin", "https://github.com/x/app-real.git")
    return repo


def test_snapshot_keeps_local_state_and_excludes_secrets(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "a.txt").write_text("base\nwip\n")
    (repo / "nuevo.txt").write_text("nuevo\n")
    (repo / "staged.txt").write_text("staged\n")
    sh(repo, "git", "add", "staged.txt")
    (repo / ".env").write_text("TOKEN=valor\n")  # no ignorado: igual debe excluirse
    (repo / ".dev.vars").write_text("K=v\n")
    (repo / ".env.example").write_text("TOKEN=\n")
    nested = repo / "anidado"
    nested.mkdir()
    sh(nested, "git", "init", "-q")
    sh(nested, "git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "--allow-empty", "-m", "x")
    before_status = sh(repo, "git", "status", "--porcelain")
    before_head = sh(repo, "git", "rev-parse", "HEAD")

    snap = relevo.snapshot(repo, "t", "lenovo")

    assert sh(repo, "git", "status", "--porcelain") == before_status
    assert sh(repo, "git", "rev-parse", "HEAD") == before_head
    files = set(sh(repo, "git", "ls-tree", "-r", "--name-only", snap["commit"]).splitlines())
    assert {"a.txt", "nuevo.txt", "staged.txt", ".env.example"} <= files
    assert ".env" not in files and ".dev.vars" not in files and "anidado" not in files
    assert sh(repo, "git", "show", f"{snap['commit']}:a.txt") == "base\nwip"
    assert any("anidado" in e for e in snap["excluded"])
    # repetir sin cambios produce el mismo árbol
    assert relevo.snapshot(repo, "t2", "lenovo")["tree"] == snap["tree"]


def test_clean_repo_reuses_head(tmp_path):
    repo = make_repo(tmp_path)
    snap = relevo.snapshot(repo, "t", "lenovo")
    assert snap["commit"] == sh(repo, "git", "rev-parse", "HEAD")


def test_secret_inventory_lists_names_without_values(tmp_path):
    repo = make_repo(tmp_path)
    (repo / ".gitignore").write_text(".env\n")
    (repo / ".env").write_text("export API_TOKEN=supersecreto\nOTRO=x\n")
    inv = relevo.secret_inventory(repo)
    assert inv == [{"file": ".env", "keys": ["API_TOKEN", "OTRO"]}]
    assert "supersecreto" not in repr(inv)


def test_repo_name_from_remote_and_redaction(tmp_path):
    repo = make_repo(tmp_path)
    info = relevo.repo_info(repo)
    assert info["name"] == "app-real" and info["local_name"] == "app"
    assert "hunter2" not in relevo.redact("la password: hunter2 y token=abcd1234")
    assert relevo.is_secret_path("src/.env.local") and not relevo.is_secret_path(".env.example")


def test_messages_fit_bridge_limit(tmp_path):
    repo = make_repo(tmp_path)
    info = relevo.repo_info(repo)
    snap = relevo.snapshot(repo, "t", "lenovo")
    dest = {"projects_root": "/home/batata/Projects"}
    chats = ["### chat\n" + "- x " * 3000] * 3
    msg = relevo.context_message(info, snap, "relevo/lenovo-1", "batata", "lenovo",
                                 "/home/batata/Projects/app-real", chats, [], [])
    assert len(msg) <= 10000
    prep = relevo.prep_message(info, snap, "relevo/lenovo-1", dest, "lenovo", on_dest=True)
    assert snap["commit"] in prep and "app-real-relevo" in prep and "FETCH_HEAD" in prep


def _session(sid, active, content=""):
    stages = [{"job_id": "job-" + sid, "job_status": "running" if active else "completed"}]
    return {"id": sid, "current_run": {"is_active": active, "stages": stages},
            "messages": [{"role": "assistant", "content": content}]}


def test_close_sessions_steering_then_summary(monkeypatch):
    calls, polls = [], {"n": 0}

    def fake_http(method, url, body=None, socks5=None, timeout=30):
        calls.append((method, url, body))
        if url.endswith("/steer"):
            assert "NO ejecutes `relevo`" in body["message"]
            return {"steered": True}
        polls["n"] += 1
        return _session("a", False, "listo\nRELEVO_CIERRE\nObjetivo: x\nPendiente: y")

    monkeypatch.setattr(relevo, "http", fake_http)
    out = relevo.close_sessions([("http://b", _session("a", True))], wait_s=5, poll_s=0)
    assert out["a"]["via"] == "cerró por steering"
    assert out["a"]["summary"].startswith("Objetivo: x")
    assert not any(u.endswith("/cancel") for _, u, _ in calls)


def test_close_sessions_fallback_cancels_only_after_wait(monkeypatch):
    calls = []

    def fake_http(method, url, body=None, socks5=None, timeout=30):
        calls.append(url)
        if url.endswith("/steer"):
            raise RuntimeError("HTTP 409 This job cannot be redirected while it runs.")
        if url.endswith("/cancel") or url.endswith("/message"):
            return {}
        return _session("b", True)

    monkeypatch.setattr(relevo, "http", fake_http)
    out = relevo.close_sessions([("http://b", _session("b", True)), ("http://b", _session("c", False))],
                                wait_s=0, poll_s=0)
    assert out["b"]["via"].startswith("cancelado tras espera (steering no disponible")
    assert out["c"]["via"] == "inactivo"
    assert calls.index("http://b/jobs/job-b/cancel") > calls.index("http://b/message") > calls.index("http://b/jobs/job-b/steer")
    assert not any("job-c" in u for u in calls)


def test_close_sessions_queues_close_when_steering_rejected(monkeypatch):
    state = {"queued": False}

    def fake_http(method, url, body=None, socks5=None, timeout=30):
        if url.endswith("/steer"):
            raise RuntimeError("HTTP 409")
        if url.endswith("/message"):
            assert body["session_id"] == "d" and "RELEVO_CIERRE" in body["message"]
            state["queued"] = True
            return {"job_id": "q"}
        return _session("d", False, "RELEVO_CIERRE\nHecho: z") if state["queued"] else _session("d", True)

    monkeypatch.setattr(relevo, "http", fake_http)
    out = relevo.close_sessions([("http://b", _session("d", True))], wait_s=5, poll_s=0)
    assert out["d"]["via"].startswith("cerró con mensaje de cierre encolado")
    assert out["d"]["summary"] == "Hecho: z"


def test_mesh_helpers():
    cfg = {"bridges": ["http://127.0.0.1:8000"], "tailnet_bridge": "http://100.1.1.1:8000"}
    assert relevo.remote_bridge(cfg) == "http://100.1.1.1:8000"
    assert relevo.remote_bridge({"bridges": ["http://b"]}) == "http://b"
    assert relevo.map_path("/home/u/P/rd/tmp/x", "/home/u/P", "/Users/u/Projects") == "/Users/u/Projects/rd/tmp/x"
    assert relevo.map_path("/home/u/Px/rd", "/home/u/P", "/Users/u/Projects") == "/home/u/Px/rd"
    assert relevo.claude_project_dir("/home/u/P/nienfos.com").name == "-home-u-P-nienfos-com"


def test_worktree_wip_is_saved_in_its_own_branch_without_touching_it(tmp_path):
    repo = make_repo(tmp_path)
    wt = repo / "tmp" / "feat-x"
    sh(repo, "git", "worktree", "add", "-q", "-b", "feat/x", str(wt))
    (wt / "a.txt").write_text("base\ncambio en worktree\n")
    (wt / "nuevo.txt").write_text("nuevo\n")
    (wt / ".env").write_text("TOKEN=secreto\n")
    before = sh(wt, "git", "status", "--porcelain")
    head = sh(wt, "git", "rev-parse", "HEAD")
    [item] = relevo.snapshot_worktrees(repo, "20261126-000000", "lenovo")
    assert item["rel"] == "tmp/feat-x" and item["branch"] == "feat/x" and item["dirty"]
    assert item["snapshot_branch"] == "relevo/wt-lenovo-20261126-000000-feat-x"
    assert any(".env" in e for e in item["excluded"])
    # la copia de trabajo y su rama quedan como estaban
    assert sh(wt, "git", "status", "--porcelain") == before
    assert sh(wt, "git", "rev-parse", "HEAD") == head
    snap = sh(repo, "git", "rev-parse", item["snapshot_branch"])
    assert sh(repo, "git", "show", f"{snap}:a.txt").endswith("cambio en worktree")
    assert ".env" not in sh(repo, "git", "ls-tree", "-r", "--name-only", snap)
    # en "otro equipo": recrear la copia con los pasos del mensaje deja el mismo árbol
    other = tmp_path / "dest"
    sh(tmp_path, "git", "clone", "-q", str(repo), str(other))
    sh(other, "git", "fetch", "-q", "origin", f"{item['snapshot_branch']}:{item['snapshot_branch']}", "feat/x:feat/x")
    steps = relevo.worktree_steps(str(other), [item])
    assert "worktree add" in steps and item["tree"] in steps
    dest_wt = other / "tmp" / "feat-x"
    sh(other, "git", "worktree", "add", "-q", str(dest_wt), "feat/x")
    sh(dest_wt, "git", "read-tree", "-u", "--reset", item["snapshot_branch"])
    sh(dest_wt, "git", "reset", "-q")
    assert (dest_wt / "a.txt").read_text().endswith("cambio en worktree\n")
    assert (dest_wt / "nuevo.txt").exists() and not (dest_wt / ".env").exists()
    assert sh(dest_wt, "git", "rev-parse", "HEAD") == head
    idx = tmp_path / "idx"
    env = dict(__import__("os").environ, GIT_INDEX_FILE=str(idx))
    for args in (["read-tree", "HEAD"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=dest_wt, env=env, check=True)
    tree = subprocess.run(["git", "write-tree"], cwd=dest_wt, env=env, check=True, text=True,
                          capture_output=True).stdout.strip()
    assert tree == item["tree"]


def test_clean_worktree_travels_without_snapshot_branch(tmp_path):
    repo = make_repo(tmp_path)
    sh(repo, "git", "worktree", "add", "-q", "-b", "feat/y", str(repo / "tmp" / "y"))
    [item] = relevo.snapshot_worktrees(repo, "s", "mac")
    assert not item["dirty"] and item["snapshot_branch"] is None


def test_import_claude_chats_sends_transcript_and_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECTS_DIR", str(tmp_path / "claude"))
    ws = "/home/u/P/rd"
    folder = relevo.claude_project_dir(ws)
    folder.mkdir(parents=True)
    sid = "d6380de0-feac-40f5-af6f-bd08fb15fa11"
    (folder / f"{sid}.jsonl").write_text('{"cwd":"/home/u/P/rd"}\n')
    sent = []

    def fake_http(method, url, body=None, socks5=None, timeout=30):
        sent.append((url, body))
        return {"session_id": "nuevo"}

    monkeypatch.setattr(relevo, "http", fake_http)
    details = [
        {"id": "a" * 36, "provider_session_id": f"claude:{sid}", "workspace_path": ws, "title": "rd",
         "agent_configuration": {"agents": [{"agent_id": "generator", "model": "claude-opus-5-5"}]}},
        {"id": "b" * 36, "provider_session_id": "claude:00000000-0000-0000-0000-000000000000",
         "workspace_path": ws},
        {"id": "c" * 36, "provider_session_id": "thread-codex", "workspace_path": ws},
    ]
    done, notes = relevo.import_claude_chats(details, "http://dest", None, "/home/u/P", "/Users/u/Projects")
    assert [d["destino"] for d in done] == ["nuevo"]
    url, body = sent[0]
    assert url == "http://dest/relevo/import-session"
    assert body["workspace_path"] == "/Users/u/Projects/rd" and body["model"] == "claude-opus-5-5"
    assert body["path_from"] == "/home/u/P" and body["claude_session_id"] == sid
    assert len(notes) == 1 and "no encontré" in notes[0]


def test_resumed_message_mentions_paths_and_worktrees():
    info = {"name": "rd", "branch": "main"}
    wt = [{"rel": "tmp/x", "branch": "feat/x", "head": "a" * 40, "snapshot_branch": "relevo/wt-l-s-x",
           "wip": 3, "tree": "t" * 40, "excluded": []}]
    msg = relevo.sync_context_message(info, "h" * 40, "mac", "lenovo", "/Users/u/Projects/rd", [], [], wt,
                                      resumed_from="/home/u/P/rd")
    assert "MISMA conversación" in msg and "/home/u/P/rd" in msg and "relevo/wt-l-s-x" in msg
    assert len(msg) < 9500
