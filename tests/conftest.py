import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.core.db import get_session
from app.core.filters import register_sqlite_unaccent
from app.main import app
from app.models.pending_asset_deletion import PendingAssetDeletion  # noqa: F401
from app.modules.commerce.batches.models import Batch  # noqa: F401
from app.modules.commerce.categories.models import Category  # noqa: F401
from app.modules.commerce.channels.models import SalesChannel  # noqa: F401
from app.modules.commerce.product_masters.models import ProductMaster  # noqa: F401
from app.modules.commerce.products.models import Product  # noqa: F401

# Import all models to ensure metadata is populated for creation
from app.modules.commerce.rounds.models import InvestmentRound  # noqa: F401
from app.modules.commerce.sales.models import Sale, SaleItem  # noqa: F401
from app.modules.commerce.storage_locations.models import (  # noqa: F401
    StorageLocation,
)


@pytest.fixture(name="session")
def session_fixture():
    # Use in-memory SQLite for tests
    import json
    import uuid

    def json_serializer(obj):
        if isinstance(obj, uuid.UUID):
            return str(obj)
        return json.dumps(obj, ensure_ascii=False)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        json_serializer=json_serializer,
    )
    register_sqlite_unaccent(test_engine)
    SQLModel.metadata.create_all(test_engine)

    # Patch global engine for get_session() and other direct references
    from app.core import db

    db.engine = test_engine

    # Patch app.state.engine so AuditMiddleware (which resolves the engine
    # via request.app.state.engine) uses the test engine.
    app.state.engine = test_engine

    # Also register hooks manually here since lifespan might have run with old engine
    # (though hooks are on Session class, so it's fine)
    from app.core.audit import register_audit_hooks

    register_audit_hooks(test_engine)

    with Session(test_engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(session: Session):
    def get_session_override():
        return session

    app.dependency_overrides[get_session] = get_session_override
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture(name="superuser")
def superuser_fixture(session: Session):
    from app.auth.utils import get_password_hash
    from app.models.user import User

    user = User(
        username="superuser",
        email="superuser@example.com",
        password_hash=get_password_hash("password"),
        is_superuser=True,
        is_active=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture(name="superuser_token_headers")
def superuser_token_headers_fixture(client: TestClient, superuser):
    return get_authorization_headers(client, superuser.username, "password")


def get_authorization_headers(client: TestClient, username: str, password: str) -> dict:
    login_data = {
        "username": username,
        "password": password,
    }
    r = client.post("/api/auth/login", data=login_data)
    tokens = r.json()
    a_token = tokens["access_token"]
    headers = {"Authorization": f"Bearer {a_token}"}
    return headers
