from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values


_BRIDGE_RUNTIME_ENV_KEYS = {
    "API_PORT",
    "API_BASE_URL",
    "APP_UPDATE_PUBLIC_BASE_URL",
    "BRIDGE_URL",
    "BRIDGE_PUBLIC_URL",
    "CODEX_APP_UPDATER_BRIDGE_URL",
    "CODEX_FEEDBACK_BRIDGE_URL",
    "CODEX_COMMAND",
    "CODEX_USE_EXEC",
    "CODEX_EXEC_ARGS",
    "CODEX_RESUME_ARGS",
    "CODEX_WORKDIR",
    "PROJECTS_ROOT",
    "CHAT_STORE_PATH",
    "FEEDBACK_QUEUE_PATH",
    "FEEDBACK_IMAGE_DIR",
    "FEEDBACK_AUDIO_DIR",
    "ASSET_DEPOT_DIR",
    "PROJECT_FACTORY_STATE_DIR",
    "PROJECT_FACTORY_GITHUB_OWNER",
    "PROJECT_FACTORY_GITHUB_VISIBILITY",
    "PROJECT_FACTORY_GITHUB_DEFAULT_BRANCH",
    "INSTALLABLE_APPS_REGISTRATION_TOKEN",
    "BRIDGE_REGISTRATION_TOKEN",
    "BRIDGE_ENVIRONMENT",
    "BRIDGE_STAGE_ID",
    "BRIDGE_SPEC_ID",
    "BRIDGE_STAGE_BRANCH",
    "BRIDGE_STAGE_WORKTREE_PATH",
    "BRIDGE_APP_CHANNEL",
    "BRIDGE_UPDATER_CHANNEL",
    "BRIDGE_APP_LABEL",
    "BRIDGE_ENVIRONMENT_COLOR",
    "DEV_PIPELINE_STATE_PATH",
    "DEV_PIPELINE_RUNTIME_ROOT",
    "DEV_PIPELINE_DEV_NOTIFY_URL",
    "DEV_PIPELINE_AUTO_RUNNER_ENABLED",
    "DEV_PIPELINE_AUTO_RUNNER_INTERVAL_SECONDS",
    "DEV_PIPELINE_AUTO_RUNNER_WORKER_ID",
    "DEV_PIPELINE_AUTO_RUNNER_RECONCILE_EXISTING",
}


def _load_bridge_runtime_env() -> None:
    env_file = Path(__file__).resolve().parent / ".env"
    if not env_file.is_file():
        return
    for key, value in dotenv_values(env_file).items():
        if key in _BRIDGE_RUNTIME_ENV_KEYS and value is not None:
            os.environ.setdefault(key, value)


_load_bridge_runtime_env()

from backend.app.main import run  # noqa: E402


def _stacks_on_request() -> None:
    """`kill -USR1 <pid>` writes where every thread is to the log and nothing else.

    Without it, a Bridge stuck between two locks (Mac, 24/12/2026) gives no clue.
    """
    import faulthandler
    import signal

    if hasattr(signal, "SIGUSR1"):
        faulthandler.register(signal.SIGUSR1, all_threads=True)


if __name__ == "__main__":
    _stacks_on_request()
    run()
