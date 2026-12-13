# Data Flow

## Overview

DataOps Nexus uses a layered data-processing model that separates ingestion, raw storage, transformation, validation, curated data, and operational metadata.

## Current Implemented Data Flow

```mermaid
flowchart TD
    Source[CSV / JSON File] --> API[FastAPI POST /ingest]
    API --> Validation[File Validation]
    Validation -->|Invalid| Error[HTTP 400 or 415]
    Validation -->|Valid| Storage[Local Raw Storage]
    Storage --> Metadata[(PostgreSQL)]
    Metadata --> Dataset[Dataset Metadata]
    Metadata --> Pipeline[Pipeline Metadata]
    Metadata --> Run[Pipeline Run Metadata]
    Metadata --> Response[HTTP 201 Created]
```

The current implementation validates uploaded CSV and JSON files,
stores accepted files under `data/raw/`, and persists operational
metadata in PostgreSQL.

Dataset identifiers, storage locations, pipeline identifiers,
execution status, and timestamps support operational traceability.

Kafka, distributed processing, quarantine datasets, and curated
medallion layers belong to future implementation phases.

## Planned Data Flow

```mermaid
flowchart TD
    Source[CSV / JSON / API]
    API[FastAPI Ingestion]
    Event[Kafka Event]

    Bronze[Bronze Layer]
    Validation[Schema & Data Quality Validation]
    Quarantine[Quarantine Layer]
    Silver[Silver Layer]
    Gold[Gold Layer]

    Metadata[(PostgreSQL Metadata Store)]
    Dashboard[Streamlit Dashboard]
    AI[AI Incident Investigator]

    Source --> API
    API --> Event
    API --> Metadata

    Event --> Bronze
    Bronze --> Validation

    Validation -->|Valid| Silver
    Validation -->|Invalid| Quarantine
    Validation --> Metadata

    Silver --> Gold

    Gold --> Dashboard
    Gold --> Metadata

    Metadata --> Dashboard
    Metadata --> AI
```

## Processing Stages

### 1. Source Ingestion

Supported sources will initially include:

- CSV
- JSON
- REST API

### 2. API Validation

FastAPI validates ingestion requests before publishing platform events.

### 3. Event Streaming

Kafka decouples ingestion from downstream data processing.

### 4. Bronze Storage

Raw input data is stored without destructive transformation.

### 5. Validation and Data Quality

Records are evaluated against schema and quality rules.

Examples:

- required fields
- data types
- duplicate records
- accepted values
- null thresholds

### 6. Quarantine

Invalid records are isolated rather than silently discarded.

This supports:

- investigation
- correction
- replay
- auditability

### 7. Silver Processing

Valid records are cleaned, standardized, and transformed into trusted datasets.

### 8. Gold Processing

Gold datasets contain analytics-ready or business-ready aggregations.

### 9. Metadata Registration

Pipeline execution and data-quality metadata are stored in PostgreSQL.

### 10. Consumption

Trusted metadata and results are exposed through:

- dashboards
- catalog
- lineage
- monitoring
- AI-assisted incident analysis

## Data Engineering Principle

The platform should preserve enough raw and operational context to support reproducibility, debugging, replay, and auditability.
