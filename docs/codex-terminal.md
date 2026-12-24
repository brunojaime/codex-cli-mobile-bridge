# Codex por terminal, fuera del Bridge

`codex exec …` sin indicar modelo fallaba en la Lenovo y en Batata (falla f2b462f1294, 24/12/2026). Eran dos causas:

1. `~/.codex/config.toml` pedía un modelo que la cuenta no ofrece (`gpt-6.1-sol`, `gpt-6-astra`). Los que ofrece están en `~/.codex/models_cache.json`, que Codex actualiza solo.
2. En una sesión no interactiva (`ssh equipo codex …`, `bash -lc`) respondía el Codex de snap, 0.114. Ese usa **otra** configuración y **otra** sesión, en `~/snap/codex/`:
   cambiar `~/.codex/config.toml` no lo afecta, y en Batata su sesión está vencida.

```sh
python3 scripts/codex_terminal.py revisar    # no gasta cupo; sale con 1 si algo está mal
python3 scripts/codex_terminal.py arreglar   # con respaldo .antes-codex-terminal
python3 scripts/codex_terminal.py volver
```

`arreglar` cambia sólo el `model` de arriba y pone primero el Codex de nvm, con un bloque marcado al principio de `.bashrc`.
No desinstala snap ni toca credenciales. El Bridge no depende de esto: usa `CODEX_COMMAND`.
Si OpenAI cambia los modelos de la cuenta, vuelve a fallar: `revisar` lo dice y `arreglar` toma el primero admitido.
