import pytest

from dataops_nexus.services.file_validation import (
    FileTooLargeError,
    FileValidationError,
    UnsupportedFileTypeError,
    validate_file,
)

MAX_SIZE = 10 * 1024 * 1024


@pytest.mark.parametrize(
    ("filename", "content", "expected_format"),
    [
        ("data.csv", b"id,name\n1,Alice\n", "csv"),
        ("data.CSV", b"id,name\n1,Alice\n", "csv"),
        ("data.json", b'{"id": 1}', "json"),
        ("data.json", b'[{"id": 1}, {"id": 2}]', "json"),
        ("data.csv", b"\xef\xbb\xbfid,name\n1,Alice\n", "csv"),
    ],
)
def test_valid_files(
    filename: str,
    content: bytes,
    expected_format: str,
) -> None:
    assert validate_file(filename, content, MAX_SIZE) == expected_format


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("data.csv", b""),
        ("data.json", b""),
        ("data.csv", b"   "),
        ("data.json", b"   "),
    ],
)
def test_empty_files(filename: str, content: bytes) -> None:
    with pytest.raises(FileValidationError):
        validate_file(filename, content, MAX_SIZE)


def test_oversized_file() -> None:
    with pytest.raises(FileTooLargeError):
        validate_file("data.csv", b"id\n12345\n", 5)


def test_exact_size_limit() -> None:
    content = b"id\n1\n"

    assert validate_file("data.csv", content, len(content)) == "csv"


@pytest.mark.parametrize(
    "filename",
    ["data.txt", "data.exe", "data.xml", "data"],
)
def test_unsupported_file_types(filename: str) -> None:
    with pytest.raises(UnsupportedFileTypeError):
        validate_file(filename, b"example", MAX_SIZE)


@pytest.mark.parametrize(
    "filename",
    [
        "../data.csv",
        "../../data.json",
        "/tmp/data.csv",
        "folder\\data.csv",
        "data\x00.csv",
        "",
        "   ",
    ],
)
def test_unsafe_filenames(filename: str) -> None:
    with pytest.raises(FileValidationError):
        validate_file(filename, b"id\n1\n", MAX_SIZE)


def test_invalid_utf8() -> None:
    with pytest.raises(FileValidationError):
        validate_file("data.csv", b"\xff\xfe\xff", MAX_SIZE)


@pytest.mark.parametrize(
    "content",
    [
        b"id,name\n1\n",
        b"id,name\n1,Alice,extra\n",
        b"id,id\n1,2\n",
        b"id, id\n1,2\n",
        b"id,\n1,Alice\n",
        b"id,name\n",
        b'id,name\n1,"Alice\n',
    ],
)
def test_invalid_csv(content: bytes) -> None:
    with pytest.raises(FileValidationError):
        validate_file("data.csv", content, MAX_SIZE)


@pytest.mark.parametrize(
    "content",
    [
        b'{"id":',
        b'{"id": 1,}',
        b"{}",
        b"[]",
        b"[{}]",
        b"[1, 2, 3]",
        b'[{"id": 1}, 2]',
        b"null",
        b"123",
        b'"example"',
        b'{"value": NaN}',
        b'{"value": Infinity}',
        b'{"value": -Infinity}',
    ],
)
def test_invalid_json(content: bytes) -> None:
    with pytest.raises(FileValidationError):
        validate_file("data.json", content, MAX_SIZE)
