import json
import uuid
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import settings
from app.core.filters import register_sqlite_unaccent
from app.core.uow import UnitOfWork

# from ..models.module import Module, ModuleGroup
# from ..models.role import Role, RoleModule
# from ..models.user import User, UserRole, UserRevokedToken

"""
Docs about this implementation
https://fastapi.tiangolo.com/tutorial/sql-databases/#run-the-app

WARNING: create_db_and_tables() uses SQLModel.metadata.create_all() which is
suitable for development and testing. For production deployments, use Alembic
migrations to manage database schema changes safely.
"""


def json_serializer(obj: Any) -> str:
    if isinstance(obj, uuid.UUID):
        return str(obj)
    return json.dumps(obj, ensure_ascii=False)


# Configuración de Engine optimizada para Cloud / Serverless (Neon, PostgreSQL)
engine_kwargs: dict[str, Any] = {
    "echo": False,
    "json_serializer": json_serializer,
    # pool_pre_ping prueba la conexión antes de usarla; si Neon cerró el SSL por
    # inactividad, reconecta transparentemente sin lanzar OperationalError.
    "pool_pre_ping": True,
}

if not settings.DATABASE_URL.startswith("sqlite"):
    # Recicla conexiones cada 5 min para evitar timeouts de SSL/PgBouncer
    engine_kwargs["pool_recycle"] = 300
    engine_kwargs["pool_size"] = 10
    engine_kwargs["max_overflow"] = 20

engine: Engine = create_engine(
    settings.DATABASE_URL,
    **engine_kwargs,
)
register_sqlite_unaccent(engine)


def create_db_and_tables():
    SQLModel.metadata.create_all(engine)


def get_uow() -> Iterator[UnitOfWork]:
    """Dependency: una única transacción (UnitOfWork) por request HTTP.

    - Sin excepción: ``COMMIT`` único al finalizar el request.
    - Con excepción: ``ROLLBACK`` completo (p. ej. un 400/401/403 de negocio).
    """
    uow = UnitOfWork(engine)
    with uow:
        yield uow


def get_session(uow: Annotated[UnitOfWork, Depends(get_uow)]) -> Session:
    """Dependency: expone la ``Session`` gestionada por el ``UnitOfWork``.

    Mantiene la compatibilidad con los routers que dependen de ``SessionDep``
    mientras se comparte la misma transacción del request.
    """
    return uow.session


SessionDep = Annotated[Session, Depends(get_session)]
UoWDep = Annotated[UnitOfWork, Depends(get_uow)]


def open_dedicated_session(session: Session) -> Session:
    """Abre una ``Session`` independiente contra el bind de ``session``.

    Se usa para operaciones que deben persistir aunque la transacción del
    request haga rollback (lockout de login, outbox de assets huérfanos) sin
    ejecutar ``commit()`` sobre la sesión del ``UnitOfWork``.
    """
    return Session(session.get_bind())
