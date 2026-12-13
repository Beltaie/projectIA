"""Shared upload validation and local file storage helpers (SA-42 / SA-70 prerequisite)."""

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import AbstractSet, Optional
from uuid import uuid4

from fastapi import UploadFile

from config.settings import settings
from core.errors import AppError

ALLOWED_DOCUMENT_EXTENSIONS = frozenset({".pdf", ".docx"})
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass(frozen=True)
class StoredFile:
    original_filename: str
    extension: str
    relative_path: str
    storage_path: Path
    size_bytes: int
    sha256: str
    content_type: Optional[str] = None


def sanitize_filename(filename: Optional[str]) -> str:
    """Return a safe basename stripped of directory components and control characters."""
    normalized = (filename or "").replace("\\", "/")
    base = os.path.basename(normalized).strip()
    cleaned = _CONTROL_CHARS_RE.sub("", base).strip()
    if not cleaned or cleaned in {".", ".."}:
        return "document"
    if len(cleaned) <= 255:
        return cleaned
    stem, ext = os.path.splitext(cleaned)
    return f"{stem[: 255 - len(ext)]}{ext}"


def validate_extension(
    filename: Optional[str],
    allowed_extensions: AbstractSet[str] = ALLOWED_DOCUMENT_EXTENSIONS,
) -> str:
    """Validate and return the normalized lowercase file extension."""
    extension = os.path.splitext(filename or "")[1].lower()
    if extension not in allowed_extensions:
        raise AppError(
            "Format de fichier non supporté (PDF ou DOCX uniquement)",
            status_code=400,
            code="unsupported_file_type",
        )
    return extension


def validate_file_signature(extension: str, content: bytes) -> None:
    """Verify binary header magic bytes match the declared PDF or DOCX extension."""
    if extension == ".pdf":
        if not content.lstrip().startswith(b"%PDF-"):
            raise AppError(
                "Le contenu du fichier ne correspond pas à un PDF valide.",
                status_code=400,
                code="invalid_file_signature",
            )
    elif extension == ".docx":
        if not content.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            raise AppError(
                "Le contenu du fichier ne correspond pas à une archive DOCX valide.",
                status_code=400,
                code="invalid_file_signature",
            )


def _normalize_subdir(subdir: str) -> str:
    if not subdir:
        return ""
    stripped = subdir.strip()
    if stripped.startswith(("/", "\\")) or ":" in stripped or "\\" in stripped:
        raise AppError(
            "Sous-répertoire de stockage invalide.",
            status_code=400,
            code="invalid_storage_subdir",
        )
    parts = [part for part in stripped.split("/") if part]
    if any(part in {".", ".."} for part in parts):
        raise AppError(
            "Sous-répertoire de stockage invalide.",
            status_code=400,
            code="invalid_storage_subdir",
        )
    return "/".join(parts)


async def save_upload_file(
    file: UploadFile,
    *,
    base_dir: Optional[Path] = None,
    subdir: str = "",
    allowed_extensions: AbstractSet[str] = ALLOWED_DOCUMENT_EXTENSIONS,
    max_bytes: Optional[int] = None,
    verify_signature: bool = False,
) -> StoredFile:
    """Validate and persist an uploaded file into an isolated local storage directory."""
    extension = validate_extension(file.filename, allowed_extensions=allowed_extensions)
    content = await file.read()
    if not content:
        raise AppError("Le fichier envoyé est vide.", status_code=400, code="empty_file")

    limit = settings.document_max_upload_bytes if max_bytes is None else max_bytes
    if len(content) > limit:
        raise AppError("Fichier trop volumineux", status_code=413, code="file_too_large")

    if verify_signature:
        validate_file_signature(extension, content)

    clean_subdir = _normalize_subdir(subdir)
    root = Path(base_dir or settings.document_storage_dir)
    target_dir = root.joinpath(*clean_subdir.split("/")) if clean_subdir else root
    target_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{uuid4().hex}{extension}"
    target_path = target_dir / stored_name
    target_path.write_bytes(content)

    relative_path = f"{clean_subdir}/{stored_name}" if clean_subdir else stored_name
    return StoredFile(
        original_filename=sanitize_filename(file.filename),
        extension=extension,
        relative_path=relative_path,
        storage_path=target_path,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        content_type=file.content_type,
    )


def resolve_stored_path(relative_path: str, *, base_dir: Optional[Path] = None) -> Path:
    """Resolve a stored relative path while guarding against path traversal."""
    cleaned = (relative_path or "").strip()
    if not cleaned or cleaned.startswith(("/", "\\")) or ":" in cleaned or "\\" in cleaned:
        raise AppError("Chemin de fichier invalide.", status_code=400, code="invalid_file_path")

    parts = [part for part in cleaned.split("/") if part]
    if not parts or any(part in {".", ".."} for part in parts):
        raise AppError("Chemin de fichier invalide.", status_code=400, code="invalid_file_path")

    root = Path(base_dir or settings.document_storage_dir).resolve()
    candidate = root.joinpath(*parts).resolve()
    if not candidate.is_relative_to(root):
        raise AppError("Chemin de fichier non autorisé.", status_code=400, code="invalid_file_path")
    return candidate


def delete_stored_file(relative_path: str, *, base_dir: Optional[Path] = None) -> bool:
    """Safely delete a stored file by its relative path if it exists."""
    target = resolve_stored_path(relative_path, base_dir=base_dir)
    if target.is_file():
        target.unlink()
        return True
    return False
