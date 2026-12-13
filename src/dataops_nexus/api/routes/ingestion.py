import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from dataops_nexus.core.config import Settings, get_settings
from dataops_nexus.db.session import get_db
from dataops_nexus.services.file_validation import (
    FileTooLargeError,
    FileValidationError,
    UnsupportedFileTypeError,
)
from dataops_nexus.services.ingestion import (
    IngestionCommitError,
    IngestionError,
    ingest_file,
)
from dataops_nexus.services.raw_storage import RawStorageError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ingestion"])


class IngestionResponse(BaseModel):
    dataset_id: UUID
    pipeline_id: UUID
    pipeline_run_id: UUID
    status: str


@router.post(
    "/ingest",
    response_model=IngestionResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "Invalid file"},
        413: {"description": "File too large"},
        415: {"description": "Unsupported file format"},
        500: {"description": "Internal ingestion failure"},
        503: {"description": "Transaction outcome unavailable"},
    },
)
def upload_file(
    file: Annotated[UploadFile, File()],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> IngestionResponse:
    """Upload a CSV or JSON file and register its metadata."""

    try:
        content = file.file.read(settings.upload_max_size_bytes + 1)

        if len(content) > settings.upload_max_size_bytes:
            raise FileTooLargeError("File exceeds the maximum allowed size.")

        metadata = ingest_file(
            session=session,
            settings=settings,
            filename=file.filename or "",
            content=content,
        )

    except FileTooLargeError as exc:
        raise HTTPException(
            status_code=413,
            detail=str(exc),
        ) from exc

    except UnsupportedFileTypeError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc

    except FileValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except IngestionCommitError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ingestion transaction outcome could not be confirmed.",
        ) from exc

    except (RawStorageError, IngestionError, OSError) as exc:
        logger.exception("File ingestion failed.")

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="File ingestion failed.",
        ) from exc

    return IngestionResponse(
        dataset_id=metadata.dataset_id,
        pipeline_id=metadata.pipeline_id,
        pipeline_run_id=metadata.pipeline_run_id,
        status="success",
    )
