"""Unit of Work: única frontera transaccional por caso de uso / request HTTP.

Resuelve el Bloqueante B1 antes de activar PostgreSQL RLS:

- Cada request abre **una sola** transacción (``COMMIT`` al finalizar, o
  ``ROLLBACK`` atómico completo ante cualquier excepción).
- Los repositorios y servicios solo hacen ``flush()``; nunca ``commit()``.
- En Etapa 2 el hook ``after_begin`` aplicará ``SET LOCAL app.tenant_id`` y ese
  valor sobrevive durante todo el request porque el ``COMMIT`` ocurre al final.
- Las transacciones anidadas usan ``SAVEPOINT`` (``begin_nested``), que **no**
  borra ``SET LOCAL`` en PostgreSQL.
"""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Protocol

from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.core.transactions import ensure_outer_transaction


class IUnitOfWork(Protocol):
    """Contrato del Unit of Work (frontera transaccional explícita)."""

    session: Session

    def __enter__(self) -> "IUnitOfWork": ...

    def __exit__(self, exc_type, exc, tb) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def begin_nested(self) -> AbstractContextManager[Session]: ...


class UnitOfWork:
    """Implementación concreta del Unit of Work sobre una única ``Session``.

    Uso en request HTTP (ver ``app.core.db.get_uow``)::

        with UnitOfWork(engine) as uow:
            service = MyService(uow.session)
            service.do_work()  # solo flush()
            # commit implícito al salir sin excepción

    Uso en scripts CLI::

        with UnitOfWork(engine) as uow:
            ...  # flush() por repositorio
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._session: Session | None = None

    @property
    def session(self) -> Session:
        if self._session is None:
            raise RuntimeError(
                "UnitOfWork no está activo; use 'with UnitOfWork(engine):'"
            )
        return self._session

    def __enter__(self) -> "UnitOfWork":
        self._session = Session(self._engine)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        session = self._session
        if session is None:
            return
        try:
            if exc_type is None:
                session.commit()
            else:
                session.rollback()
        finally:
            session.close()
            self._session = None

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    @contextmanager
    def begin_nested(self) -> Iterator[Session]:
        """Abre un ``SAVEPOINT`` (transacción anidada).

        Permite capturar un ``IntegrityError`` y recuperarse sin abortar la
        transacción principal del request.
        """
        ensure_outer_transaction(self.session)
        nested = self.session.begin_nested()
        try:
            yield self.session
        except Exception:
            nested.rollback()
            raise
        else:
            nested.commit()
