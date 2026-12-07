from io import BytesIO
import hashlib
from pathlib import Path

import pytest

from app.storage.local import (
    LocalFileStorage,
    StorageArea,
    StorageError,
    StorageFileNotFoundError,
)


def test_storage_creates_areas_and_saves_retrieves_deletes(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "persistent", max_file_size_bytes=100)

    assert (storage.root / StorageArea.ORIGINAL_UPLOADS.value).is_dir()
    assert (storage.root / StorageArea.PROCESSED_ARTIFACTS.value).is_dir()
    storage.save("case-1/source.txt", b"original")
    storage.save("case-1/report.txt", b"processed", StorageArea.PROCESSED_ARTIFACTS)

    assert storage.exists("case-1/source.txt")
    assert storage.retrieve("case-1/source.txt") == b"original"
    assert storage.retrieve("case-1/report.txt", StorageArea.PROCESSED_ARTIFACTS) == b"processed"

    restarted_storage = LocalFileStorage(tmp_path / "persistent", max_file_size_bytes=100)
    assert restarted_storage.retrieve("case-1/source.txt") == b"original"

    storage.delete("case-1/source.txt")
    assert not storage.exists("case-1/source.txt")
    with pytest.raises(StorageFileNotFoundError):
        storage.retrieve("case-1/source.txt")


@pytest.mark.parametrize("key", ["../outside.txt", "a/../../outside.txt", "/outside.txt", r"..\outside.txt"])
def test_storage_rejects_unsafe_paths(tmp_path: Path, key: str) -> None:
    storage = LocalFileStorage(tmp_path / "store", max_file_size_bytes=100)

    with pytest.raises(StorageError):
        storage.save(key, b"blocked")


def test_storage_rejects_symlink_escape(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "store", max_file_size_bytes=100)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = storage.root / StorageArea.ORIGINAL_UPLOADS.value / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Directory symlink unavailable: {exc}")

    with pytest.raises(StorageError, match="escapes"):
        storage.save("linked/outside.txt", b"blocked")


def test_storage_enforces_configured_file_size(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "store", max_file_size_bytes=3)

    with pytest.raises(StorageError, match="maximum size"):
        storage.save("too-large.bin", b"four")


def test_storage_rejects_non_binary_content(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "store", max_file_size_bytes=100)

    with pytest.raises(StorageError, match="must be bytes"):
        storage.save("invalid.txt", "not bytes")  # type: ignore[arg-type]


def test_storage_streams_with_hash_and_cleans_partial_oversized_upload(
    tmp_path: Path,
) -> None:
    storage = LocalFileStorage(tmp_path / "store", max_file_size_bytes=5)

    key, size, digest = storage.save_stream("small.txt", BytesIO(b"hello"))
    assert key == "small.txt"
    assert size == 5
    assert digest == hashlib.sha256(b"hello").hexdigest()
    with storage.open_read(key) as saved:
        assert saved.read() == b"hello"

    with pytest.raises(StorageError, match="maximum size"):
        storage.save_stream("large.txt", BytesIO(b"too large"))
    assert not storage.exists("large.txt")
    assert not list((storage.root / StorageArea.ORIGINAL_UPLOADS.value).glob("*.part"))
