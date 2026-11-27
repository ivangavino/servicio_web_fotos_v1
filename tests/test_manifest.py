import json
from pathlib import Path

from app.schemas.mildiu import ManifestIn
from examples.generate_simulated_session import generate


def test_simulated_500_image_manifest_is_valid(local_tmp_path: Path) -> None:
    directory = generate(local_tmp_path / "session", "PROT-001", 12)
    manifest = ManifestIn.model_validate(
        json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    )
    assert manifest.estadisticas.total_capturadas == 500
    assert manifest.estadisticas.total_validas == 480
    assert len(manifest.archivos) == 13
