import hashlib
import json
import uuid
from pathlib import Path

from raspberry_client.queue import TransmissionQueue


def test_queue_survives_reopening(local_tmp_path: Path) -> None:
    session_dir = local_tmp_path / "session"
    session_dir.mkdir()
    payload = b"{}"
    (session_dir / "summary.json").write_bytes(payload)
    session_id = str(uuid.uuid4())
    file_id = str(uuid.uuid4())
    manifest = {
        "sesion_id": session_id,
        "terreno_id": 12,
        "archivos": [
            {
                "archivo_id": file_id,
                "nombre": "summary.json",
                "mime_type": "application/json",
                "tamano_bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        ],
    }
    (session_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    database = local_tmp_path / "queue.sqlite3"
    assert TransmissionQueue(database).enqueue(session_dir) == session_id
    reopened = TransmissionQueue(database)
    assert reopened.due()[0]["session_id"] == session_id
    assert reopened.files(session_id)[0]["file_id"] == file_id
    reopened.mark_completed(session_id)
    assert reopened.due() == []
