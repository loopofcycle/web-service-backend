import hashlib
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from app.core.config import settings

_PASSWORD_ROUNDS = 120_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PASSWORD_ROUNDS,
    )
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not password or not stored or "$" not in stored:
        return False

    salt, digest_hex = stored.split("$", 1)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PASSWORD_ROUNDS,
    )
    return secrets.compare_digest(digest.hex(), digest_hex)


def require_admin_configured() -> None:
    if not settings.ADMIN_USER or not settings.ADMIN_PASSWORD:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin credentials are not configured on the server",
        )


def resolve_under_storage(relative_path: str, storage_root: str | None = None) -> Path:
    """Resolve a DB-stored relative path and reject path traversal."""
    root = Path(storage_root or settings.MOUNTED_STORAGE_PATH).resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file path",
        ) from exc
    return candidate


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer" or not value:
        return None
    return value.strip()


def service_token_matches(
    authorization: str | None = None,
    x_api_key: str | None = None,
) -> bool:
    expected = settings.API_SERVICE_TOKEN
    if not expected:
        return False
    provided = x_api_key or _extract_bearer(authorization)
    if not provided:
        return False
    return secrets.compare_digest(provided, expected)


async def require_service_auth(
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> None:
    """Require API_SERVICE_TOKEN via Authorization: Bearer or X-API-Key."""
    expected = settings.API_SERVICE_TOKEN
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API_SERVICE_TOKEN is not configured on the server",
        )

    if not service_token_matches(authorization, x_api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


ServiceAuth = Annotated[None, Depends(require_service_auth)]
