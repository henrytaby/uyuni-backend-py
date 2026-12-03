from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth.utils import get_password_hash
from app.models.user import User, UserLogLogin

PASSWORD = "SecretPass123*"


def _create_user(session: Session, username: str, is_active: bool) -> User:
    user = User(
        username=username,
        email=f"{username}@example.com",
        password_hash=get_password_hash(PASSWORD),
        is_active=is_active,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_inactive_user_cannot_login(client: TestClient, session: Session):
    """An inactive account must not receive tokens, even with valid credentials."""
    user = _create_user(session, "inactive_login", is_active=False)

    response = client.post(
        "/api/auth/login",
        data={"username": user.username, "password": PASSWORD},
    )

    assert response.status_code == 401
    assert "access_token" not in response.json()

    log = session.exec(
        select(UserLogLogin).where(UserLogLogin.username == user.username)
    ).first()
    assert log is not None
    assert log.user_id == user.id
    assert log.is_successful is False


def test_inactive_user_access_token_is_rejected(client: TestClient, session: Session):
    """Deactivating a user must invalidate access tokens already issued."""
    user = _create_user(session, "inactive_token", is_active=True)

    login_response = client.post(
        "/api/auth/login",
        data={"username": user.username, "password": PASSWORD},
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]

    user.is_active = False
    session.add(user)
    session.commit()

    response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
