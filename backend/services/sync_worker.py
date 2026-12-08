"""Synchronization worker (SA-47): consumes the sync_jobs queue.

For each pending job: extract the stored file, chunk it, embed the chunks and
persist them in document_chunks (pgvector). Jobs never raise: failures are
recorded on the job row (status failed + error_message).
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from config.settings import settings
from models.document import DocumentChunk, DocumentVersion, SyncJob
from services.chunking import chunk_pages
from services.document_extraction import extract_pages
from services.embedding_service import EmbeddingProvider, get_embedding_provider


@dataclass
class SyncRunReport:
    processed: int = 0
    succeeded: int = 0
    failed: int = 0
    errors: List[Dict] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _process_job(db: Session, job: SyncJob, provider: EmbeddingProvider, storage_root: Path) -> None:
    job.status = "running"
    job.started_at = _now()
    db.flush()
    try:
        version = db.get(DocumentVersion, job.document_version_id) if job.document_version_id else None
        if version is None:
            raise FileNotFoundError("Version de document introuvable pour ce job")
        db.query(DocumentChunk).filter_by(document_version_id=version.id).delete(
            synchronize_session=False
        )
        db.flush()
        if job.operation != "delete":
            pages = extract_pages(storage_root / version.file_path)
            chunks = chunk_pages(pages)
            vectors = provider.embed([chunk.content for chunk in chunks]) if chunks else []
            for chunk, vector in zip(chunks, vectors):
                db.add(
                    DocumentChunk(
                        document_version_id=version.id,
                        chunk_index=chunk.chunk_index,
                        content=chunk.content,
                        page_number=chunk.page_number,
                        vecteur=vector,
                    )
                )
        job.status = "succeeded"
        job.error_message = None
    except Exception as exc:
        db.rollback()
        job.status = "failed"
        job.error_message = str(exc)[:500]
    job.completed_at = _now()


def process_pending_jobs(
    db: Session,
    provider: Optional[EmbeddingProvider] = None,
    storage_root: Optional[Path] = None,
) -> SyncRunReport:
    provider = provider or get_embedding_provider()
    storage_root = Path(storage_root or settings.document_storage_dir)
    report = SyncRunReport()
    jobs = db.scalars(
        select(SyncJob).where(SyncJob.status == "pending").order_by(SyncJob.created_at, SyncJob.id)
    ).all()
    for job in jobs:
        report.processed += 1
        _process_job(db, job, provider, storage_root)
        db.commit()
        if job.status == "succeeded":
            report.succeeded += 1
        else:
            report.failed += 1
            report.errors.append({"job_id": job.id, "error": job.error_message})
    return report
