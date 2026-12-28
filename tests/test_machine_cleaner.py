"""Limpiar borra sólo lo que se puede volver a tener. Todo pasa en carpetas de prueba."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from backend.app.machine import cleaner as c

DAY = 86400
ENV = {**os.environ, "GIT_AUTHOR_NAME": "p", "GIT_AUTHOR_EMAIL": "p@p", "GIT_COMMITTER_NAME": "p", "GIT_COMMITTER_EMAIL": "p@p", "GIT_CONFIG_GLOBAL": "/dev/null"}


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def age(top: Path, days: float = 5) -> None:
    then = time.time() - days * DAY
    for folder, dirs, files in os.walk(top):
        for name in [*files, *dirs]:
            os.utime(Path(folder, name), (then, then), follow_symlinks=False)
    os.utime(top, (then, then))


class World:
    def __init__(self, tmp: Path) -> None:
        self.home = tmp / "home"
        self.projects = self.home / "Projects"
        self.temp = tmp / "tmp"
        self.remote = tmp / "github.git"
        self.state = self.home / ".local/state/limpieza"
        for path in (self.projects, self.temp, self.home / ".cache", self.home / "servicios", self.home / "chats"):
            path.mkdir(parents=True)
        sh(tmp, "init", "-q", "--bare", "-b", "main", str(self.remote))
        seed = tmp / "seed"
        sh(tmp, "clone", "-q", str(self.remote), str(seed))
        (seed / ".gitignore").write_text("node_modules\n.venv\ndist\n.env\n.wrangler\n*.log\n")
        (seed / "app.js").write_text("1")
        sh(seed, "checkout", "-qb", "main")
        sh(seed, "add", "."), sh(seed, "commit", "-qm", "uno"), sh(seed, "push", "-q", "origin", "main")
        self.open, self.active = "", set()

    def copy(self, name: str, deps: bool = True) -> Path:
        path = self.projects / name
        sh(self.projects, "clone", "-q", str(self.remote), str(path))
        if deps:
            (path / "node_modules/x").mkdir(parents=True)
            (path / "node_modules/x/i.js").write_text("x" * 5000)
        age(path)
        return path

    def commit(self, path: Path, message: str = "dos", push: bool = False) -> None:
        (path / "app.js").write_text(message)
        sh(path, "commit", "-qam", message)
        if push:
            sh(path, "push", "-q", "origin", "HEAD")
        age(path)

    def cleaner(self, **kw) -> c.Cleaner:
        where = c.Places(home=self.home, roots=[self.projects], temp=[self.temp], caches=[(self.home / ".cache/uv", ("uv",))], state=self.state,
                         services=[self.home / "servicios"], chats=[self.home / "chats"], disk=self.home, keep=kw.pop("keep", set()))
        return c.Cleaner(where, trusted=lambda url: url == str(self.remote), look=lambda: self.open, running=lambda: self.active, settle=0, **kw)

    def clean(self, **kw) -> dict:
        self.state.mkdir(parents=True, exist_ok=True)
        return self.cleaner(**kw).go()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def names(report: dict, kind: str) -> list[str]:
    return next((r["names"] for r in report["removed"] if r["kind"] == kind), [])


def reason(report: dict, name: str) -> str:
    return next((k["reason"] for k in report["kept"] if name in k["names"]), "")


def test_an_uploaded_idle_copy_goes_and_leaves_a_recipe(world):
    path = world.copy("work-terminada")
    head = sh(path, "rev-parse", "HEAD")
    report = world.clean()
    assert not path.exists() and names(report, "copies") == ["work-terminada"] and report["state"] == "done"
    log = [json.loads(line) for line in (world.state / "registro.jsonl").read_text().splitlines()]
    row = next(r for r in log if r.get("kind") == "copies")
    assert row["repos"] == [{"repo": ".", "branch": "main", "commit": head, "remote": str(world.remote)}]
    assert not list((world.state / "cuarentena").iterdir())
    assert c.status(world.state)["state"] == "done"


def test_dry_run_touches_nothing(world):
    path = world.copy("work-terminada")
    report = world.clean(dry=True)
    assert names(report, "copies") == ["work-terminada"] and path.exists() and not (world.state / "estado.json").exists()


def _changed(world, path):
    (path / "app.js").write_text("sin guardar")


def _stash(world, path):
    (path / "app.js").write_text("aparte")
    sh(path, "stash")


def _ahead(world, path):
    world.commit(path)


def _other_branch(world, path):
    sh(path, "checkout", "-qb", "otra"), world.commit(path), sh(path, "checkout", "-q", "main")


def _tag(world, path):
    sh(path, "checkout", "-q", "--detach"), world.commit(path), sh(path, "tag", "v1"), sh(path, "checkout", "-q", "main")


def _untracked(world, path):
    (path / "notas.txt").write_text("importante")


def _env(world, path):
    (path / ".env").write_text("CLAVE=1")


def _database(world, path):
    (path / ".wrangler/state").mkdir(parents=True)
    (path / ".wrangler/state/d1.sqlite").write_text("datos")


def _bundle(world, path):
    (path / "dist").mkdir()
    (path / "dist/app.aab").write_text("entrega")


def _worktree(world, path):
    sh(path, "worktree", "add", "-q", str(world.home / "aparte"), "-b", "w")


def _hidden(world, path):
    sh(path, "update-index", "--skip-worktree", "app.js")
    (path / "app.js").write_text("oculto")


def _merge(world, path):
    (path / ".git/MERGE_HEAD").write_text(sh(path, "rev-parse", "HEAD"))


def _no_github(world, path):
    sh(path, "remote", "set-url", "origin", str(world.home / "nada"))


def _deleted_remote(world, path):
    sh(path, "remote", "remove", "origin")


@pytest.mark.parametrize("damage,why", [
    (_changed, "cambios sin guardar"), (_stash, "stash"), (_ahead, "sin subir"), (_other_branch, "sin subir"), (_tag, "sin subir"),
    (_untracked, "sueltos"), (_env, "sueltos"), (_database, "sueltos"), (_bundle, "sueltos"), (_worktree, "worktree"), (_hidden, "ocultos"),
    (_merge, "a medias"), (_no_github, "GitHub"), (_deleted_remote, "GitHub"),
])
def test_anything_not_uploaded_is_kept(world, damage, why):
    path = world.copy("work-dudosa", deps=False)
    damage(world, path)
    age(path)
    report = world.clean()
    assert path.exists() and not names(report, "copies")
    assert why in reason(report, "work-dudosa")
    assert sh(path, "status", "--porcelain") is not None


def test_a_dubious_idle_copy_only_loses_what_reinstalls_itself(world):
    path = world.copy("work-dudosa")
    _env(world, path), _bundle(world, path), age(path)
    (path / "servicio/node_modules/y").mkdir(parents=True)  # Sin nada versionado al lado: también se vuelve a instalar.
    age(path)
    report = world.clean()
    assert not (path / "node_modules").exists() and (path / ".env").read_text() == "CLAVE=1" and (path / "dist/app.aab").exists()
    assert names(report, "deps") == ["work-dudosa"] and "borré sólo sus dependencias" in reason(report, "work-dudosa")


def test_versioned_or_private_folders_with_that_name_stay(world):
    path = world.copy("work-dudosa", deps=False)
    (path / "build").mkdir()
    (path / "build/receta.sh").write_text("x")
    sh(path, "add", "build")
    (path / ".private/node_modules").mkdir(parents=True)
    (path / ".private/node_modules/k").write_text("x")
    age(path)
    world.clean()
    assert (path / "build/receta.sh").exists() and (path / ".private/node_modules/k").exists()


def _used_by_process(world, path):
    world.open = f"node {path}/server.js"


def _used_relative(world, path):
    world.open = "x\nn/otra/ruta/Projects/work-enuso\n"


def _used_by_service(world, path):
    (world.home / "servicios/com.x.plist").write_text(f"<string>{path}/run.sh</string>")


def _used_by_chat(world, path):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 1800))
    row = {"timestamp": stamp, "cwd": "/x", "message": {"content": [{"type": "tool_use", "input": {"command": "cd ~/Projects/work-enuso && npm test"}}]}}
    (world.home / "chats/a.jsonl").write_text(json.dumps(row) + "\n{a medio")


def _linked(world, path):
    other = world.projects / "original/node_modules/@x"
    other.mkdir(parents=True)
    keeper = world.copy("work-otra", deps=False)
    (keeper / "node_modules/@x").mkdir(parents=True)
    os.symlink(path, keeper / "node_modules/@x/p")
    _env(world, keeper), age(keeper)


def _recent(world, path):
    (path / "app.js").touch()


def _synced(world, path):
    (path / ".stfolder").mkdir()


@pytest.mark.parametrize("use", [_used_by_process, _used_relative, _used_by_service, _used_by_chat, _linked, _recent, _synced])
def test_a_copy_in_use_is_not_touched_at_all(world, use):
    path = world.copy("work-enuso")
    use(world, path)
    report = world.clean()
    assert (path / "node_modules/x/i.js").exists() and reason(report, "work-enuso")


def test_marked_to_keep(world):
    path = world.copy("work-guardar")
    world.clean(keep={"work-guardar"})
    assert (path / "node_modules").exists()


def test_a_chat_that_ended_hours_ago_frees_dependencies_but_not_the_copy(world):
    path = world.copy("work-enuso")
    _used_by_chat(world, path)
    file = world.home / "chats/a.jsonl"
    old = time.time() - 5 * 3600
    row = json.loads(file.read_text().splitlines()[0]) | {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(old))}
    file.write_text(json.dumps(row))
    os.utime(file, (old, old))
    report = world.clean()
    assert path.exists() and not (path / "node_modules").exists() and "24 horas" in reason(report, "work-enuso")


def test_a_listing_is_not_use():
    listing = "ls work-a work-b work-c work-d work-e"
    row = {"message": {"content": [{"type": "tool_use", "input": {"command": listing}}, {"type": "tool_result", "content": "work-z"}]}}
    assert c.used_by(row) == set()
    assert c.used_by({"cwd": "/p/work-a/app", "message": {"content": "hola"}}) == {"work-a"}
    assert c.used_by({"payload": {"type": "function_call", "arguments": '{"workdir": "/p/work-b"}'}}) == {"work-b"}


def test_what_changes_at_the_last_moment_comes_back(world):
    path = world.copy("work-justo")
    cleaner = world.cleaner()
    world.state.mkdir(parents=True)
    moves = []

    def look():
        moves.append(1)
        apart = list((world.state / "cuarentena").glob("*/work-justo"))
        return str(apart[0]) if apart else ""  # Alguien la abrió mientras se apartaba.

    cleaner._look = look
    report = cleaner.go()
    assert (path / "app.js").exists() and (path / "node_modules/x/i.js").exists()
    assert reason(report, "work-justo") == "en uso ahora" and not list((world.state / "cuarentena").iterdir())


def test_a_copy_cloned_from_another_folder_is_compared_with_its_github(world):
    original = world.projects / "app"
    sh(world.projects, "clone", "-q", str(world.remote), str(original))
    refs = sh(original, "for-each-ref")
    for name in ("work-local", "work-local-nueva"):
        sh(world.projects, "clone", "-q", str(original), str(world.projects / name))
        age(world.projects / name)
    world.commit(world.projects / "work-local-nueva", push=False)
    report = world.clean()
    assert names(report, "copies") == ["work-local"] and (world.projects / "work-local-nueva").exists()
    assert original.exists() and sh(original, "for-each-ref") == refs


def _behind(world, name: str = "work-atrasada") -> Path:
    """Una copia ya subida que quedó atrás: GitHub siguió, y lo nuevo pesa."""
    path = world.copy(name)
    other = world.projects.parent / f"otra-{name}"
    sh(world.home, "clone", "-q", str(world.remote), str(other))
    (other / "pesado.bin").write_bytes(os.urandom(3_000_000))
    sh(other, "add", "."), sh(other, "commit", "-qm", "sigue"), sh(other, "push", "-q", "origin", "HEAD")
    sh(world.remote, "config", "uploadpack.allowFilter", "true")
    return path


def _git_files(path: Path) -> dict[str, int]:
    return {str(f.relative_to(path)): f.stat().st_size for f in (path / ".git").rglob("*") if f.is_file()}


def _weight(top: Path) -> int:
    return sum(f.stat().st_size for f in top.rglob("*") if f.is_file())


@pytest.fixture
def asked(world, monkeypatch):
    """Cada orden de red que da la limpieza y cuánto ocupó lo que bajó."""
    calls, real = [], c.git

    def spy(repo, *args, **kw):
        out = real(repo, *args, **kw)
        if word := next((w for w in args if w in {"fetch", "ls-remote"}), None):
            calls.append((word, _weight(repo) if word == "fetch" else 0))
        return out

    monkeypatch.setattr(c, "git", spy)
    return calls


def test_checking_github_downloads_nothing_into_the_copy(world, asked):
    path = _behind(world)
    before = _git_files(path)
    report = world.clean(dry=True)
    assert names(report, "copies") == ["work-atrasada"]
    assert _git_files(path) == before
    assert [w for w, _ in asked] == ["ls-remote", "fetch"] and asked[1][1] < 500_000  # La lista de commits, sin los 3 MB de archivos.
    assert not list(world.state.glob("consulta-*"))


def test_nothing_is_downloaded_when_the_branch_tips_are_enough(world, asked):
    world.copy("work-al-dia"), world.commit(world.copy("work-sin-subir"))
    _changed(world, _behind(world, "work-a-medias"))
    sh(world.projects / "work-sin-subir", "fetch", "-q"), age(world.projects / "work-sin-subir")
    sh(world.projects / "work-al-dia", "pull", "-q"), age(world.projects / "work-al-dia")
    report = world.clean(dry=True)
    assert names(report, "copies") == ["work-al-dia"] and reason(report, "work-sin-subir").startswith("tiene commits sin subir")
    assert [w for w, _ in asked] == ["ls-remote", "ls-remote"]  # Con cambios sin guardar ni se pregunta.


def test_copies_of_one_repository_share_the_question(world, asked):
    world.copy("work-uno"), world.copy("work-dos"), _behind(world, "work-tres")
    ahead = world.copy("work-cuatro")
    world.commit(ahead, "propio")
    report = world.clean(dry=True)
    assert sorted(names(report, "copies")) == ["work-dos", "work-tres", "work-uno"] and reason(report, "work-cuatro").startswith("tiene commits sin subir")
    assert [w for w, _ in asked].count("fetch") == 1


def test_an_interrupted_or_impossible_question_leaves_nothing_and_keeps_the_copy(world, monkeypatch):
    path = _behind(world)
    before, real = _git_files(path), c.run

    def cut(args, cwd=None, timeout=60):
        if "fetch" in args:
            (cwd / "objects/pack").mkdir(parents=True, exist_ok=True)
            (cwd / "objects/pack/tmp_pack_x").write_bytes(b"x" * 1000)
            raise subprocess.TimeoutExpired(args, timeout)
        return real(args, cwd, timeout)

    with monkeypatch.context() as patch:
        patch.setattr(c, "run", cut)
        report = world.clean()
        assert path.exists() and reason(report, "work-atrasada").startswith("no pude comprobar que esté todo subido")
        assert _git_files(path) == before and not list(world.state.glob("consulta-*"))
    monkeypatch.setattr(c, "ASK_FREE_GB", 10 ** 9)
    world.clean()
    assert path.exists() and _git_files(path) == before


def test_several_repositories_and_loose_files_outside_them(world):
    for name in ("work-dos", "work-dos-notas"):
        folder = world.projects / name
        folder.mkdir()
        for part in ("a", "b"):
            sh(folder, "clone", "-q", str(world.remote), part)
        age(folder)
    (world.projects / "work-dos-notas/plan.md").write_text("x")
    age(world.projects / "work-dos-notas")
    report = world.clean()
    assert names(report, "copies") == ["work-dos"] and "sueltos" in reason(report, "work-dos-notas")


def test_links_are_never_followed(world):
    outside = world.home / "clientes"
    outside.mkdir()
    (outside / "datos.txt").write_text("valioso")
    os.symlink(outside, world.projects / "work-enlace")
    path = world.copy("work-dudosa", deps=False)
    _env(world, path)
    os.symlink(outside, path / "node_modules")
    age(path)
    folder = world.temp / "miniflare-1"
    folder.mkdir()
    os.symlink(outside, folder / "x")
    age(folder)
    world.clean()
    assert (outside / "datos.txt").read_text() == "valioso" and (world.projects / "work-enlace").is_symlink() and not folder.exists()


def test_original_repositories_are_never_candidates(world):
    sh(world.projects, "clone", "-q", str(world.remote), "app")
    (world.projects / "app/node_modules").mkdir()
    age(world.projects / "app")
    world.clean()
    assert (world.projects / "app/node_modules").exists()


def test_temporaries(world):
    def temp(name, file="a.txt", days=5.0):
        folder = world.temp / name
        folder.mkdir()
        (folder / file).write_text("x")
        age(folder, days)
        return folder

    gone = [temp("viejo"), temp("miniflare-9", "db.sqlite", .3)]
    stay = [temp("reciente", days=.3), temp("con-base", "clientes.sqlite"), temp("respaldo-polo"), temp("claude-501"), temp("con-clave", ".env"), temp("abierto")]
    (temp("clon") / ".git").mkdir()
    age(world.temp / "clon")
    world.open = str(world.temp / "abierto/a.txt").replace("/private/var", "/var").replace("/private/tmp", "/tmp")
    report = world.clean()
    assert not any(p.exists() for p in gone) and all(p.exists() for p in [*stay, world.temp / "clon"])
    assert set(names(report, "temp")) == {"viejo", "miniflare-9"}


def test_caches_wait_for_the_tool_that_uses_them(world):
    cache = world.home / ".cache/uv"
    cache.mkdir()
    (cache / "x").write_text("x")
    world.active = {"uv"}
    assert "en uso" in reason(world.clean(), "caché uv") and cache.exists()
    world.active = set()
    assert names(world.clean(), "caches") == ["uv"] and not cache.exists()


def test_nothing_to_clean_says_so(world):
    assert world.clean()["message"] == "No encontré nada seguro para borrar."


def test_if_usage_cannot_be_seen_nothing_is_deleted(world):
    path = world.copy("work-terminada")
    cleaner = world.cleaner()
    world.state.mkdir(parents=True)

    def blind():
        raise c.Doubt("no pude ver qué está en uso")

    cleaner._look = blind
    report = cleaner.go()
    assert report["state"] == "failed" and (path / "node_modules/x/i.js").exists()


def test_an_interrupted_cleaning_puts_back_what_was_not_checked(world):
    box = world.state / "cuarentena"
    for ident, checked in (("a", False), ("b", True)):
        (box / ident / f"work-{ident}").mkdir(parents=True)
        (box / ident / "origen.json").write_text(json.dumps({"path": str(world.projects / f"work-{ident}"), "checked": checked}))
    world.clean()
    assert (world.projects / "work-a").is_dir() and not (world.projects / "work-b").exists() and not list(box.iterdir())


def test_real_usage_reader_sees_this_process(tmp_path):
    file = tmp_path / "work-abierta-ahora" / "x.txt"
    file.parent.mkdir()
    with file.open("w"):
        assert "work-abierta-ahora" in c.names_in(c.open_now())


def test_one_at_a_time(tmp_path):
    with c.lock(tmp_path):
        with pytest.raises(c.Busy):
            c.lock(tmp_path)
    c.lock(tmp_path).close()


def test_only_known_places_and_never_the_protected_ones():
    where = c.places()
    paths = [str(p) for p, _ in where.caches]
    assert not any(word in p for p in paths for word in ("huggingface", "whisper", "torch", "ms-playwright", ".android", "Android", "CoreSimulator", "codex-runtimes", ".private"))
    if not c.MAC:
        assert not any("npm" in p for p in paths)
    assert all(p.name in {"tmp", "T"} for p in where.temp)
    for url in ("https://github.com/a/b.git", "git@github.com:a/b.git", "https://x@github.com/a/b"):
        assert c.GITHUB.match(url)
    for url in ("https://github.com.evil.com/a", "/home/x/github.com/a", "https://gitlab.com/a/b"):
        assert not c.GITHUB.match(url)
