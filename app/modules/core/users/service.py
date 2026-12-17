from typing import Any, Mapping, Sequence
from uuid import UUID

from sqlmodel import Session, col, func, select

from app.auth.utils import get_password_hash
from app.core.exceptions import BadRequestException, NotFoundException
from app.core.filters import BaseFilterParams
from app.core.transactions import atomic
from app.models.role import Role
from app.models.user import User, UserLogLogin, UserRole
from app.modules.core.users.repository import UserRepository


class UserService:
    def __init__(self, session: Session):
        self.repository = UserRepository(session)
        self.session = session

    @staticmethod
    def _merge_legacy_filters(
        filters: BaseFilterParams | Mapping[str, Any] | None,
        is_active: bool | None,
        is_superuser: bool | None,
    ) -> dict[str, Any]:
        merged: dict[str, Any] = (
            filters.to_filter_dict()
            if isinstance(filters, BaseFilterParams)
            else dict(filters or {})
        )
        if is_active is not None:
            merged.setdefault("is_active", is_active)
        if is_superuser is not None:
            merged.setdefault("is_superuser", is_superuser)
        return merged

    def _validate_role_slugs(self, role_slugs: list[str]) -> list[Role]:
        validated_roles: list[Role] = []
        for slug in role_slugs:
            role_obj = self.session.exec(
                select(Role).where(Role.slug == slug, Role.is_active == True)  # noqa: E712
            ).first()
            if not role_obj:
                raise BadRequestException(
                    detail=f"El rol '{slug}' no existe o está inactivo"
                )
            validated_roles.append(role_obj)
        return validated_roles

    def _sync_user_roles(self, user_id: UUID, target_roles: list[Role]) -> None:
        existing_user_roles = self.session.exec(
            select(UserRole).where(UserRole.user_id == user_id)
        ).all()
        existing_by_slug = {
            ur.role.slug: ur for ur in existing_user_roles if ur.role is not None
        }
        target_by_slug = {role.slug: role for role in target_roles}
        target_set = set(target_by_slug)

        # 1. Deactivate roles that are no longer assigned
        for slug, ur in existing_by_slug.items():
            if slug not in target_set and ur.is_active:
                ur.is_active = False
                self.session.add(ur)

        # 2. Add or re-activate roles in target_set
        for slug, role in target_by_slug.items():
            if slug in existing_by_slug:
                ur = existing_by_slug[slug]
                if not ur.is_active:
                    ur.is_active = True
                    self.session.add(ur)
            else:
                new_ur = UserRole(user_id=user_id, role_id=role.id, is_active=True)
                self.session.add(new_ur)

    def create(
        self, data: User, password: str, role_slugs: list[str] | None = None
    ) -> User:
        # Check unique username
        query_username = select(User).where(User.username == data.username)
        if self.session.exec(query_username).first():
            raise BadRequestException(detail="El nombre de usuario ya está registrado")

        # Check unique email
        query_email = select(User).where(User.email == data.email)
        if self.session.exec(query_email).first():
            raise BadRequestException(detail="El correo electrónico ya está registrado")

        # Validate role_slugs if provided
        validated_roles = self._validate_role_slugs(role_slugs) if role_slugs else []

        # Set password hash
        data.password_hash = get_password_hash(password)

        with atomic(
            self.session,
            "No se pudo crear el usuario por un conflicto de datos.",
        ):
            created_user = self.repository.create(data, commit=False)
            for role in validated_roles:
                self.session.add(
                    UserRole(
                        user_id=created_user.id,
                        role_id=role.id,
                        is_active=True,
                    )
                )

        return self.get_by_id(created_user.id) or created_user

    def get_all(
        self,
        offset: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "asc",
        search: str | None = None,
        is_active: bool | None = None,
        is_superuser: bool | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> Sequence[User]:
        resolved_filters = self._merge_legacy_filters(filters, is_active, is_superuser)
        return self.repository.get_all(
            offset, limit, sort_by, sort_order, search, filters=resolved_filters
        )

    def get_by_id(self, id: UUID) -> User | None:
        return self.repository.get_by_id(id)

    def update(self, id: UUID, data_dict: dict) -> User | None:
        db_user = self.get_by_id(id)
        if not db_user:
            return None

        # Check unique username if updated
        if "username" in data_dict and data_dict["username"] != db_user.username:
            query_username = select(User).where(User.username == data_dict["username"])
            if self.session.exec(query_username).first():
                raise BadRequestException(
                    detail="El nombre de usuario ya está registrado"
                )

        # Check unique email if updated
        if "email" in data_dict and data_dict["email"] != db_user.email:
            query_email = select(User).where(User.email == data_dict["email"])
            if self.session.exec(query_email).first():
                raise BadRequestException(
                    detail="El correo electrónico ya está registrado"
                )

        # Handle password hashing
        if "password" in data_dict:
            password = data_dict.pop("password")
            if password:
                data_dict["password_hash"] = get_password_hash(password)

        # Handle role_slugs synchronization
        sync_roles = False
        validated_target_roles: list[Role] = []
        if "role_slugs" in data_dict:
            sync_roles = True
            raw_slugs = data_dict.pop("role_slugs")
            target_role_slugs = raw_slugs if raw_slugs is not None else []
            validated_target_roles = self._validate_role_slugs(target_role_slugs)

        with atomic(
            self.session,
            "No se pudo actualizar el usuario por un conflicto de datos.",
        ):
            updated_user = self.repository.update(id, data_dict, commit=False)
            if not updated_user:
                return None

            if sync_roles:
                self._sync_user_roles(updated_user.id, validated_target_roles)

        return self.get_by_id(updated_user.id)

    def assign_role(self, user_id: UUID, role_slug: str) -> User | None:
        user = self.get_by_id(user_id)
        if not user:
            return None

        role = self._validate_role_slugs([role_slug])[0]

        existing = self.session.exec(
            select(UserRole).where(
                UserRole.user_id == user_id,
                UserRole.role_id == role.id,
            )
        ).first()

        with atomic(
            self.session,
            "No se pudo asignar el rol por un conflicto de datos.",
        ):
            if existing:
                if not existing.is_active:
                    existing.is_active = True
                    self.session.add(existing)
            else:
                self.session.add(
                    UserRole(
                        user_id=user_id,
                        role_id=role.id,
                        is_active=True,
                    )
                )

        return self.get_by_id(user_id)

    def remove_role(self, user_id: UUID, role_slug: str) -> User | None:
        user = self.get_by_id(user_id)
        if not user:
            return None

        role = self.session.exec(select(Role).where(Role.slug == role_slug)).first()
        if not role:
            return user

        existing = self.session.exec(
            select(UserRole).where(
                UserRole.user_id == user_id,
                UserRole.role_id == role.id,
                UserRole.is_active == True,  # noqa: E712
            )
        ).first()

        with atomic(
            self.session,
            "No se pudo revocar el rol por un conflicto de datos.",
        ):
            if existing:
                existing.is_active = False
                self.session.add(existing)

        return self.get_by_id(user_id)

    def delete(self, id: UUID) -> bool:
        return self.repository.delete(id)

    def count(
        self,
        search: str | None = None,
        is_active: bool | None = None,
        is_superuser: bool | None = None,
        filters: BaseFilterParams | Mapping[str, Any] | None = None,
    ) -> int:
        resolved_filters = self._merge_legacy_filters(filters, is_active, is_superuser)
        return self.repository.count(search, filters=resolved_filters)

    def get_login_history(
        self,
        user_id: UUID,
        offset: int = 0,
        limit: int = 50,
        is_successful: bool | None = None,
    ) -> Sequence[UserLogLogin]:
        db_user = self.get_by_id(user_id)
        if not db_user:
            raise NotFoundException(detail="Usuario no encontrado")

        query = select(UserLogLogin).where(UserLogLogin.user_id == user_id)
        if is_successful is not None:
            query = query.where(UserLogLogin.is_successful == is_successful)
        query = (
            query.order_by(col(UserLogLogin.created_at).desc())
            .offset(offset)
            .limit(limit)
        )
        return self.session.exec(query).all()

    def count_login_history(
        self,
        user_id: UUID,
        is_successful: bool | None = None,
    ) -> int:
        db_user = self.get_by_id(user_id)
        if not db_user:
            raise NotFoundException(detail="Usuario no encontrado")

        query = select(func.count(col(UserLogLogin.id))).where(
            UserLogLogin.user_id == user_id
        )
        if is_successful is not None:
            query = query.where(UserLogLogin.is_successful == is_successful)
        result = self.session.exec(query).one()
        return int(result or 0)
