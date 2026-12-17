"""Tests de la Etapa 1.5: UnitOfWork, atomicidad, lockout y audit log.

Cubren los criterios de aceptación del documento
``docs/saas-multitenant/01B-ETAPA-UNIT-OF-WORK-Y-TRANSACCIONES.md``:

1. Atomicidad: si falla el 2.º paso de un caso de uso, el 1.º hace rollback.
2. Lockout: un login fallido que retorna 401 persiste ``failed_login_attempts``.
3. Audit log: una petición que falla con 400 igual registra el log de acceso.
"""

from unittest.mock import patch

import pytest
from sqlmodel import Session, select

from app.core import db
from app.core.config import settings
from app.core.uow import UnitOfWork
from app.models.audit import AuditLog
from app.models.user import User
from app.modules.commerce.categories.models import Category
from app.modules.commerce.categories.repository import CategoryRepository
from app.modules.commerce.product_masters.models import ProductMaster
from app.modules.commerce.product_masters.service import ProductMasterService


# ---------------------------------------------------------------------------
# 1. Atomicidad / UnitOfWork
# ---------------------------------------------------------------------------
def test_unit_of_work_rolls_back_all_steps_on_failure(session: Session) -> None:
    """Si falla el segundo paso del caso de uso, el primero se revierte completo."""
    with pytest.raises(RuntimeError, match="second step failed"):
        with UnitOfWork(db.engine) as uow:
            repository = CategoryRepository(uow.session)
            # Paso 1: se materializa con flush() dentro de la transacción.
            repository.create(Category(code="UOW-ROLLBACK", name="Paso 1"))
            # Paso 2: falla antes de que el UnitOfWork haga commit.
            raise RuntimeError("second step failed")

    with Session(db.engine) as fresh:
        persisted = fresh.exec(
            select(Category).where(Category.code == "UOW-ROLLBACK")
        ).first()
        assert persisted is None


def test_unit_of_work_commits_once_on_success(session: Session) -> None:
    """Sin excepciones, el UnitOfWork confirma el único commit del caso de uso."""
    with UnitOfWork(db.engine) as uow:
        repository = CategoryRepository(uow.session)
        repository.create(Category(code="UOW-COMMIT", name="Persistida"))

    with Session(db.engine) as fresh:
        persisted = fresh.exec(
            select(Category).where(Category.code == "UOW-COMMIT")
        ).first()
        assert persisted is not None


def test_unit_of_work_begin_nested_savepoint_recovers(session: Session) -> None:
    """``begin_nested`` (SAVEPOINT) permite capturar un conflicto sin abortar todo."""
    from sqlalchemy.exc import IntegrityError

    with UnitOfWork(db.engine) as uow:
        repository = CategoryRepository(uow.session)
        repository.create(Category(code="UOW-SAVEPOINT", name="Fila externa"))

        # Transacción anidada que viola el UNIQUE de code y se revierte sola.
        with pytest.raises(IntegrityError):
            with uow.begin_nested():
                repository.create(Category(code="UOW-SAVEPOINT", name="Duplicada"))

    with Session(db.engine) as fresh:
        outer = fresh.exec(
            select(Category).where(Category.code == "UOW-SAVEPOINT")
        ).first()
        assert outer is not None
        assert outer.name == "Fila externa"
        duplicate = fresh.exec(
            select(Category).where(Category.name == "Duplicada")
        ).first()
        assert duplicate is None


