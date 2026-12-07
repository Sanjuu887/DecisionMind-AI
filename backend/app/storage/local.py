import hashlib
import os
import tempfile
from enum import StrEnum
from pathlib import Path, PureWindowsPath
from typing import BinaryIO, Iterator
from contextlib import contextmanager


class StorageArea(StrEnum):
    ORIGINAL_UPLOADS = "original_uploads"
    PROCESSED_ARTIFACTS = "processed_artifacts"


class StorageError(RuntimeError):
    pass


class StorageFileNotFoundError(StorageError):
    pass


class StorageFileTooLargeError(StorageError):
    pass


class LocalFileStorage:
    def __init__(self, root: Path | str, max_file_size_bytes: int) -> None:
        if max_file_size_bytes <= 0:
            raise ValueError("max_file_size_bytes must be greater than zero")
        self.root = Path(root).expanduser().resolve()
        self.max_file_size_bytes = max_file_size_bytes
        try:
            for area in StorageArea:
                (self.root / area.value).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError("Unable to create local storage directories") from exc

    def save(
        self,
        key: str,
        content: bytes,
        area: StorageArea = StorageArea.ORIGINAL_UPLOADS,
    ) -> str:
        if not isinstance(content, bytes):
            raise StorageError("File content must be bytes")
        if len(content) > self.max_file_size_bytes:
            raise StorageError("File exceeds the configured maximum size")
        path = self._resolve_path(key, area)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path = self._resolve_path(key, area)
            path.write_bytes(content)
        except OSError as exc:
            raise StorageError("Unable to save file in local storage") from exc
        return key

    def retrieve(
        self,
        key: str,
        area: StorageArea = StorageArea.ORIGINAL_UPLOADS,
    ) -> bytes:
        path = self._resolve_path(key, area)
        if not path.is_file():
            raise StorageFileNotFoundError("File does not exist in local storage")
        try:
            return path.read_bytes()
        except OSError as exc:
            raise StorageError("Unable to read file from local storage") from exc

    def save_stream(
        self,
        key: str,
        source: BinaryIO,
        area: StorageArea = StorageArea.ORIGINAL_UPLOADS,
        chunk_size: int = 1024 * 1024,
    ) -> tuple[str, int, str]:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be greater than zero")
        path = self._resolve_path(key, area)
        temporary_path: Path | None = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path = self._resolve_path(key, area)
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=path.parent,
                prefix=".upload-",
                suffix=".part",
                delete=False,
            ) as destination:
                temporary_path = Path(destination.name)
                total_size = 0
                digest = hashlib.sha256()
                while True:
                    block = source.read(min(chunk_size, self.max_file_size_bytes + 1 - total_size))
                    if not block:
                        break
                    total_size += len(block)
                    if total_size > self.max_file_size_bytes:
                        raise StorageFileTooLargeError(
                            "File exceeds the configured maximum size"
                        )
                    digest.update(block)
                    destination.write(block)
            os.link(temporary_path, path)
            return key, total_size, digest.hexdigest()
        except FileExistsError as exc:
            raise StorageError("Storage key already exists") from exc
        except StorageError:
            raise
        except OSError as exc:
            raise StorageError("Unable to save file in local storage") from exc
        finally:
            if temporary_path is not None and temporary_path.exists():
                try:
                    temporary_path.unlink()
                except OSError as exc:
                    raise StorageError("Unable to clean up partial local storage file") from exc

    @contextmanager
    def open_read(
        self,
        key: str,
        area: StorageArea = StorageArea.ORIGINAL_UPLOADS,
    ) -> Iterator[BinaryIO]:
        path = self._resolve_path(key, area)
        if not path.is_file():
            raise StorageFileNotFoundError("File does not exist in local storage")
        try:
            with path.open("rb") as handle:
                yield handle
        except OSError as exc:
            raise StorageError("Unable to read file from local storage") from exc

    def exists(self, key: str, area: StorageArea = StorageArea.ORIGINAL_UPLOADS) -> bool:
        return self._resolve_path(key, area).is_file()

    def delete(self, key: str, area: StorageArea = StorageArea.ORIGINAL_UPLOADS) -> None:
        path = self._resolve_path(key, area)
        try:
            path.unlink()
        except FileNotFoundError as exc:
            raise StorageFileNotFoundError("File does not exist in local storage") from exc
        except OSError as exc:
            raise StorageError("Unable to delete file from local storage") from exc

    def _resolve_path(self, key: str, area: StorageArea) -> Path:
        if not isinstance(key, str) or not key or "\x00" in key or "\\" in key:
            raise StorageError("Storage key must be a non-empty relative POSIX path")
        if key.startswith("/") or PureWindowsPath(key).is_absolute():
            raise StorageError("Absolute storage paths are not allowed")
        parts = key.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise StorageError("Storage key contains an invalid path component")
        try:
            area_root = (self.root / area.value).resolve()
        except (AttributeError, OSError, ValueError) as exc:
            raise StorageError("Storage area is invalid") from exc
        path = (area_root.joinpath(*parts)).resolve()
        if path != area_root and area_root not in path.parents:
            raise StorageError("Storage key escapes its configured storage area")
        return path
