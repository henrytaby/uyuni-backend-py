import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.core.config import settings
from app.core.db import SessionDep
from app.models.role import Role, RoleModule
from app.models.user import User, UserRevokedToken, UserRole

SECRET_KEY: str = settings.SECRET_KEY
ALGORITHM: str = settings.ALGORITHM
ACCESS_TOKEN_EXPIRE_MINUTES: int = settings.ACCESS_TOKEN_EXPIRE_MINUTES
REFRESH_TOKEN_EXPIRE_DAYS: int = settings.REFRESH_TOKEN_EXPIRE_DAYS

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(
    tokenUrl="/api/auth/login", auto_error=False
)


def get_password_hash(password: str) -> str:
    """Hash a plain password using bcrypt (cost factor 12).

    Returns the hash as a ``str`` with the ``$2b$`` prefix, compatible with
    existing hashes generated previously by passlib — no data migration needed.
    """
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against a bcrypt ``$2b$`` hashed password."""
    return bcrypt.checkpw(
        plain_password.encode("utf-8"),
        hashed_password.encode("utf-8"),
    )


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    """Authenticate a user by username and password."""
    user = get_user(db, username)
    if not user or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def get_user(db: Session, username: str) -> User | None:
    """Retrieve a user by username from the database."""
    query = select(User).where(User.username == username)
    return db.exec(query).first()


def get_user_with_permissions(db: Session, username: str) -> User | None:
    """Retrieve a user with RBAC relationships eagerly loaded.

    PermissionChecker traverses user_roles -> role -> role_modules -> module on
    every protected request. Eager loading avoids N+1 queries during auth.
    """
    query = (
        select(User)
        .where(User.username == username)
        .options(
            selectinload(User.user_roles)  # type: ignore[arg-type]
            .selectinload(UserRole.role)  # type: ignore[arg-type]
            .selectinload(Role.role_modules)  # type: ignore[arg-type]
            .selectinload(RoleModule.module)  # type: ignore[arg-type]
        )
    )
    return db.exec(query).first()


def create_access_token(
    data: dict[str, Any], expires_delta: timedelta | None = None
) -> str:
    """Create a JWT access token with optional expiration delta."""
    to_encode = {**data}
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=15)
    to_encode.update({"exp": expire})

    # Ensure UUIDs are strings for JWT encoding
    for k, v in to_encode.items():
        if isinstance(v, uuid.UUID):
            to_encode[k] = str(v)

    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def decode_token(token: str, verify_exp: bool = True) -> dict[str, Any]:
    """Decode a JWT token and return the payload."""
    payload: dict[str, Any] = jwt.decode(
        token, SECRET_KEY, algorithms=[ALGORITHM], options={"verify_exp": verify_exp}
    )
    return payload


def get_current_user(db: SessionDep, token: str = Depends(oauth2_scheme)) -> User:
    """Extract and validate the current user from the JWT token."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str | None = payload.get("sub")
        if username is None:
            raise credentials_exception
    except jwt.InvalidTokenError:
        raise credentials_exception from None

    # Verificar si el token está revocado
    query = select(UserRevokedToken).where(UserRevokedToken.token == token)
    revoked_token = db.exec(query).first()
    if revoked_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has been revoked"
        )

    user = get_user_with_permissions(db, username)
    if user is None or not user.is_active:
        raise credentials_exception
    return user
