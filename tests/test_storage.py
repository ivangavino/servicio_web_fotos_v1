from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.errors import APIError
from app.services.storage import LocalStorage


def test_storage_rejects_path_traversal(local_tmp_path: Path) -> None:
    settings = Settings(
        mildiu_storage_path=local_tmp_path / "storage",
        mildiu_temp_storage_path=local_tmp_path / "temporary",
    )
    storage = LocalStorage(settings)
    with pytest.raises(APIError) as error:
        storage.resolve_private_path("../../outside.txt")
    assert error.value.code == "INVALID_STORAGE_PATH"
