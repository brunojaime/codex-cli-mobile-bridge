"""Los mensajes de los grupos como los guarda la cuenta que escucha, y lo adjunto."""
from __future__ import annotations

import json
import os

import pytest

from backend.app.application.services.role_connectors import ConnectorError
from backend.app.novelties.group_source import GroupSource


def saved(root, id, *, at=1000, source="whatsapp-group", ready=True, **files):
    base = root / "inbox" / "p" / "2026-12-29" / id
    base.mkdir(parents=True)
    (base / "message.json").write_text(json.dumps({"message_id": id, "group_id": "1@g.us", "source": source, "kind": "audio", "text": "x" * 5000, "participant_id": "549110000"}))
    for name, data in files.items():
        (base / name.replace("__", ".").replace("_", "-", 1)).write_bytes(data)
    if ready:
        (base / "READY").write_text("")
        os.utime(base / "READY", (at, at))


def test_only_finished_group_messages_since_then_in_order(tmp_path):
    saved(tmp_path, "b", at=2000)
    saved(tmp_path, "a", at=1500, audio_original__ogg=b"sonido")
    saved(tmp_path, "viejo", at=100)
    saved(tmp_path, "directo", at=1600, source="whatsapp-direct")
    saved(tmp_path, "amedias", ready=False)
    source = GroupSource({"equipo": "local", "carpeta": str(tmp_path)})
    rows = source.messages(1000)
    assert [r["message_id"] for r in rows] == ["a", "b"] and rows[0]["files"] == ["audio-original.ogg"] and len(rows[0]["text"]) == 5000
    assert "participant_id" not in rows[0]  # El teléfono no hace falta.
    [file] = source.files(rows[0]["where"], tmp_path / "copia")
    assert file.read_bytes() == b"sonido" and file.stat().st_mode & 0o777 == 0o600


def test_it_never_leaves_the_inbox_and_says_when_it_cannot_read(tmp_path):
    saved(tmp_path, "a")
    source = GroupSource({"equipo": "local", "carpeta": str(tmp_path)})
    for where in ("../..", "p/../../..", "a;ls", "p' 'x"):
        with pytest.raises(ConnectorError):
            source.files(where, tmp_path / "copia")
    with pytest.raises(ConnectorError):
        GroupSource({"equipo": "local", "carpeta": str(tmp_path / "nada")}).messages(0)
    with pytest.raises(ConnectorError):
        GroupSource({"equipo": "-oProxyCommand=x"}).messages(0)
