from pathlib import Path
from uuid import uuid4


class RawStorageError(RuntimeError):
    """Raised when raw file storage fails."""


def store_raw_file(
    content: bytes,
    file_format: str,
    storage_path: Path,
) -> Path:
    """Store validated raw data using a unique filename."""

    if file_format not in {"csv", "json"}:
        raise RawStorageError("Unsupported storage format.")

    file_path = storage_path / f"{uuid4().hex}.{file_format}"
    created = False

    try:
        storage_path.mkdir(parents=True, exist_ok=True)

        with file_path.open("xb") as file:
            created = True
            file.write(content)

    except OSError as exc:
        if created:
            try:
                file_path.unlink(missing_ok=True)
            except OSError:
                raise RawStorageError(
                    "Storage failed and cleanup was unsuccessful."
                ) from exc

        raise RawStorageError("Failed to store raw file.") from exc

    return file_path


def delete_raw_file(file_path: Path) -> None:
    """Remove a stored raw file during failure recovery."""

    try:
        file_path.unlink(missing_ok=True)
    except OSError as exc:
        raise RawStorageError("Failed to remove raw file.") from exc
