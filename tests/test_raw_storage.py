from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from dataops_nexus.services.raw_storage import (
    RawStorageError,
    delete_raw_file,
    store_raw_file,
)


@pytest.mark.parametrize(
    ("file_format", "content"),
    [
        ("csv", b"id,name\n1,Alice\n"),
        ("json", b'{"id": 1}'),
    ],
)
def test_store_raw_file(
    tmp_path: Path,
    file_format: str,
    content: bytes,
) -> None:
    result = store_raw_file(content, file_format, tmp_path)

    assert result.exists()
    assert result.is_file()
    assert result.parent == tmp_path
    assert result.suffix == f".{file_format}"
    assert result.read_bytes() == content
    assert UUID(result.stem).version == 4


def test_creates_storage_directory(tmp_path: Path) -> None:
    storage_path = tmp_path / "data" / "raw"

    result = store_raw_file(b"id\n1\n", "csv", storage_path)

    assert storage_path.is_dir()
    assert result.exists()


def test_unique_filenames(tmp_path: Path) -> None:
    content = b"id\n1\n"

    first = store_raw_file(content, "csv", tmp_path)
    second = store_raw_file(content, "csv", tmp_path)

    assert first != second
    assert first.exists()
    assert second.exists()


@pytest.mark.parametrize(
    "file_format",
    ["txt", "exe", "../csv", ""],
)
def test_unsupported_storage_format(
    tmp_path: Path,
    file_format: str,
) -> None:
    with pytest.raises(RawStorageError):
        store_raw_file(b"example", file_format, tmp_path)

    assert not list(tmp_path.iterdir())


def test_storage_failure(tmp_path: Path) -> None:
    invalid_path = tmp_path / "not_a_directory"
    invalid_path.write_bytes(b"example")

    with pytest.raises(RawStorageError):
        store_raw_file(b"id\n1\n", "csv", invalid_path)

    assert invalid_path.read_bytes() == b"example"


def test_delete_raw_file(tmp_path: Path) -> None:
    result = store_raw_file(b"id\n1\n", "csv", tmp_path)

    delete_raw_file(result)

    assert not result.exists()


def test_delete_missing_file(tmp_path: Path) -> None:
    file_path = tmp_path / "missing.csv"

    delete_raw_file(file_path)

    assert not file_path.exists()


def test_delete_failure(tmp_path: Path) -> None:
    directory = tmp_path / "directory"
    directory.mkdir()

    with pytest.raises(RawStorageError):
        delete_raw_file(directory)

    assert directory.is_dir()


def test_existing_file_is_not_overwritten(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixed_uuid = UUID("12345678-1234-4234-8234-123456789abc")

    monkeypatch.setattr(
        "dataops_nexus.services.raw_storage.uuid4",
        lambda: fixed_uuid,
    )

    existing_file = tmp_path / f"{fixed_uuid.hex}.csv"
    existing_file.write_bytes(b"original content")

    with pytest.raises(RawStorageError):
        store_raw_file(b"new content", "csv", tmp_path)

    assert existing_file.read_bytes() == b"original content"


def test_partial_file_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_open = Path.open

    def simulate_failure(path: Path, mode: str) -> MagicMock:
        with original_open(path, mode) as handle:
            handle.write(b"partial data")

        mocked_file = MagicMock()
        mocked_file.__enter__.return_value.write.side_effect = OSError(
            "Simulated write failure"
        )

        return mocked_file

    monkeypatch.setattr(Path, "open", simulate_failure)

    with pytest.raises(
        RawStorageError,
        match="Failed to store raw file",
    ):
        store_raw_file(b"content", "csv", tmp_path)

    assert not list(tmp_path.iterdir())
