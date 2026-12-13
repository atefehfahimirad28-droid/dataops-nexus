import csv
import io
import json
from pathlib import Path

SUPPORTED_EXTENSIONS = {".csv", ".json"}


class FileValidationError(ValueError):
    """Raised when an uploaded file is invalid."""


class FileTooLargeError(FileValidationError):
    """Raised when a file exceeds the configured size limit."""


class UnsupportedFileTypeError(FileValidationError):
    """Raised when a file format is not supported."""


def validate_file(
    filename: str,
    content: bytes,
    max_size_bytes: int,
) -> str:
    """Validate an uploaded file and return its format."""

    if not filename or not filename.strip():
        raise FileValidationError("Filename is required.")

    if "/" in filename or "\\" in filename or "\x00" in filename:
        raise FileValidationError("Unsafe filename.")

    extension = Path(filename).suffix.lower()

    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFileTypeError("Only CSV and JSON files are supported.")

    if len(content) > max_size_bytes:
        raise FileTooLargeError("File exceeds the maximum allowed size.")

    if not content:
        raise FileValidationError("File is empty.")

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FileValidationError("File must use UTF-8 encoding.") from exc

    if not text.strip():
        raise FileValidationError("File is empty.")

    if extension == ".csv":
        validate_csv(text)
    else:
        validate_json(text)

    return extension.removeprefix(".")


def validate_csv(text: str) -> None:
    """Validate CSV headers and record structure."""

    try:
        reader = csv.reader(
            io.StringIO(text, newline=""),
            strict=True,
        )

        header = next(reader, None)

        if not header or any(not column.strip() for column in header):
            raise FileValidationError("CSV header is invalid.")

        normalized_header = [column.strip() for column in header]

        if len(set(normalized_header)) != len(normalized_header):
            raise FileValidationError("CSV contains duplicate column names.")

        row_count = 0

        for row in reader:
            if len(row) != len(header):
                raise FileValidationError("CSV contains inconsistent column counts.")

            row_count += 1

        if row_count == 0:
            raise FileValidationError("CSV must contain at least one data row.")

    except csv.Error as exc:
        raise FileValidationError("Malformed CSV file.") from exc


def reject_json_constant(value: str) -> None:
    """Reject non-standard JSON numeric constants."""

    raise FileValidationError(f"Invalid JSON constant: {value}.")


def validate_json(text: str) -> None:
    """Validate JSON syntax and record structure."""

    try:
        data = json.loads(
            text,
            parse_constant=reject_json_constant,
        )
    except (ValueError, RecursionError) as exc:
        raise FileValidationError("Malformed JSON file.") from exc

    if isinstance(data, dict) and data:
        return

    if (
        isinstance(data, list)
        and data
        and all(isinstance(record, dict) and record for record in data)
    ):
        return

    raise FileValidationError(
        "JSON must contain a non-empty object or array of objects."
    )
