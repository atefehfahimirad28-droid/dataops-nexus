import os
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from dataops_nexus.core.config import Settings
from dataops_nexus.db.models import Dataset, Pipeline, PipelineRun
from dataops_nexus.db.session import engine
from dataops_nexus.services.ingestion import ingest_file
from dataops_nexus.services.metadata_persistence import (
    INGESTION_PIPELINE_NAME,
    persist_ingestion_metadata,
)

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_INTEGRATION_TESTS") != "1",
    reason="Set RUN_DB_INTEGRATION_TESTS=1 to enable integration tests",
)


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    with engine.connect() as connection:
        transaction = connection.begin()

        try:
            with Session(
                bind=connection,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session
        finally:
            transaction.rollback()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        raw_storage_path=tmp_path / "raw",
        upload_max_size_bytes=1024,
    )


@pytest.mark.parametrize(
    ("filename", "content", "expected_format"),
    [
        ("customers.csv", b"id,name\n1,Alice\n", "csv"),
        ("customers.json", b'[{"id": 1}]', "json"),
    ],
)
def test_ingestion_persists_metadata(
    db_session: Session,
    settings: Settings,
    filename: str,
    content: bytes,
    expected_format: str,
) -> None:
    result = ingest_file(
        db_session,
        settings,
        filename,
        content,
    )

    dataset = db_session.get(Dataset, result.dataset_id)
    pipeline = db_session.get(Pipeline, result.pipeline_id)
    pipeline_run = db_session.get(
        PipelineRun,
        result.pipeline_run_id,
    )

    assert dataset is not None
    assert pipeline is not None
    assert pipeline_run is not None

    assert dataset.layer == "raw"
    assert dataset.format == expected_format

    stored_file = Path(dataset.location)

    assert stored_file.exists()
    assert stored_file.read_bytes() == content
    assert dataset.name == stored_file.name

    assert pipeline.name == INGESTION_PIPELINE_NAME
    assert pipeline.source_type == "file"
    assert pipeline.status == "active"

    assert pipeline_run.pipeline_id == pipeline.id
    assert pipeline_run.status == "success"
    assert pipeline_run.finished_at is not None
    assert pipeline_run.finished_at >= pipeline_run.started_at
    assert pipeline_run.records_processed is None
    assert pipeline_run.error_message is None


def test_ingestion_reuses_existing_pipeline(
    db_session: Session,
    settings: Settings,
) -> None:
    first = ingest_file(
        db_session,
        settings,
        "first.csv",
        b"id\n1\n",
    )

    second = ingest_file(
        db_session,
        settings,
        "second.csv",
        b"id\n2\n",
    )

    assert first.pipeline_id == second.pipeline_id
    assert first.dataset_id != second.dataset_id
    assert first.pipeline_run_id != second.pipeline_run_id

    pipelines = db_session.scalars(
        select(Pipeline).where(Pipeline.name == INGESTION_PIPELINE_NAME)
    ).all()

    assert len(pipelines) == 1

    assert len(list(settings.raw_storage_path.iterdir())) == 2


def test_metadata_transaction_rollback(
    db_session: Session,
    tmp_path: Path,
) -> None:
    file_path = tmp_path / f"{uuid4().hex}.csv"

    result = persist_ingestion_metadata(
        session=db_session,
        file_path=file_path,
        file_format="csv",
        started_at=datetime.now(UTC),
    )

    assert (
        db_session.get(
            Dataset,
            result.dataset_id,
        )
        is not None
    )

    assert (
        db_session.get(
            PipelineRun,
            result.pipeline_run_id,
        )
        is not None
    )

    db_session.rollback()

    assert (
        db_session.get(
            Dataset,
            result.dataset_id,
        )
        is None
    )

    assert (
        db_session.get(
            PipelineRun,
            result.pipeline_run_id,
        )
        is None
    )


def test_committed_metadata_visible_from_another_session(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline_name = f"test_ingestion_{uuid4().hex}"

    monkeypatch.setattr(
        "dataops_nexus.services.metadata_persistence.INGESTION_PIPELINE_NAME",
        pipeline_name,
    )

    result = None

    try:
        with engine.connect() as writer_connection:
            with Session(bind=writer_connection) as writer:
                result = ingest_file(
                    writer,
                    settings,
                    "commit_test.csv",
                    b"id,name\n1,Alice\n",
                )

                with Session(engine) as reader:
                    dataset = reader.get(Dataset, result.dataset_id)
                    pipeline = reader.get(Pipeline, result.pipeline_id)
                    pipeline_run = reader.get(
                        PipelineRun,
                        result.pipeline_run_id,
                    )

                    assert dataset is not None
                    assert pipeline is not None
                    assert pipeline_run is not None

                    assert dataset.format == "csv"
                    assert pipeline.name == pipeline_name
                    assert pipeline_run.status == "success"
                    assert pipeline_run.pipeline_id == pipeline.id
                    assert Path(dataset.location).read_bytes() == (
                        b"id,name\n1,Alice\n"
                    )

    finally:
        if result is not None:
            with Session(engine) as cleanup:
                pipeline_run = cleanup.get(PipelineRun, result.pipeline_run_id)
                dataset = cleanup.get(Dataset, result.dataset_id)
                pipeline = cleanup.get(Pipeline, result.pipeline_id)

                if pipeline_run is not None:
                    cleanup.delete(pipeline_run)

                cleanup.flush()

                if dataset is not None:
                    cleanup.delete(dataset)

                if pipeline is not None:
                    cleanup.delete(pipeline)

                cleanup.commit()
