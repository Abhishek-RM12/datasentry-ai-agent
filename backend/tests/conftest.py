from pathlib import Path
import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def _isolate_upload_storage_per_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolate test upload filesystem artifacts under pytest tmp_path so workspace storage stays clean."""
    storage_dir = tmp_path / "isolated_storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "UPLOAD_STORAGE_DIR", str(storage_dir))
