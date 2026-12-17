import uuid
from functools import lru_cache
from typing import Any, Mapping, Optional, Sequence, Type
from typing import cast as typing_cast

from sqlalchemy import String, cast
from sqlalchemy import inspect as sa_inspect
from sqlmodel import Session, SQLModel, col, func, or_, select

from app.core.filters import (
    BaseFilterParams,
    FilterOp,
    FilterSpec,
    accent_insensitive_ilike,
    build_sqlalchemy_filters,
)


@lru_cache(maxsize=None)
def _get_model_columns(model: type[SQLModel]) -> Any:
    mapper = sa_inspect(model, raiseerr=False)
    return mapper.columns if mapper is not None else {}


class BaseRepository[ModelType: SQLModel]:
    searchable_fields: list[str] = []
    filter_fields: dict[str, FilterOp | FilterSpec] = {}
    sortable_fields: frozenset[str] | set[str] | None = None
    excluded_sort_fields: frozenset[str] = frozenset({"password_hash"})

    def __init__(self, session: Session, model: Type[ModelType]):
        self.session = session
        self.model = model

    def _base_select_statement(self) -> Any:
        """Hook para personalizar el SELECT base (p. ej. selectinload en subclases)."""
        return select(self.model)

    def _apply_filters(
        self,
        statement: Any,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
        extra_filters: Optional[list[Any]] = None,
    ) -> Any:
        clauses = build_sqlalchemy_filters(self.model, self.filter_fields, filters)
        if clauses:
            statement = statement.where(*clauses)
        if extra_filters:
            statement = statement.where(*extra_filters)
        return statement

    def _apply_search(self, statement, search: Optional[str]):
        cleaned = search.strip() if search else ""
        if cleaned and self.searchable_fields:
            search_filters = []
            for field in self.searchable_fields:
                if not hasattr(self.model, field):
                    continue

                column = getattr(self.model, field)
                # Cast all fields to String for a true "Global Search"
                # This handles mixed types (int, float) in PostgreSQL
                try:
                    target = col(column)
                    search_filters.append(
                        accent_insensitive_ilike(cast(target, String), cleaned)
                    )
                except Exception:
                    search_filters.append(
                        accent_insensitive_ilike(cast(column, String), cleaned)
                    )

            if search_filters:
                statement = statement.where(or_(*search_filters))
        return statement

    def _resolve_sort_column(self, sort_by: str) -> Any | None:
        if sort_by in self.excluded_sort_fields:
            return None

        if self.sortable_fields is not None and sort_by not in self.sortable_fields:
            return None

        table_columns = _get_model_columns(self.model)
        if sort_by in table_columns:
            return getattr(self.model, sort_by)

        return None

    def _order_statement(
        self,
        statement: Any,
        expr: Any,
        sort_order: str = "asc",
        sort_by: Optional[str] = None,
    ) -> Any:
        is_desc = sort_order.strip().lower() == "desc"
        ordered = statement.order_by(expr.desc() if is_desc else expr.asc())
        table_columns = _get_model_columns(self.model)
        if sort_by != "id" and "id" in table_columns:
            id_col = table_columns["id"]
            ordered = ordered.order_by(id_col.desc() if is_desc else id_col.asc())
        return ordered

    def _apply_sorting(
        self,
        statement: Any,
        sort_by: Optional[str] = None,
        sort_order: str = "asc",
    ) -> Any:
        """Aplica ORDER BY permitido; sort_by no soportado se ignora (HTTP 200)."""
        if not sort_by:
            return statement

        column = self._resolve_sort_column(sort_by)
        if column is not None:
            return self._order_statement(
                statement, column, sort_order=sort_order, sort_by=sort_by
            )

        return statement

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: Optional[str] = None,
        sort_order: str = "asc",
        search: Optional[str] = None,
        extra_filters: Optional[list[Any]] = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> Sequence[ModelType]:
        statement = self._base_select_statement()

        # Apply generic search and declarative filters
        statement = self._apply_search(statement, search)
        statement = self._apply_filters(
            statement, filters=filters, extra_filters=extra_filters
        )
        statement = self._apply_sorting(
            statement, sort_by=sort_by, sort_order=sort_order
        )

        # Proteger contra ataques DoS de memoria acotando el límite entre 1 y 500
        safe_offset = max(0, offset)
        safe_limit = min(max(1, limit), 500) if limit is not None else 100
        statement = statement.offset(safe_offset).limit(safe_limit)
        return self.session.exec(statement).all()  # type: ignore[no-any-return]

    def count(
        self,
        search: Optional[str] = None,
        extra_filters: Optional[list[Any]] = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> int:
        statement = select(func.count()).select_from(self.model)

        # Apply generic search and declarative filters to count
        statement = self._apply_search(statement, search)
        statement = self._apply_filters(
            statement, filters=filters, extra_filters=extra_filters
        )

        result = self.session.exec(statement).one()
        return int(result)  # type: ignore[arg-type]

    def get_by_id(self, id: uuid.UUID | int) -> Optional[ModelType]:
        return self.session.get(self.model, id)

    def _select_for_update_statement(self, id: uuid.UUID | int) -> Any:
        id_column = _get_model_columns(self.model)["id"]
        return select(self.model).where(id_column == id).with_for_update()

    def get_by_id_for_update(self, id: uuid.UUID | int) -> Optional[ModelType]:
        """Bloquea la fila para evitar carreras entre validación y borrado."""
        return typing_cast(
            Optional[ModelType],
            self.session.exec(self._select_for_update_statement(id)).one_or_none(),
        )

    def create(self, obj: ModelType) -> ModelType:
        """Persiste ``obj`` con ``flush()`` (sin ``commit()``).

        El ``commit`` pertenece al ``UnitOfWork`` del request. El ``flush``
        materializa el ``id`` generado en la transacción actual.
        """
        self.session.add(obj)
        self.session.flush()
        self.session.refresh(obj)
        return obj

    def update(self, id: uuid.UUID | int, obj_data: dict) -> Optional[ModelType]:
        """Actualiza un registro existente con ``flush()`` (sin ``commit()``)."""
        db_obj = self.get_by_id(id)
        if not db_obj:
            return None

        for key, value in obj_data.items():
            setattr(db_obj, key, value)

        self.session.add(db_obj)
        self.session.flush()
        self.session.refresh(db_obj)
        return db_obj

    def delete(self, id: uuid.UUID | int) -> bool:
        """Elimina un registro con ``flush()`` (sin ``commit()``)."""
        db_obj = self.get_by_id(id)
        if not db_obj:
            return False

        self.session.delete(db_obj)
        self.session.flush()
        return True
