from datetime import datetime
from typing import List, Literal, Optional, get_args

from pydantic import BaseModel, ConfigDict, Field

SourceType = Literal["REGLEMENT", "BROCHURE", "CATALOGUE", "CALENDRIER", "TARIFS", "AUTRE"]
SOURCE_TYPE_VALUES = get_args(SourceType)
SyncOperation = Literal["add", "update", "delete"]
SyncStatus = Literal["pending", "running", "succeeded", "failed"]


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    institution_id: int = Field(ge=1)
    source_type: SourceType


class DocumentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    file_path: str
    version_number: int
    is_active: bool
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    institution_id: int
    source_type: str
    created_at: datetime
    updated_at: datetime
    versions: List[DocumentVersionOut] = Field(default_factory=list)


class SyncJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    document_version_id: Optional[int] = None
    operation: SyncOperation
    status: SyncStatus
    error_message: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class DocumentDetailOut(DocumentOut):
    sync_jobs: List[SyncJobOut] = Field(default_factory=list)
