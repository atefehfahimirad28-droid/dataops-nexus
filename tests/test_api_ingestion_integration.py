import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from dataops_nexus.core.config import Settings, get_settings
from dataops_nexus.db.models import Dataset, Pipeline, PipelineRun
from dataops_nexus.db.session import engine
from dataops_nexus.main import app

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_INTEGRATION_TESTS") != "1",
    reason="Set RUN_DB_INTEGRATION_TESTS=1 to enable integration tests",
)


@pytest.mark.parametrize(
    ("filename", "content", "expected_format"),
    [
        ("customers.csv", b"id,name\n1,Alice\n", "csv"),
        ("customers.json", b'[{"id": 1}]', "json"),
    ],
)
def test_upload_persists_file_and_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    content: bytes,
    expected_format: str,
) -> None:
    pipeline_name = f"test_api_ingestion_{uuid4().hex}"

    settings = Settings(
        raw_storage_path=tmp_path / "raw",
        upload_max_size_bytes=1024,
    )

    monkeypatch.setattr(
        "dataops_nexus.services.metadata_persistence.INGESTION_PIPELINE_NAME",
        pipeline_name,
    )

    app.dependency_overrides[get_settings] = lambda: settings

    try:
        with TestClient(app) as client:
            response = client.post(
                "/ingest",
                files={"file": (filename, content)},
            )

        assert response.status_code == 201

        body = response.json()

        assert body["status"] == "success"

        dataset_id = UUID(body["dataset_id"])
        pipeline_id = UUID(body["pipeline_id"])
        pipeline_run_id = UUID(body["pipeline_run_id"])

        with Session(engine) as session:
            dataset = session.get(Dataset, dataset_id)
            pipeline = session.get(Pipeline, pipeline_id)
            pipeline_run = session.get(
                PipelineRun,
                pipeline_run_id,
            )

            assert dataset is not None
            assert pipeline is not None
            assert pipeline_run is not None

            assert dataset.format == expected_format
            assert dataset.layer == "raw"
            assert pipeline.name == pipeline_name
            assert pipeline_run.pipeline_id == pipeline.id
            assert pipeline_run.status == "success"

            stored_file = Path(dataset.location)

            assert stored_file.parent == settings.raw_storage_path
            assert stored_file.read_bytes() == content

    finally:
        app.dependency_overrides.pop(get_settings, None)

        with Session(engine) as cleanup:
            pipeline_id_to_delete = cleanup.scalar(
                select(Pipeline.id).where(Pipeline.name == pipeline_name)
            )

            if pipeline_id_to_delete is not None:
                cleanup.execute(
                    delete(PipelineRun).where(
                        PipelineRun.pipeline_id == pipeline_id_to_delete
                    )
                )

                cleanup.execute(
                    delete(Pipeline).where(Pipeline.id == pipeline_id_to_delete)
                )

            for stored_file in settings.raw_storage_path.glob("*"):
                cleanup.execute(
                    delete(Dataset).where(Dataset.location == str(stored_file))
                )

            cleanup.commit()
