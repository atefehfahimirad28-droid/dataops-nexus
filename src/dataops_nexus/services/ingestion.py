import logging
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from dataops_nexus.core.config import Settings
from dataops_nexus.services.file_validation import validate_file
from dataops_nexus.services.metadata_persistence import (
    IngestionMetadata,
    persist_ingestion_metadata,
)
from dataops_nexus.services.raw_storage import (
    RawStorageError,
    delete_raw_file,
    store_raw_file,
)

logger = logging.getLogger(__name__)


class IngestionError(RuntimeError):
    """Raised when ingestion metadata persistence fails."""


class IngestionRecoveryError(IngestionError):
    """Raised when ingestion failure recovery is incomplete."""


class IngestionCommitError(IngestionError):
    """Raised when the transaction commit cannot be confirmed."""


def rollback_and_cleanup(
    session: Session,
    file_path: Path,
) -> None:
    """Roll back a failed transaction and remove its raw file."""

    try:
        session.rollback()
    except Exception as exc:
        logger.exception("Database rollback failed.")
        raise IngestionRecoveryError(
            "Database rollback could not be completed."
        ) from exc

    try:
        delete_raw_file(file_path)
    except RawStorageError as exc:
        logger.exception("Raw file cleanup failed.")
        raise IngestionRecoveryError(
            "Raw file cleanup could not be completed."
        ) from exc


def is_definite_commit_failure(exc: Exception) -> bool:
    """Identify confirmed PostgreSQL transaction rejection."""

    if not isinstance(exc, DBAPIError):
        return False

    if exc.connection_invalidated:
        return False

    sqlstate = getattr(exc.orig, "sqlstate", None)

    if not isinstance(sqlstate, str):
        return False

    return sqlstate.startswith("23") or sqlstate in {
        "40001",
        "40P01",
    }


def ingest_file(
    session: Session,
    settings: Settings,
    filename: str,
    content: bytes,
) -> IngestionMetadata:
    """Validate, store, and register an uploaded file."""

    started_at = datetime.now(UTC)

    file_format = validate_file(
        filename=filename,
        content=content,
        max_size_bytes=settings.upload_max_size_bytes,
    )

    file_path = store_raw_file(
        content=content,
        file_format=file_format,
        storage_path=settings.raw_storage_path,
    )

    try:
        metadata = persist_ingestion_metadata(
            session=session,
            file_path=file_path,
            file_format=file_format,
            started_at=started_at,
        )

    except Exception as exc:
        logger.exception("Metadata persistence failed.")
        rollback_and_cleanup(session, file_path)

        raise IngestionError("Failed to persist ingestion metadata.") from exc

    try:
        session.commit()

    except Exception as exc:
        if is_definite_commit_failure(exc):
            logger.exception("Ingestion transaction rejected.")
            rollback_and_cleanup(session, file_path)

            raise IngestionError("Ingestion transaction was rejected.") from exc

        logger.exception(
            "Ingestion commit could not be confirmed. "
            "Raw file retained for reconciliation: %s",
            file_path,
        )

        try:
            session.rollback()
        except Exception:
            logger.exception("Rollback after commit failure failed.")

        raise IngestionCommitError(
            "Ingestion transaction outcome could not be confirmed."
        ) from exc

    return metadata
