"""Dos trabajos de la fábrica a la vez en la misma máquina no comparten archivos temporales."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from backend.app.application.services import project_factory_generator_service as factory
from backend.app.application.services import project_scaffold_templates as templates


def _script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _project(root: Path, slug: str) -> Path:
    """Una app con el script real y sus vecinos simulados: el plan y lo que se aplica llevan el nombre de la app."""
    project = root / slug
    _script(project / "scripts/apply_cloudflare_preview.sh", factory._apply_cloudflare_preview_script(slug))
    for name in re.findall(r"(?m)^(?:source \"\$ROOT_DIR/)?(scripts/[a-z0-9_]+\.sh)", factory._apply_cloudflare_preview_script(slug)):
        _script(project / name, "#!/usr/bin/env bash\n")
    _script(
        project / "scripts/deploy_web_preview.sh",
        "#!/usr/bin/env bash\n"
        f"if [[ \"$1\" == '--plan' ]]; then echo '{{\"planHash\": \"plan-{slug}\"}}'; exit 0; fi\n"
        "echo \"$EXPECTED_PLAN_HASH\" > applied-hash\n"
        f"echo '{{\"status\": \"ready\", \"recoveryStatus\": \"{slug}\"}}'\n",
    )
    _script(project / "scripts/load_bridge_env.sh", "bridge_env_require() { :; }\nbridge_env_require_any() { :; }\n")
    for required in re.findall(r"\[\[ -f (\S+) \]\]", factory._apply_cloudflare_preview_script(slug)):
        _script(project / required, "")
    return project


def test_two_previews_at_once_apply_each_its_own_plan(tmp_path: Path) -> None:
    slugs = ("uno", "dos")
    meet = tmp_path / "meet"
    meet.mkdir()
    # Cada vez que un trabajo va a leer su archivo espera a que el otro también haya escrito el suyo: es el peor cruce, y siempre el mismo.
    _script(
        tmp_path / "bin/python3",
        "#!/usr/bin/env bash\n"
        f"cd_dir='{meet}'\n"
        "n=$(( $(cat \"$cd_dir/$ME.count\" 2>/dev/null || echo 0) + 1 )); echo \"$n\" > \"$cd_dir/$ME.count\"\n"
        "touch \"$cd_dir/$ME.$n\"\n"
        "for _ in $(seq 1 200); do [[ -e \"$cd_dir/$OTHER.$n\" ]] && break; sleep 0.05; done\n"
        f"exec '{sys.executable}' \"$@\"\n",
    )
    temporary = tmp_path / "tmp"
    old, foreign = temporary / "project-factory.viejo", temporary / "otra-cosa"
    old.mkdir(parents=True)
    foreign.mkdir()
    for folder in (old, foreign):
        os.utime(folder, (1, 1))
    runs = {}
    for me, other in (slugs, slugs[::-1]):
        project = _project(tmp_path, me)
        runs[me] = subprocess.Popen(
            ["bash", "scripts/apply_cloudflare_preview.sh"],
            cwd=project,
            env={
                **os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "TMPDIR": str(temporary), "ME": me, "OTHER": other,
                "BRIDGE_URL": "https://bridge.test", "SOURCE_APP": me, "EXPECTED_PLAN_HASH": "", "PROJECT_PATH": str(project),
                "APP_RUNTIME_PROFILE": "preview", "API_RUNTIME": "cloudflare_preview", "API_BASE_URL": f"https://preview.nienfos.com/{me}/api",
            },
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
    for slug, run in runs.items():
        out, err = run.communicate(timeout=60)
        assert run.returncode == 0, err
        assert (tmp_path / slug / "applied-hash").read_text().strip() == f"plan-{slug}"
        assert f"cloudflare preview recovery: {slug}" in out
    assert (meet / "uno.2").exists() and (meet / "dos.2").exists()  # Se cruzaron de verdad en las dos lecturas.
    assert not old.exists() and foreign.exists()  # Se limpia sólo lo propio y viejo.
    assert len(list(temporary.glob("project-factory.*"))) == 2


@pytest.mark.parametrize("render", [
    lambda: factory._apply_cloudflare_preview_script("uno"),
    lambda: factory._register_installable_app_script("uno", "Uno"),
    factory._final_readiness_audit_script,
    lambda: factory._publish_android_preview_release_script("uno"),
    lambda: factory._initial_preview_release_validation_script("uno"),
    factory._release_profile_validation_script,
])
def test_a_missing_variable_is_still_a_failure(tmp_path: Path, render) -> None:
    head = render().split("export PROJECT_FACTORY_TMP\n")
    assert len(head) == 2
    _script(tmp_path / "x.sh", head[0] + "export PROJECT_FACTORY_TMP\n" + head[1].split("\n", 1)[0] + '\necho "$NO_EXISTE"\n')
    for shell in {"/bin/bash", "bash"}:
        run = subprocess.run([shell, "x.sh"], cwd=tmp_path, env={**os.environ, "TMPDIR": str(tmp_path)}, capture_output=True, text=True, timeout=30)
        assert run.returncode != 0 and "NO_EXISTE" in run.stderr


@pytest.mark.parametrize("module", [factory, templates])
def test_generated_scripts_have_no_fixed_temporary_names(module) -> None:
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert re.findall(r"(?<![\w-])/tmp/[\w{$.-]+", source.replace(':-/tmp}/project-factory.XXXXXX', "").replace(':-/tmp}}/project-factory.XXXXXX', "")) == []


@pytest.mark.parametrize(("gh", "git", "code", "said"), [
    ("echo 'no autorizado' >&2; exit 1", "exit 0", 5, "no autorizado"),
    ("exit 0", "echo 'repo inexistente' >&2; exit 1", 6, "repo inexistente"),
    ("exit 0", "exit 0", 0, ""),
])
def test_repo_access_failure_stops_and_says_why(tmp_path: Path, gh: str, git: str, code: int, said: str) -> None:
    _script(tmp_path / "bin/gh", f"#!/usr/bin/env bash\n{gh}\n")
    _script(tmp_path / "bin/git", f"#!/usr/bin/env bash\n{git}\n")
    _script(tmp_path / "access.sh", factory._github_repo_access_helper_script())
    run = subprocess.run(
        ["bash", "-c", "set -euo pipefail; source ./access.sh; github_require_repo_access nienfos/app"],
        cwd=tmp_path, env={**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}, capture_output=True, text=True, timeout=30,
    )
    assert run.returncode == code, run.stderr
    assert said in run.stderr
