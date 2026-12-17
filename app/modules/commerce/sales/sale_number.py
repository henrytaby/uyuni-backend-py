import uuid

from sqlalchemy import text
from sqlmodel import Session

from app.core.tenancy.constants import DEFAULT_TENANT_ID

_POSTGRES_SALE_NUMBER_SEQUENCE = "commerce_sale_sale_number_seq"

_NEXT_COUNTER_VALUE_SQL = text(
    """
    INSERT INTO commerce_sale_number_sequence (tenant_id, name, last_value)
    VALUES (
        :tenant_id,
        'sale',
        COALESCE((SELECT MAX(sale_number) FROM commerce_sale), 0) + 1
    )
    ON CONFLICT (tenant_id, name) DO UPDATE
    SET last_value = commerce_sale_number_sequence.last_value + 1
    RETURNING last_value
    """
)


class SaleNumberGenerator:
    """Asigna el folio secuencial de venta de forma atómica y sin colisiones.

    PostgreSQL consume su secuencia nativa (no bloqueante y tolerante a huecos).
    Los motores sin secuencias nativas (SQLite en tests/dev) usan una fila
    contador por tenant con ``INSERT ... ON CONFLICT ... RETURNING``, que
    serializa la asignación dentro de la transacción y evita el ``MAX + 1``
    no atómico.

    ``tenant_id`` defaults to the historical Tenant #1 until Etapa 2 wires the
    request-scoped TenantContext.
    """

    def __init__(self, session: Session, tenant_id: uuid.UUID | None = None) -> None:
        self.session = session
        self.tenant_id = tenant_id or DEFAULT_TENANT_ID

    def next(self) -> int:
        if self._is_postgresql():
            return self._next_from_postgres_sequence()
        return self._next_from_counter()

    def _is_postgresql(self) -> bool:
        bind = self.session.get_bind()
        return bind is not None and bind.dialect.name == "postgresql"

    def _counter_tenant_param(self) -> str:
        bind = self.session.get_bind()
        if bind is not None and bind.dialect.name == "sqlite":
            # SQLAlchemy stores ``Uuid`` on SQLite as 32-char hex (no dashes).
            return self.tenant_id.hex
        return str(self.tenant_id)

    def _next_from_postgres_sequence(self) -> int:
        value = self.session.execute(
            text(f"SELECT nextval('{_POSTGRES_SALE_NUMBER_SEQUENCE}')")
        ).scalar_one()
        return int(value)

    def _next_from_counter(self) -> int:
        value = self.session.execute(
            _NEXT_COUNTER_VALUE_SQL,
            {"tenant_id": self._counter_tenant_param()},
        ).scalar_one()
        return int(value)
