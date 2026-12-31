import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.engine import get_session
from app.db.models import User, UserSession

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


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def session_cookie_secure(request: Request) -> bool:
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if forwarded:
        return forwarded == "https"
    return request.url.scheme == "https"


def set_session_cookie(response: Response, request: Request, token: str) -> None:
    max_age = max(int(settings.SESSION_TTL_HOURS), 1) * 3600
    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=session_cookie_secure(request),
        path="/",
    )


def clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        key=settings.SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=session_cookie_secure(request),
    )


def extract_user_session_token(
    authorization: str | None = None,
    cookie_token: str | None = None,
) -> str | None:
    bearer = _extract_bearer(authorization)
    if bearer and not service_token_matches(authorization, None):
        return bearer
    if cookie_token:
        return cookie_token.strip() or None
    return None


async def create_user_session(session: AsyncSession, user: User) -> str:
    token = secrets.token_urlsafe(32)
    ttl_hours = max(int(settings.SESSION_TTL_HOURS), 1)
    session.add(
        UserSession(
            id=uuid.uuid4(),
            user_id=user.id,
            token_hash=hash_session_token(token),
            expires_at=_utcnow() + timedelta(hours=ttl_hours),
        )
    )
    await session.commit()
    return token


async def load_user_for_session_token(session: AsyncSession, token: str | None) -> User | None:
    if not token:
        return None

    token_hash = hash_session_token(token)
    session_query = await session.execute(
        select(UserSession).where(UserSession.token_hash == token_hash)
    )
    user_session = session_query.scalars().first()
    if not user_session:
        return None

    if user_session.expires_at <= _utcnow():
        await session.delete(user_session)
        await session.commit()
        return None

    user_query = await session.execute(select(User).where(User.id == user_session.user_id))
    return user_query.scalars().first()


async def revoke_user_session(session: AsyncSession, token: str | None) -> None:
    if not token:
        return
    await session.execute(
        delete(UserSession).where(UserSession.token_hash == hash_session_token(token))
    )
    await session.commit()


async def get_optional_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> User | None:
    cookie_token = request.cookies.get(settings.SESSION_COOKIE_NAME)
    token = extract_user_session_token(authorization, cookie_token)
    return await load_user_for_session_token(session, token)


async def require_user_session(
    user: Annotated[User | None, Depends(get_optional_user)],
) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="login session required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(require_user_session)]
OptionalUser = Annotated[User | None, Depends(get_optional_user)]
