from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.errors import AppError
from database import get_db
from models.catalog import Institution
from models.document import Document, DocumentVersion, SyncJob
from models.user import User
from schemas.document import DocumentDetailOut, DocumentOut, SOURCE_TYPE_VALUES
from services.auth_service import require_roles
from services.file_storage import (
    ALLOWED_DOCUMENT_EXTENSIONS,
    delete_stored_file,
    save_upload_file,
    validate_extension,
)
from services.sync_worker import SyncRunReport, process_pending_jobs

router = APIRouter(prefix="/api/documents", tags=["documents"])

ALLOWED_EXTENSIONS = ALLOWED_DOCUMENT_EXTENSIONS
MANAGER_ROLES = ["RESPONSABLE", "ADMINISTRATEUR"]


@router.post("/upload", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    institution_id: int = Form(...),
    source_type: str = Form(...),
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    cleaned_title = title.strip()
    if not cleaned_title or len(cleaned_title) > 255:
        raise AppError("Titre invalide (1 à 255 caractères)", status_code=400, code="invalid_title")
    if source_type not in SOURCE_TYPE_VALUES:
        raise AppError(
            f"Type de source invalide. Types autorisés: {', '.join(SOURCE_TYPE_VALUES)}",
            status_code=400,
            code="invalid_source_type",
        )
    validate_extension(file.filename, allowed_extensions=ALLOWED_EXTENSIONS)
    if db.get(Institution, institution_id) is None:
        raise AppError("Institution introuvable", status_code=404, code="institution_not_found")

    stored = await save_upload_file(
        file,
        allowed_extensions=ALLOWED_EXTENSIONS,
        verify_signature=False,
    )

    try:
        document = Document(title=cleaned_title, institution_id=institution_id, source_type=source_type)
        version = DocumentVersion(
            document=document, file_path=stored.relative_path, version_number=1, is_active=True
        )
        db.add_all([document, version])
        db.flush()
        db.add(SyncJob(document_id=document.id, document_version_id=version.id, operation="add"))
        db.commit()
    except Exception:
        db.rollback()
        delete_stored_file(stored.relative_path)
        raise
    db.refresh(document)
    return DocumentOut.model_validate(document)


@router.post("/sync-jobs/run", response_model=SyncRunReport)
def run_sync_jobs(
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    return process_pending_jobs(db)


@router.get("", response_model=List[DocumentOut])
def list_documents(
    institution_id: Optional[int] = Query(None),
    source_type: Optional[str] = Query(None),
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    stmt = select(Document).order_by(Document.id)
    if institution_id is not None:
        stmt = stmt.where(Document.institution_id == institution_id)
    if source_type is not None:
        stmt = stmt.where(Document.source_type == source_type)
    return list(db.scalars(stmt).all())


@router.get("/{document_id}", response_model=DocumentDetailOut)
def get_document(
    document_id: int,
    current_user: User = Depends(require_roles(MANAGER_ROLES)),
    db: Session = Depends(get_db),
):
    document = db.get(Document, document_id)
    if document is None:
        raise AppError("Document introuvable", status_code=404, code="document_not_found")
    return DocumentDetailOut.model_validate(document)
