import uuid
from typing import Any

from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.core.filters import FilterOp, FilterSpec
from app.core.repository import BaseRepository
from app.models.user import User, UserRole


class UserRepository(BaseRepository[User]):
    searchable_fields = [
        "username",
        "email",
        "first_name",
        "last_name",
        "phone",
        "city",
    ]
    filter_fields = {
        "is_active": FilterOp.EQ,
        "is_superuser": FilterOp.EQ,
        "is_verified": FilterOp.EQ,
        "country": FilterOp.EQ,
        "city": FilterOp.ILIKE,
        "created_from": FilterSpec("created_at", FilterOp.DATE_FROM),
        "created_to": FilterSpec("created_at", FilterOp.DATE_TO),
    }
    sortable_fields = frozenset(
        {
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "phone",
            "country",
            "city",
            "is_active",
            "is_superuser",
            "is_verified",
            "created_at",
            "updated_at",
            "last_login_at",
        }
    )

    def __init__(self, session: Session):
        super().__init__(session, User)

    def _base_select_statement(self) -> Any:
        return select(User).options(
            selectinload(User.user_roles).selectinload(UserRole.role)  # type: ignore[arg-type]
        )

    def get_by_id(self, id: uuid.UUID | int) -> User | None:
        statement = self._base_select_statement().where(User.id == id)
        return self.session.exec(statement).first()  # type: ignore[no-any-return]