def test_atomic_savepoint_preserves_prior_writes_on_recoverable_failure(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un fallo parcial recuperable (retry de folio) no revierte pasos previos."""
    from app.modules.commerce.products.models import Product
    from app.modules.commerce.products.service import ProductService
    from app.modules.commerce.sales.models import Sale
    from app.modules.commerce.sales.schemas import SaleCreate, SaleItemCreate
    from app.modules.commerce.sales.service import SaleService

    master = ProductMasterService(session).create(
        ProductMaster(
            item_number=9911,
            name="Producto Savepoint",
            official_price=120.0,
            minimum_price=50.0,
            published_price=120.0,
        )
    )
    product = ProductService(session).create(
        Product(
            master_product_id=master.id,
            cost_price=40.0,
            initial_quantity=3,
        )
    )
    session.add(Sale(sale_number=7, customer_name="Venta Existente"))
    session.commit()

    with UnitOfWork(db.engine) as uow:
        CategoryRepository(uow.session).create(
            Category(code="UOW-PRIOR", name="Paso previo")
        )
        sale_service = SaleService(uow.session)
        numbers = iter([7, 8])
        monkeypatch.setattr(sale_service, "get_next_sale_number", lambda: next(numbers))
        sale_service.create(
            SaleCreate(
                customer_name="Cliente Reintento",
                items=[
                    SaleItemCreate(
                        product_id=product.id,
                        quantity=1,
                        unit_price=100.0,
                    )
                ],
            )
        )

    with Session(db.engine) as fresh:
        prior = fresh.exec(select(Category).where(Category.code == "UOW-PRIOR")).first()
        assert prior is not None
        created_sale = fresh.exec(select(Sale).where(Sale.sale_number == 8)).first()
        assert created_sale is not None


def test_failed_login_lockout_uses_dedicated_session_not_request_session(
    session: Session,
) -> None:
    """El lockout persiste sin commitear (ni cerrar) la transacción del request."""
    from fastapi import Request

    from app.auth.service import AuthService
    from app.auth.utils import get_password_hash
    from app.core.exceptions import UnauthorizedException

    user = User(
        username="uow_dedicated_lockout",
        email="uow_dedicated_lockout@example.com",
        password_hash=get_password_hash("correct-password"),
        is_active=True,
    )
    session.add(user)
    session.commit()
    user_id = user.id

    class _Form:
        username = "uow_dedicated_lockout"
        password = "wrong-password"

    request = Request(
        scope={
            "type": "http",
            "method": "POST",
            "path": "/api/auth/login",
            "headers": [],
            "client": ("127.0.0.1", 1234),
        }
    )

    committed: list[Session] = []
    original_commit = Session.commit

    def tracking_commit(self: Session) -> None:
        committed.append(self)
        original_commit(self)

    with patch.object(Session, "commit", tracking_commit):
        with pytest.raises(UnauthorizedException):
            with UnitOfWork(db.engine) as uow:
                request_session = uow.session
                AuthService(uow.session).login_for_access_token(  # type: ignore[arg-type]
                    _Form(), request
                )

    assert committed
    assert all(session is not request_session for session in committed)

    with Session(db.engine) as fresh:
        refreshed = fresh.get(User, user_id)
        assert refreshed is not None
        assert refreshed.failed_login_attempts == 1


def test_orphan_asset_discard_uses_dedicated_session(
    session: Session,
) -> None:
    """El outbox de assets huérfanos no commitea la sesión del request."""
    from contextlib import contextmanager

    from app.core.storage.cloudinary_service import cloudinary_service
    from app.models.pending_asset_deletion import PendingAssetDeletion
    from app.modules.commerce.product_masters.models import ProductMaster
    from app.modules.commerce.product_masters.service import ProductMasterService

    master = ProductMaster(
        item_number=9912,
        name="Ficha Orphan UoW",
        official_price=100.0,
        minimum_price=80.0,
        published_price=100.0,
    )
    session.add(master)
    session.commit()
    master_id = master.id

    @contextmanager
    def failing_atomic(*_args, **_kwargs):
        raise RuntimeError("fallo de BD simulado")

    committed: list[Session] = []
    original_commit = Session.commit

    def tracking_commit(self: Session) -> None:
        committed.append(self)
        original_commit(self)

    with (
        patch.object(
            cloudinary_service,
            "upload_image",
            return_value={
                "url": "https://res.cloudinary.com/test/uow/orphan.webp",
                "public_id": "uow/orphan/asset",
                "format": "webp",
                "bytes": 10,
                "width": 10,
                "height": 10,
            },
        ),
        patch(
            "app.modules.commerce.product_masters.service.atomic",
            failing_atomic,
        ),
        patch.object(Session, "commit", tracking_commit),
    ):
        with pytest.raises(RuntimeError):
            with UnitOfWork(db.engine) as uow:
                request_session = uow.session
                ProductMasterService(uow.session).add_images(
                    master_id=master_id,
                    files_data=[
                        {
                            "content": b"fake-bytes",
                            "filename": "orphan.jpg",
                            "content_type": "image/jpeg",
                        }
                    ],
                    image_type="CATALOG",
                )

    assert committed
    assert all(session is not request_session for session in committed)

    with Session(db.engine) as fresh:
        pending = fresh.exec(
            select(PendingAssetDeletion).where(
                PendingAssetDeletion.public_id == "uow/orphan/asset"
            )
        ).first()
        assert pending is not None


def test_asset_deletion_discard_does_not_commit_request_uow(
    session: Session,
) -> None:
    """``discard_row`` en modo request no commitea (lo revierte la UoW)."""
    from app.core.storage.asset_deletion import AssetDeletionService
    from app.models.pending_asset_deletion import PendingAssetDeletion

    seed = PendingAssetDeletion(public_id="uow/asset/discard", reason="test")
    session.add(seed)
    session.commit()
    row_id = seed.id

    with pytest.raises(RuntimeError, match="abort request"):
        with UnitOfWork(db.engine) as uow:
            AssetDeletionService(uow.session).discard_row(row_id)
            assert uow.session.get(PendingAssetDeletion, row_id) is None
            raise RuntimeError("abort request")

    # Si discard_row hubiera commiteado, la fila no reaparecería tras el rollback.
    with Session(db.engine) as fresh:
        assert fresh.get(PendingAssetDeletion, row_id) is not None


def test_asset_deletion_process_pending_does_not_commit_request_uow(
    session: Session,
) -> None:
    """``process_pending`` en modo request no commitea por fila (solo ``flush()``)."""
    from app.core.storage.asset_deletion import AssetDeletionService
    from app.models.pending_asset_deletion import PendingAssetDeletion

    seed = PendingAssetDeletion(public_id="uow/asset/process", reason="test")
    session.add(seed)
    session.commit()

    with pytest.raises(RuntimeError, match="abort request"):
        with UnitOfWork(db.engine) as uow:
            with patch(
                "app.core.storage.asset_deletion.cloudinary_service.delete_image",
                return_value=True,
            ):
                deleted = AssetDeletionService(uow.session).process_pending(limit=10)
            assert deleted == 1
            raise RuntimeError("abort request")

    # Si process_pending hubiera commiteado por fila, la fila ya no existiría.
    with Session(db.engine) as fresh:
        row = fresh.exec(
            select(PendingAssetDeletion).where(
                PendingAssetDeletion.public_id == "uow/asset/process"
            )
        ).first()
        assert row is not None


# ---------------------------------------------------------------------------
# 1b. Frontera transaccional real vía HTTP (sin override de get_session)
# ---------------------------------------------------------------------------
def _real_uow_client(session: Session):
    """Cliente con la dependency real ``get_uow`` (sin override de sesión)."""
    from fastapi.testclient import TestClient

    from app.auth.utils import get_password_hash
    from app.main import app

    session.add(
        User(
            username="uow_http_user",
            email="uow_http@example.com",
            password_hash=get_password_hash("password"),
            is_superuser=True,
            is_active=True,
        )
    )
    session.commit()

    app.dependency_overrides.pop(db.get_session, None)
    client = TestClient(app)
    login = client.post(
        "/api/auth/login",
        data={"username": "uow_http_user", "password": "password"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return client, {"Authorization": f"Bearer {token}"}


def test_http_request_commits_uow_on_success(session: Session) -> None:
    """Un 2xx confirma el commit único del request."""
    client, headers = _real_uow_client(session)

    response = client.post(
        "/api/commerce/categories/",
        json={"code": "UOW-HTTP-OK", "name": "Commit HTTP"},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    with Session(db.engine) as fresh:
        persisted = fresh.exec(
            select(Category).where(Category.code == "UOW-HTTP-OK")
        ).first()
        assert persisted is not None


def test_http_request_rolls_back_uow_on_400(session: Session) -> None:
    """Un 400 revierte todo lo escrito durante el request (una sola transacción)."""
    from app.core.exceptions import BadRequestException
    from app.modules.commerce.categories.service import CategoryService

    client, headers = _real_uow_client(session)

    def write_then_fail(self: CategoryService, data: Category) -> Category:
        self.repository.create(data)
        raise BadRequestException(detail="falla de negocio tras escribir")

    with patch.object(CategoryService, "create", write_then_fail):
        response = client.post(
            "/api/commerce/categories/",
            json={"code": "UOW-HTTP-ROLLBACK", "name": "Rollback HTTP"},
            headers=headers,
        )
    assert response.status_code == 400, response.text

    with Session(db.engine) as fresh:
        persisted = fresh.exec(
            select(Category).where(Category.code == "UOW-HTTP-ROLLBACK")
        ).first()
        assert persisted is None


# ---------------------------------------------------------------------------
# 2. Lockout: el contador persiste aunque el login retorne 401
# ---------------------------------------------------------------------------
def test_failed_login_401_persists_lockout_counter(client, session: Session) -> None:
    from app.auth.utils import get_password_hash

    user = User(
        username="uow_lockout_user",
        email="uow_lockout@example.com",
        password_hash=get_password_hash("correct-password"),
        is_active=True,
    )
    session.add(user)
    session.commit()
    user_id = user.id

    response = client.post(
        "/api/auth/login",
        data={"username": "uow_lockout_user", "password": "wrong-password"},
    )
    assert response.status_code == 401

    # Verificación en una sesión nueva para confirmar que quedó en DB (commit
    # dedicado), no solo en el identity map de la sesión del request.
    with Session(db.engine) as fresh:
        refreshed = fresh.get(User, user_id)
        assert refreshed is not None
        assert refreshed.failed_login_attempts == 1


# ---------------------------------------------------------------------------
# 3. Audit log: un 400 igual registra el access log (sesión independiente)
# ---------------------------------------------------------------------------
def test_audit_log_records_access_on_400(client, session: Session) -> None:
    with (
        patch.object(settings, "ENABLE_ACCESS_AUDIT", True),
        patch.object(
            settings,
            "AUDIT_LOG_INCLUDED_METHODS",
            [*settings.AUDIT_LOG_INCLUDED_METHODS, "POST"],
        ),
    ):
        response = client.post("/api/auth/refresh")
        assert response.status_code == 400

    session.expire_all()
    log = session.exec(
        select(AuditLog)
        .where(
            AuditLog.action == "ACCESS",
            AuditLog.entity_id == "/api/auth/refresh",
        )
        .order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())  # type: ignore
    ).first()
    assert log is not None
    changes = log.changes
    assert isinstance(changes, dict)
    assert changes["status_code"] == 400
    assert changes["method"] == "POST"
