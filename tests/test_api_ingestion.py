from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from dataops_nexus.core.config import Settings, get_settings
from dataops_nexus.db.session import get_db
from dataops_nexus.main import app
from dataops_nexus.services.metadata_persistence import IngestionMetadata


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        raw_storage_path=tmp_path / "raw",
        upload_max_size_bytes=1024,
    )


@pytest.fixture
def client(settings: Settings) -> Generator[TestClient, None, None]:
    session = MagicMock(spec=Session)

    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_settings, None)


@pytest.mark.parametrize(
    ("filename", "content", "content_type"),
    [
        ("customers.csv", b"id,name\n1,Alice\n", "text/csv"),
        ("customers.json", b'[{"id": 1}]', "application/json"),
    ],
)
def test_successful_upload(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    content: bytes,
    content_type: str,
) -> None:
    metadata = IngestionMetadata(
        dataset_id=uuid4(),
        pipeline_id=uuid4(),
        pipeline_run_id=uuid4(),
    )

    ingest = MagicMock(return_value=metadata)

    monkeypatch.setattr(
        "dataops_nexus.api.routes.ingestion.ingest_file",
        ingest,
    )

    response = client.post(
        "/ingest",
        files={"file": (filename, content, content_type)},
    )

    assert response.status_code == 201
    assert response.json() == {
        "dataset_id": str(metadata.dataset_id),
        "pipeline_id": str(metadata.pipeline_id),
        "pipeline_run_id": str(metadata.pipeline_run_id),
        "status": "success",
    }

    ingest.assert_called_once()
    assert ingest.call_args.kwargs["filename"] == filename
    assert ingest.call_args.kwargs["content"] == content


@pytest.mark.parametrize(
    ("filename", "content", "expected_status"),
    [
        ("empty.csv", b"", 400),
        ("invalid.csv", b"id,name\n1\n", 400),
        ("invalid.json", b'{"id":', 400),
        ("empty.json", b"[]", 400),
        ("unsupported.txt", b"hello", 415),
        ("unsupported.xml", b"<data/>", 415),
        ("../unsafe.csv", b"id\n1\n", 400),
    ],
)
def test_invalid_upload(
    client: TestClient,
    settings: Settings,
    filename: str,
    content: bytes,
    expected_status: int,
) -> None:
    response = client.post(
        "/ingest",
        files={"file": (filename, content)},
    )

    assert response.status_code == expected_status
    assert not settings.raw_storage_path.exists()


def test_oversized_upload(
    client: TestClient,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ingest = MagicMock()

    monkeypatch.setattr(
        "dataops_nexus.api.routes.ingestion.ingest_file",
        ingest,
    )

    response = client.post(
        "/ingest",
        files={
            "file": (
                "large.csv",
                b"x" * (settings.upload_max_size_bytes + 1),
            )
        },
    )

    assert response.status_code == 413
    ingest.assert_not_called()


def test_missing_file(client: TestClient) -> None:
    response = client.post("/ingest")

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("error_name", "expected_status", "expected_detail"),
    [
        ("RawStorageError", 500, "File ingestion failed."),
        ("IngestionError", 500, "File ingestion failed."),
        ("IngestionRecoveryError", 500, "File ingestion failed."),
        (
            "IngestionCommitError",
            503,
            "Ingestion transaction outcome could not be confirmed.",
        ),
    ],
)
def test_ingestion_service_failure(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    error_name: str,
    expected_status: int,
    expected_detail: str,
) -> None:
    from dataops_nexus.services.ingestion import (
        IngestionCommitError,
        IngestionError,
        IngestionRecoveryError,
    )
    from dataops_nexus.services.raw_storage import RawStorageError

    errors = {
        "RawStorageError": RawStorageError,
        "IngestionError": IngestionError,
        "IngestionRecoveryError": IngestionRecoveryError,
        "IngestionCommitError": IngestionCommitError,
    }

    ingest = MagicMock(
        side_effect=errors[error_name]("Sensitive internal error details")
    )

    monkeypatch.setattr(
        "dataops_nexus.api.routes.ingestion.ingest_file",
        ingest,
    )

    response = client.post(
        "/ingest",
        files={
            "file": (
                "customers.csv",
                b"id,name\n1,Alice\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == expected_status
    assert response.json() == {"detail": expected_detail}
    assert "Sensitive internal error details" not in response.text

    ingest.assert_called_once()
