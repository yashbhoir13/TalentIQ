from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import bcrypt
from cryptography.fernet import Fernet, InvalidToken
from jose import JWTError, jwt

from backend.app.core.config import get_settings


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), hashed_password.encode("utf-8")
        )
    except ValueError:
        return False


def create_access_token(
    subject: str,
    org_id: str,
    role: str,
    expires_delta: Optional[timedelta] = None,
) -> str:
    settings = get_settings()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "org_id": org_id,
        "role": role,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> Optional[dict[str, Any]]:
    settings = get_settings()
    try:
        return jwt.decode(
            token, settings.secret_key, algorithms=[settings.jwt_algorithm]
        )
    except JWTError:
        return None


def _get_fernet() -> Fernet:
    return Fernet(get_settings().derived_fernet_key)


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt stored credential with current key.") from exc


def generate_api_key(prefix: str = "tiq_evt_") -> tuple[str, str]:
    raw = f"{prefix}{secrets.token_urlsafe(32)}"
    return raw, hash_api_key(raw)


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def verify_api_key(raw_key: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(raw_key), expected_hash)


def pseudonymize_identifier(value: str, salt: str = "") -> str:
    if not value:
        return ""
    settings = get_settings()
    material = f"{settings.secret_key}:{salt}:{value}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()[:12].upper()


def mask_email(email: Optional[str]) -> Optional[str]:
    if not email or "@" not in email:
        return None
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked_local = "*" * len(local)
    else:
        masked_local = f"{local[0]}{'*' * (len(local) - 2)}{local[-1]}"
    return f"{masked_local}@{domain}"


def mask_name(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    parts = name.strip().split()
    return " ".join(f"{p[0]}***" if len(p) > 1 else "*" for p in parts)


def sanitize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove sensitive keys before storing payloads in audit or ingestion logs."""
    sensitive = {
        "password",
        "token",
        "access_token",
        "refresh_token",
        "client_secret",
        "authorization",
        "api_key",
        "secret",
        "ssn",
        "pan",
        "bank_account",
    }
    cleaned: dict[str, Any] = {}
    for k, v in payload.items():
        if k.lower() in sensitive:
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, dict):
            cleaned[k] = sanitize_payload(v)
        else:
            cleaned[k] = v
    return cleaned
