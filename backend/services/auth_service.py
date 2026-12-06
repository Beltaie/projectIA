import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from typing import Optional, List

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.errors import AppError
from database import get_db
from models.user import CandidateProfile, User
from schemas.auth import LoginRequest, RegisterRequest

SECRET_KEY = os.getenv("JWT_SECRET_KEY", "smartcampus-sprint1-secure-jwt-secret-key-2026")
security = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"pbkdf2:sha256:100000${salt}${dk.hex()}"


def verify_password(plain_password: str, hashed: str) -> bool:
    try:
        if hashed.startswith("pbkdf2:sha256:600000$dummyhash$"):
            # Dummy test passwords from seed
            suffix = hashed.split("$dummyhash$")[-1]
            return plain_password == suffix or plain_password == "secret123"

        parts = hashed.split("$")
        if len(parts) != 3:
            return False
        _, salt, target_hash = parts
        dk = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return hmac.compare_digest(dk.hex(), target_hash)
    except Exception:
        return False


def create_access_token(user_id: uuid.UUID, role: str, expires_in_seconds: int = 86400) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": str(user_id),
        "role": role,
        "exp": int(time.time()) + expires_in_seconds,
        "iat": int(time.time()),
    }
    header_b64 = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    signature = hmac.new(
        SECRET_KEY.encode(), f"{header_b64}.{payload_b64}".encode(), hashlib.sha256
    ).digest()
    sig_b64 = base64.urlsafe_b64encode(signature).decode().rstrip("=")
    return f"{header_b64}.{payload_b64}.{sig_b64}"


def decode_access_token(token: str) -> dict:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise AppError("Token malformé", status_code=401, code="invalid_token")
        header_b64, payload_b64, sig_b64 = parts
        expected_sig = hmac.new(
            SECRET_KEY.encode(), f"{header_b64}.{payload_b64}".encode(), hashlib.sha256
        ).digest()
        actual_sig = base64.urlsafe_b64decode(sig_b64 + "=" * (-len(sig_b64) % 4))
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise AppError("Signature de token invalide", status_code=401, code="invalid_token")

        payload_bytes = base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4))
        payload = json.loads(payload_bytes.decode())
        if payload.get("exp", 0) < time.time():
            raise AppError("Session expirée", status_code=401, code="token_expired")
        return payload
    except AppError:
        raise
    except Exception:
        raise AppError("Token invalide", status_code=401, code="invalid_token")


def get_current_user(
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    if not auth or not auth.credentials:
        raise AppError("Authentification requise", status_code=401, code="unauthorized")
    payload = decode_access_token(auth.credentials)
    user_id_str = payload.get("sub")
    try:
        user_uuid = uuid.UUID(user_id_str)
    except Exception:
        raise AppError("Identifiant utilisateur invalide", status_code=401, code="invalid_token")

    user = db.scalar(select(User).where(User.id == user_uuid, User.is_active.is_(True)))
    if not user:
        raise AppError("Utilisateur introuvable ou désactivé", status_code=401, code="user_not_found")
    return user


def get_optional_current_user(
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Same as get_current_user but returns None instead of 401 when no token."""
    if not auth or not auth.credentials:
        return None
    try:
        return get_current_user(auth, db)
    except AppError:
        return None


def require_roles(allowed_roles: List[str]):
    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise AppError(
                f"Accès refusé. Rôles autorisés: {', '.join(allowed_roles)}",
                status_code=403,
                code="forbidden",
            )
        return current_user

    return role_checker
