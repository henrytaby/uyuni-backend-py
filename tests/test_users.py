from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session


def test_users_crud_as_superuser(client: TestClient, superuser_token_headers: dict):
    # 1. Create a user
    create_payload = {
        "username": "newuser",
        "email": "newuser@example.com",
        "first_name": "New",
        "last_name": "User",
        "password": "strongpassword123",
        "is_active": True,
        "is_superuser": False,
        "is_verified": True,
    }
    response = client.post(
        "/api/core/users/", json=create_payload, headers=superuser_token_headers
    )
    assert response.status_code == 200
    created_data = response.json()
    assert created_data["username"] == "newuser"
    assert created_data["email"] == "newuser@example.com"
    assert "id" in created_data
    user_id = created_data["id"]

    # 2. List users (should include superuser and newuser)
    response = client.get("/api/core/users/", headers=superuser_token_headers)
    assert response.status_code == 200
    users_list = response.json()
    assert len(users_list) >= 2
    assert any(u["username"] == "newuser" for u in users_list)

    # 3. Get user count
    response = client.get("/api/core/users/count", headers=superuser_token_headers)
    assert response.status_code == 200
    assert response.json()["total"] >= 2

    # 4. Get individual user
    response = client.get(f"/api/core/users/{user_id}", headers=superuser_token_headers)
    assert response.status_code == 200
    detail_data = response.json()
    assert detail_data["username"] == "newuser"

    # 5. Update user
    update_payload = {
        "first_name": "UpdatedName",
        "password": "newpassword456",
    }
    response = client.patch(
        f"/api/core/users/{user_id}",
        json=update_payload,
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    updated_data = response.json()
    assert updated_data["first_name"] == "UpdatedName"

    # 6. Delete user
    response = client.delete(
        f"/api/core/users/{user_id}", headers=superuser_token_headers
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}

    # Verify user is deleted
    response = client.get(f"/api/core/users/{user_id}", headers=superuser_token_headers)
    assert response.status_code == 404


def test_create_user_duplicate_username_or_email(
    client: TestClient, superuser_token_headers: dict
):
    # Create first user
    user1_payload = {
        "username": "user1",
        "email": "user1@example.com",
        "password": "password123",
    }
    response = client.post(
        "/api/core/users/", json=user1_payload, headers=superuser_token_headers
    )
    assert response.status_code == 200

    # Try duplicate username
    dup_user_payload = {
        "username": "user1",
        "email": "diff@example.com",
        "password": "password123",
    }
    response = client.post(
        "/api/core/users/", json=dup_user_payload, headers=superuser_token_headers
    )
    assert response.status_code == 400
    assert "nombre de usuario ya está registrado" in response.json()["detail"]

    # Try duplicate email
    dup_email_payload = {
        "username": "diffuser",
        "email": "user1@example.com",
        "password": "password123",
    }
    response = client.post(
        "/api/core/users/", json=dup_email_payload, headers=superuser_token_headers
    )
    assert response.status_code == 400
    assert "correo electrónico ya está registrado" in response.json()["detail"]


def test_users_crud_requires_authentication(client: TestClient):
    response = client.get("/api/core/users/")
    assert response.status_code == 401


def test_user_roles_assignment_and_sync(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    from app.core.manifests import global_manifest_registry

    global_manifest_registry.sync(session)

    # 1. Create user with role_slugs=["admin"]
    create_payload = {
        "username": "roleuser",
        "email": "roleuser@example.com",
        "password": "strongpassword123",
        "role_slugs": ["admin"],
    }
    response = client.post(
        "/api/core/users/", json=create_payload, headers=superuser_token_headers
    )
    assert response.status_code == 200
    data = response.json()
    assert "admin" in data["role_slugs"]
    assert any(r["slug"] == "admin" for r in data["roles"])
    user_id = data["id"]

    # 2. Get user by ID and check roles
    response = client.get(f"/api/core/users/{user_id}", headers=superuser_token_headers)
    assert response.status_code == 200
    user_detail = response.json()
    assert user_detail["role_slugs"] == ["admin"]
    assert len(user_detail["roles"]) == 1
    assert user_detail["roles"][0]["name"] == "Administrador Sistema"

    # 3. Update roles via PATCH: remove admin by providing empty list
    patch_payload = {"role_slugs": []}
    response = client.patch(
        f"/api/core/users/{user_id}",
        json=patch_payload,
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    assert response.json()["role_slugs"] == []
    assert response.json()["roles"] == []

    # 4. Re-assign role via dedicated endpoint POST /{id}/roles/{role_slug}
    response = client.post(
        f"/api/core/users/{user_id}/roles/admin",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    assert "admin" in response.json()["role_slugs"]

    # 5. Remove role via dedicated endpoint DELETE /{id}/roles/{role_slug}
    response = client.delete(
        f"/api/core/users/{user_id}/roles/admin",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    assert response.json()["role_slugs"] == []

    # 6. Try to assign invalid role slug -> 400 Bad Request
    response = client.post(
        f"/api/core/users/{user_id}/roles/non_existent_role",
        headers=superuser_token_headers,
    )
    assert response.status_code == 400
    assert "no existe o está inactivo" in response.json()["detail"]


def test_users_read_as_non_superuser_with_admin_role(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    """El slug RBAC del módulo debe coincidir con el registrado por el manifiesto."""
    from app.core.manifests import global_manifest_registry

    global_manifest_registry.sync(session)

    create_payload = {
        "username": "rbac_admin",
        "email": "rbac_admin@example.com",
        "password": "strongpassword123",
        "role_slugs": ["admin"],
    }
    response = client.post(
        "/api/core/users/", json=create_payload, headers=superuser_token_headers
    )
    assert response.status_code == 200

    login_response = client.post(
        "/api/auth/login",
        data={"username": "rbac_admin", "password": "strongpassword123"},
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = client.get("/api/core/users/", headers=headers)
    assert response.status_code == 200

    response = client.get("/api/core/users/count", headers=headers)
    assert response.status_code == 200


def test_create_user_with_invalid_role_is_atomic(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    """A role validation failure must not leave a partially created user."""
    from sqlmodel import select

    from app.models.user import User

    response = client.post(
        "/api/core/users/",
        json={
            "username": "atomic_create",
            "email": "atomic_create@example.com",
            "password": "strongpassword123",
            "role_slugs": ["ghost_role"],
        },
        headers=superuser_token_headers,
    )

    assert response.status_code == 400
    assert "no existe o está inactivo" in response.json()["detail"]
    assert (
        session.exec(select(User).where(User.username == "atomic_create")).first()
        is None
    )


def test_update_user_with_invalid_role_does_not_partially_apply(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    """A role validation failure must not persist other user field changes."""
    from sqlmodel import select

    from app.models.user import User

    create_response = client.post(
        "/api/core/users/",
        json={
            "username": "atomic_update",
            "email": "atomic_update@example.com",
            "password": "strongpassword123",
            "first_name": "Original",
        },
        headers=superuser_token_headers,
    )
    assert create_response.status_code == 200
    user_id = create_response.json()["id"]

    response = client.patch(
        f"/api/core/users/{user_id}",
        json={"first_name": "Changed", "role_slugs": ["ghost_role"]},
        headers=superuser_token_headers,
    )

    assert response.status_code == 400
    assert "no existe o está inactivo" in response.json()["detail"]

    session.expire_all()
    user = session.exec(select(User).where(User.username == "atomic_update")).first()
    assert user is not None
    assert user.first_name == "Original"

    detail_response = client.get(
        f"/api/core/users/{user_id}", headers=superuser_token_headers
    )
    assert detail_response.status_code == 200
    assert detail_response.json()["role_slugs"] == []


def test_create_user_rolls_back_on_commit_failure(session: Session):
    """If the final commit fails, neither the user nor its roles must persist."""
    from sqlmodel import select

    from app.core.exceptions import BadRequestException
    from app.core.manifests import global_manifest_registry
    from app.models.user import User
    from app.modules.core.users.repository import UserRepository
    from app.modules.core.users.service import UserService

    global_manifest_registry.sync(session)
    service = UserService(session)
    user = User(username="rollback_create", email="rollback_create@example.com")

    with patch.object(
        UserRepository,
        "create",
        side_effect=IntegrityError("stmt", {}, Exception("boom")),
    ):
        with pytest.raises(BadRequestException):
            service.create(user, "strongpassword123", role_slugs=["admin"])

    assert (
        session.exec(select(User).where(User.username == "rollback_create")).first()
        is None
    )


def test_update_user_rolls_back_fields_and_roles_on_commit_failure(session: Session):
    """A failed commit must not leave profile changes or role revocations applied."""
    from sqlmodel import select

    from app.auth.utils import get_password_hash
    from app.core.exceptions import BadRequestException
    from app.core.manifests import global_manifest_registry
    from app.models.role import Role
    from app.models.user import User, UserRole
    from app.modules.core.users.repository import UserRepository
    from app.modules.core.users.service import UserService

    global_manifest_registry.sync(session)

    admin_role = session.exec(select(Role).where(Role.slug == "admin")).first()
    assert admin_role is not None

    user = User(
        username="rollback_update",
        email="rollback_update@example.com",
        password_hash=get_password_hash("strongpassword123"),
        first_name="Original",
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    session.add(UserRole(user_id=user.id, role_id=admin_role.id, is_active=True))
    session.commit()

    service = UserService(session)
    with patch.object(
        UserRepository,
        "update",
        side_effect=IntegrityError("stmt", {}, Exception("boom")),
    ):
        with pytest.raises(BadRequestException):
            service.update(user.id, {"first_name": "Changed", "role_slugs": []})

    session.expire_all()
    db_user = session.get(User, user.id)
    assert db_user is not None
    assert db_user.first_name == "Original"

    db_role = session.exec(select(UserRole).where(UserRole.user_id == user.id)).first()
    assert db_role is not None
    assert db_role.is_active is True


def test_roles_catalog_endpoints(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    from app.core.manifests import global_manifest_registry

    global_manifest_registry.sync(session)

    # 1. Single selector: GET /api/catalogs/roles
    response = client.get("/api/catalogs/roles", headers=superuser_token_headers)
    assert response.status_code == 200
    roles = response.json()
    assert isinstance(roles, list)
    assert any(r["value"] == "admin" for r in roles)

    # 2. Single selector: GET /api/catalogs/core_roles
    response = client.get("/api/catalogs/core_roles", headers=superuser_token_headers)
    assert response.status_code == 200
    core_roles = response.json()
    assert any(r["value"] == "admin" for r in core_roles)

    # 3. Bulk loader: POST /api/catalogs/bulk with "roles"
    bulk_payload = {"roles": {}}
    response = client.post(
        "/api/catalogs/bulk", json=bulk_payload, headers=superuser_token_headers
    )
    assert response.status_code == 200
    bulk_data = response.json()
    assert "roles" in bulk_data
    assert any(r["value"] == "admin" for r in bulk_data["roles"])


def test_user_login_history_endpoints(
    client: TestClient, superuser, superuser_token_headers: dict
):
    import uuid

    # 1. Query login history for superuser (created during token fixture login)
    response = client.get(
        f"/api/core/users/{superuser.id}/logins",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    logs = response.json()
    assert isinstance(logs, list)
    assert len(logs) >= 1
    first_log = logs[0]
    assert "ip_address" in first_log
    assert "host_info" in first_log
    assert first_log["is_successful"] is True
    # Ensure sensitive fields are not exposed
    assert "token" not in first_log

    # 2. Count logins for superuser
    response = client.get(
        f"/api/core/users/{superuser.id}/logins/count",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    assert response.json()["total"] >= 1

    # 3. Filter by is_successful=True
    response = client.get(
        f"/api/core/users/{superuser.id}/logins?is_successful=true",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    assert len(response.json()) >= 1

    # 4. Filter by is_successful=False (should be 0)
    response = client.get(
        f"/api/core/users/{superuser.id}/logins?is_successful=false",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    assert len(response.json()) == 0

    # 5. Non-existent user -> 404 Not Found
    random_id = uuid.uuid4()
    response = client.get(
        f"/api/core/users/{random_id}/logins",
        headers=superuser_token_headers,
    )
    assert response.status_code == 404


def test_user_strict_validation_username_and_email(
    client: TestClient, superuser_token_headers: dict
):
    # 1. Username with spaces (e.g. "henry. taby")
    bad_payload = {
        "username": "henry. taby",
        "email": "henry@example.com",
        "password": "validpassword123",
    }
    response = client.post(
        "/api/core/users/", json=bad_payload, headers=superuser_token_headers
    )
    assert response.status_code == 422
    assert "no puede contener espacios" in str(response.json())

    # 2. Username with consecutive special characters (e.g. "henry..taby")
    bad_payload["username"] = "henry..taby"
    response = client.post(
        "/api/core/users/", json=bad_payload, headers=superuser_token_headers
    )
    assert response.status_code == 422
    assert "consecutivos" in str(response.json())

    # 3. Username starting or ending with dot/dash/underscore
    bad_payload["username"] = ".henry"
    response = client.post(
        "/api/core/users/", json=bad_payload, headers=superuser_token_headers
    )
    assert response.status_code == 422

    # 4. Invalid email format
    bad_email_payload = {
        "username": "validuser",
        "email": "not-an-email",
        "password": "validpassword123",
    }
    response = client.post(
        "/api/core/users/",
        json=bad_email_payload,
        headers=superuser_token_headers,
    )
    assert response.status_code == 422

    # 5. Short password (< 6 characters)
    short_pw_payload = {
        "username": "validuser",
        "email": "valid@example.com",
        "password": "123",
    }
    response = client.post(
        "/api/core/users/", json=short_pw_payload, headers=superuser_token_headers
    )
    assert response.status_code == 422

    # 6. Valid user normalizes username and email to lowercase
    valid_payload = {
        "username": "Henry.Taby",
        "email": "Henry.Taby@Example.Com",
        "password": "strongpassword123",
        "first_name": "  Henry  ",
    }
    response = client.post(
        "/api/core/users/", json=valid_payload, headers=superuser_token_headers
    )
    assert response.status_code == 200
    created = response.json()
    assert created["username"] == "henry.taby"
    assert created["email"] == "henry.taby@example.com"
    assert created["first_name"] == "Henry"
    user_id = created["id"]

    # 7. Updating user with space in username -> 422
    update_res = client.patch(
        f"/api/core/users/{user_id}",
        json={"username": "invalid username"},
        headers=superuser_token_headers,
    )
    assert update_res.status_code == 422

    # 8. Updating user with invalid email -> 422
    update_res = client.patch(
        f"/api/core/users/{user_id}",
        json={"email": "bademail"},
        headers=superuser_token_headers,
    )
    assert update_res.status_code == 422


def test_user_profile_fields_crud_and_search(
    client: TestClient, superuser_token_headers: dict
):
    # 1. Create user with full profile fields
    profile_payload = {
        "username": "streamer_dan",
        "email": "dan@empresa.com",
        "password": "danpassword123",
        "first_name": "Daniel",
        "last_name": "Rojas",
        "phone": "+591 70123456",
        "avatar_url": "https://pub-cdn.empresa.com/avatars/dan.webp",
        "country": "BO",
        "city": "Cochabamba",
        "address": "Av. América 123",
        "notes": "Streamer titular turno noche TikTok Live",
        "timezone": "America/La_Paz",
    }
    response = client.post(
        "/api/core/users/", json=profile_payload, headers=superuser_token_headers
    )
    assert response.status_code == 200
    user_data = response.json()
    assert user_data["username"] == "streamer_dan"
    assert user_data["phone"] == "+591 70123456"
    assert user_data["avatar_url"] == "https://pub-cdn.empresa.com/avatars/dan.webp"
    assert user_data["city"] == "Cochabamba"
    assert user_data["country"] == "BO"
    assert user_data["address"] == "Av. América 123"
    assert user_data["notes"] == "Streamer titular turno noche TikTok Live"
    assert user_data["timezone"] == "America/La_Paz"
    user_id = user_data["id"]

    # 2. Update profile fields
    patch_payload = {
        "phone": "+591 77998811",
        "city": "Santa Cruz",
        "address": "Equipetrol Calle 4",
    }
    response = client.patch(
        f"/api/core/users/{user_id}",
        json=patch_payload,
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["phone"] == "+591 77998811"
    assert updated["city"] == "Santa Cruz"
    assert updated["address"] == "Equipetrol Calle 4"
    assert updated["notes"] == "Streamer titular turno noche TikTok Live"

    # 3. Global search by phone
    response = client.get(
        "/api/core/users/?search=77998811", headers=superuser_token_headers
    )
    assert response.status_code == 200
    search_results = response.json()
    assert any(u["id"] == user_id for u in search_results)

    # 4. Global search by city
    response = client.get(
        "/api/core/users/?search=Santa Cruz", headers=superuser_token_headers
    )
    assert response.status_code == 200
    search_results = response.json()
    assert any(u["id"] == user_id for u in search_results)


def test_users_unified_filters(
    client: TestClient, superuser_token_headers: dict
) -> None:
    """Verifica filtros declarativos is_active, is_superuser, country y city."""
    res_create = client.post(
        "/api/core/users/",
        json={
            "username": "inactive_cbba",
            "email": "inactive_cbba@example.com",
            "password": "password123",
            "country": "BO",
            "city": "Cochabamba",
            "is_active": False,
            "is_superuser": False,
        },
        headers=superuser_token_headers,
    )
    assert res_create.status_code == 200
    inactive_id = res_create.json()["id"]

    # Filtrar por is_active=false y city parcial
    res_list = client.get(
        "/api/core/users/",
        params={"is_active": "false", "is_superuser": "false", "city": "cocha"},
        headers=superuser_token_headers,
    )
    res_count = client.get(
        "/api/core/users/count",
        params={"is_active": "false", "is_superuser": "false", "city": "cocha"},
        headers=superuser_token_headers,
    )
    assert res_list.status_code == 200
    assert res_count.status_code == 200
    assert [u["id"] for u in res_list.json()] == [inactive_id]
    assert res_count.json()["total"] == 1

    # Filtrar por is_superuser=true
    res_super = client.get(
        "/api/core/users/",
        params={"is_superuser": "true"},
        headers=superuser_token_headers,
    )
    assert res_super.status_code == 200
    assert len(res_super.json()) >= 1
    assert all(u["is_superuser"] is True for u in res_super.json())
