from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.core.exceptions import BadRequestException


@contextmanager
def atomic(session: Session, conflict_detail: str) -> Iterator[None]:
    """Ejecuta un bloque como unidad de trabajo con un único commit.

    Si la base de datos rechaza la operación por una clave foránea, revierte
    todo el bloque y responde como error de negocio (400) en lugar de 500.
    """
    try:
        yield
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise BadRequestException(detail=conflict_detail) from exc
    except Exception:
        session.rollback()
        raise
