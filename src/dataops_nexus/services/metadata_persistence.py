from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from dataops_nexus.db.models import Dataset, Pipeline, PipelineRun

INGESTION_PIPELINE_NAME = "file_ingestion"


@dataclass(frozen=True)
class IngestionMetadata:
    dataset_id: UUID
    pipeline_id: UUID
    pipeline_run_id: UUID


def get_or_create_ingestion_pipeline(
    session: Session,
) -> UUID:
    """Register or retrieve the shared ingestion pipeline."""

    statement = (
        insert(Pipeline)
        .values(
            id=uuid4(),
            name=INGESTION_PIPELINE_NAME,
            description="Local CSV and JSON file ingestion",
            source_type="file",
            status="active",
        )
        .on_conflict_do_nothing(
            index_elements=[Pipeline.name],
        )
    )

    session.execute(statement)

    pipeline_id = session.execute(
        select(Pipeline.id).where(Pipeline.name == INGESTION_PIPELINE_NAME)
    ).scalar_one()

    return pipeline_id


def persist_ingestion_metadata(
    session: Session,
    file_path: Path,
    file_format: str,
    started_at: datetime,
) -> IngestionMetadata:
    """Register metadata within the caller's transaction."""

    pipeline_id = get_or_create_ingestion_pipeline(session)

    dataset = Dataset(
        id=uuid4(),
        name=file_path.name,
        layer="raw",
        format=file_format,
        location=str(file_path),
    )

    pipeline_run = PipelineRun(
        id=uuid4(),
        pipeline_id=pipeline_id,
        status="success",
        started_at=started_at,
        finished_at=datetime.now(UTC),
        records_processed=None,
        error_message=None,
    )

    session.add(dataset)
    session.add(pipeline_run)
    session.flush()

    return IngestionMetadata(
        dataset_id=dataset.id,
        pipeline_id=pipeline_id,
        pipeline_run_id=pipeline_run.id,
    )
