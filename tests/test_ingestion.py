from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from dataops_nexus.core.config import Settings
from dataops_nexus.services.file_validation import FileValidationError
from dataops_nexus.services.ingestion import (
    IngestionCommitError,
    IngestionError,
    IngestionRecoveryError,
    ingest_file,
)
from dataops_nexus.services.metadata_persistence import IngestionMetadata
from dataops_nexus.services.raw_storage import RawStorageError

VALID_CONTENT = b"id,name\n1,Alice\n"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        raw_storage_path=tmp_path / "raw",
        upload_max_size_bytes=1024,
    )


@pytest.fixture
def session() -> MagicMock:
    return MagicMock(spec=Session)


@pytest.fixture
def metadata() -> IngestionMetadata:
    return IngestionMetadata(
        dataset_id=uuid4(),
        pipeline_id=uuid4(),
        pipeline_run_id=uuid4(),
    )


def test_successful_ingestion(
    session: MagicMock,
    settings: Settings,
    metadata: IngestionMetadata,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persist = MagicMock(return_value=metadata)

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.persist_ingestion_metadata",
        persist,
    )

    result = ingest_file(
        session,
        settings,
        "customers.csv",
        VALID_CONTENT,
    )

    assert result == metadata

    files = list(settings.raw_storage_path.iterdir())

    assert len(files) == 1
    assert files[0].suffix == ".csv"
    assert files[0].read_bytes() == VALID_CONTENT

    persist.assert_called_once()
    session.commit.assert_called_once()
    session.rollback.assert_not_called()


def test_invalid_file_rejected(
    session: MagicMock,
    settings: Settings,
) -> None:
    with pytest.raises(FileValidationError):
        ingest_file(
            session,
            settings,
            "customers.csv",
            b"",
        )

    assert not settings.raw_storage_path.exists()

    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_storage_failure(
    session: MagicMock,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = MagicMock(side_effect=RawStorageError("Storage failure"))

    persist = MagicMock()

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.store_raw_file",
        storage,
    )

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.persist_ingestion_metadata",
        persist,
    )

    with pytest.raises(RawStorageError):
        ingest_file(
            session,
            settings,
            "customers.csv",
            VALID_CONTENT,
        )

    persist.assert_not_called()
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_metadata_failure_rolls_back_and_removes_file(
    session: MagicMock,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persist = MagicMock(side_effect=SQLAlchemyError("Database failure"))

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.persist_ingestion_metadata",
        persist,
    )

    with pytest.raises(
        IngestionError,
        match="Failed to persist ingestion metadata",
    ):
        ingest_file(
            session,
            settings,
            "customers.csv",
            VALID_CONTENT,
        )

    session.rollback.assert_called_once()
    session.commit.assert_not_called()

    assert not list(settings.raw_storage_path.iterdir())


def test_rollback_failure_retains_file(
    session: MagicMock,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persist = MagicMock(side_effect=SQLAlchemyError("Database failure"))

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.persist_ingestion_metadata",
        persist,
    )

    session.rollback.side_effect = SQLAlchemyError("Rollback failure")

    with pytest.raises(
        IngestionRecoveryError,
        match="Database rollback could not be completed",
    ):
        ingest_file(
            session,
            settings,
            "customers.csv",
            VALID_CONTENT,
        )

    session.rollback.assert_called_once()
    session.commit.assert_not_called()

    assert len(list(settings.raw_storage_path.iterdir())) == 1


def test_cleanup_failure(
    session: MagicMock,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persist = MagicMock(side_effect=SQLAlchemyError("Database failure"))

    cleanup = MagicMock(side_effect=RawStorageError("Cleanup failure"))

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.persist_ingestion_metadata",
        persist,
    )

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.delete_raw_file",
        cleanup,
    )

    with pytest.raises(
        IngestionRecoveryError,
        match="Raw file cleanup could not be completed",
    ):
        ingest_file(
            session,
            settings,
            "customers.csv",
            VALID_CONTENT,
        )

    session.rollback.assert_called_once()
    session.commit.assert_not_called()
    cleanup.assert_called_once()

    assert len(list(settings.raw_storage_path.iterdir())) == 1


def test_commit_failure_retains_file(
    session: MagicMock,
    settings: Settings,
    metadata: IngestionMetadata,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persist = MagicMock(return_value=metadata)

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.persist_ingestion_metadata",
        persist,
    )

    session.commit.side_effect = SQLAlchemyError("Commit outcome unknown")

    with pytest.raises(IngestionCommitError):
        ingest_file(
            session,
            settings,
            "customers.csv",
            VALID_CONTENT,
        )

    session.commit.assert_called_once()
    session.rollback.assert_called_once()

    files = list(settings.raw_storage_path.iterdir())

    assert len(files) == 1
    assert files[0].read_bytes() == VALID_CONTENT


@pytest.mark.parametrize(
    "sqlstate",
    ["23505", "23503", "40001", "40P01"],
)
def test_definite_commit_failure_removes_file(
    session: MagicMock,
    settings: Settings,
    metadata: IngestionMetadata,
    monkeypatch: pytest.MonkeyPatch,
    sqlstate: str,
) -> None:
    from sqlalchemy.exc import DBAPIError

    class TransactionRejectedError(Exception):
        def __init__(self, sqlstate: str) -> None:
            super().__init__("Transaction rejected")
            self.sqlstate = sqlstate

    original_error = TransactionRejectedError(sqlstate)

    persist = MagicMock(return_value=metadata)

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.persist_ingestion_metadata",
        persist,
    )

    session.commit.side_effect = DBAPIError(
        statement=None,
        params=None,
        orig=original_error,
        connection_invalidated=False,
    )

    with pytest.raises(
        IngestionError,
        match="Ingestion transaction was rejected",
    ):
        ingest_file(
            session,
            settings,
            "customers.csv",
            VALID_CONTENT,
        )

    session.commit.assert_called_once()
    session.rollback.assert_called_once()

    assert not list(settings.raw_storage_path.iterdir())


def test_disconnected_commit_retains_file(
    session: MagicMock,
    settings: Settings,
    metadata: IngestionMetadata,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.exc import DBAPIError

    persist = MagicMock(return_value=metadata)

    monkeypatch.setattr(
        "dataops_nexus.services.ingestion.persist_ingestion_metadata",
        persist,
    )

    session.commit.side_effect = DBAPIError(
        statement=None,
        params=None,
        orig=Exception("Connection lost"),
        connection_invalidated=True,
    )

    with pytest.raises(IngestionCommitError):
        ingest_file(
            session,
            settings,
            "customers.csv",
            VALID_CONTENT,
        )

    session.rollback.assert_called_once()

    files = list(settings.raw_storage_path.iterdir())

    assert len(files) == 1
    assert files[0].read_bytes() == VALID_CONTENT
