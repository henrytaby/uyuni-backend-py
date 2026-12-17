from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.core.exceptions import BadRequestException


def ensure_outer_transaction(session: Session) -> None:
    """Garantiza una transacción externa real antes de abrir un ``SAVEPOINT``.

    SQLite (driver ``pysqlite``) no inicia la transacción hasta el primer DML;
    un ``SAVEPOINT`` emitido como primera operación se convierte en la
    transacción de nivel superior y su ``RELEASE`` confirmaría los cambios.
    Por eso se emite un ``BEGIN`` explícito cuando aún no hay transacción.

    PostgreSQL ya abre la transacción externa al invocar ``begin_nested()``.
    """
    connection = session.connection()
    if connection.dialect.name != "sqlite":
        return
    raw_connection = connection.connection.dbapi_connection
    if not getattr(raw_connection, "in_transaction", False):
        connection.exec_driver_sql("BEGIN")


@contextmanager
def atomic(session: Session, conflict_detail: str) -> Iterator[None]:
    """Ejecuta un bloque dentro de un ``SAVEPOINT`` (transacción anidada).

    El ``commit()`` pertenece exclusivamente al ``UnitOfWork`` del request
    (``app.core.db.get_uow``). Este contexto:

    - materializa los cambios con ``flush()`` para detectar ``IntegrityError``
      temprano y traducirlo a un error de negocio (400);
    - ante cualquier fallo revierte **solo su bloque** (``SAVEPOINT``), no la
      transacción completa del request, de modo que las escrituras previas del
      mismo caso de uso sobreviven a un fallo parcial recuperable;
    - un ``SAVEPOINT`` no borra ``SET LOCAL app.tenant_id`` en PostgreSQL.
    """
    ensure_outer_transaction(session)
    nested = session.begin_nested()
    try:
        yield
        session.flush()
    except IntegrityError as exc:
        nested.rollback()
        raise BadRequestException(detail=conflict_detail) from exc
    except Exception:
        nested.rollback()
        raise
    else:
        nested.commit()
