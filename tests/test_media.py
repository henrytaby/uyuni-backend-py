from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.auth.utils import get_password_hash
from app.models.user import User
from tests.conftest import get_authorization_headers


@pytest.fixture(name="auth_user")
def auth_user_fixture(session: Session) -> User:
    user = User(
        username="media_tester",
        email="media@example.com",
        password_hash=get_password_hash("Secret123*"),
        is_active=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture(name="auth_headers")
def auth_headers_fixture(client: TestClient, auth_user: User) -> dict:
    return get_authorization_headers(client, auth_user.username, "Secret123*")


def test_media_upload_requires_auth(client: TestClient):
    """Uploading media without authentication must return 401."""
    files = {"file": ("test.png", b"fake image bytes", "image/png")}
    res = client.post("/api/core/media/upload", files=files)
    assert res.status_code == 401


def test_media_upload_rejects_invalid_mime_type(client: TestClient, auth_headers: dict):
    """Uploading non-image files (e.g. PDF or plain text) must return 400."""
    files = {"file": ("doc.pdf", b"%PDF-1.4...", "application/pdf")}
    res = client.post("/api/core/media/upload", files=files, headers=auth_headers)
    assert res.status_code == 400
    assert "no permitido" in res.json()["detail"].lower()


def test_media_upload_success_mocked(client: TestClient, auth_headers: dict):
    """Uploading a valid image calls Cloudinary and returns formatted payload."""
    mock_upload_response = {
        "secure_url": "https://res.cloudinary.com/novalabs-bo/image/upload/v12345/uyuni/avatars/sample.webp",
        "public_id": "uyuni/avatars/sample",
        "format": "webp",
        "bytes": 45000,
        "width": 500,
        "height": 500,
    }

    with (
        patch(
            "app.core.storage.cloudinary_service.cloudinary_service.is_configured",
            return_value=True,
        ),
        patch("cloudinary.uploader.upload", return_value=mock_upload_response),
    ):
        files = {"file": ("avatar.png", b"\x89PNG\r\n\x1a\nfakebytes", "image/png")}
        res = client.post(
            "/api/core/media/upload?folder=avatars",
            files=files,
            headers=auth_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert (
            data["url"]
            == "https://res.cloudinary.com/novalabs-bo/image/upload/v12345/uyuni/avatars/sample.webp"
        )
        assert data["public_id"] == "uyuni/avatars/sample"
        assert data["format"] == "webp"
        assert data["width"] == 500
        assert data["height"] == 500


def test_media_upload_fails_when_not_configured(client: TestClient, auth_headers: dict):
    """When Cloudinary credentials are missing, API returns a clear 400 error."""
    with patch(
        "app.core.storage.cloudinary_service.cloudinary_service.is_configured",
        return_value=False,
    ):
        files = {"file": ("avatar.png", b"\x89PNG\r\n\x1a\nfakebytes", "image/png")}
        res = client.post(
            "/api/core/media/upload?folder=avatars",
            files=files,
            headers=auth_headers,
        )
        assert res.status_code == 400
        assert "no está configurado" in res.json()["detail"].lower()


def test_extract_public_id_from_url():
    """Verify regex correctly parses public_ids from Cloudinary URLs."""
    from app.core.storage.cloudinary_service import cloudinary_service

    url1 = "https://res.cloudinary.com/novalabs-bo/image/upload/v1794440964/uyuni/avatars/file_xyrq22.png"
    assert (
        cloudinary_service.extract_public_id_from_url(url1)
        == "uyuni/avatars/file_xyrq22"
    )

    url2 = "https://res.cloudinary.com/novalabs-bo/image/upload/uyuni/products/sku_100.webp"
    assert (
        cloudinary_service.extract_public_id_from_url(url2) == "uyuni/products/sku_100"
    )

    url3 = "https://images.unsplash.com/photo-1534528741775-53994a69daeb"
    assert cloudinary_service.extract_public_id_from_url(url3) is None
    assert cloudinary_service.extract_public_id_from_url(None) is None


def test_delete_image_by_url():
    """Verify delete_image_by_url calls destroy with extracted public_id."""
    from app.core.storage.cloudinary_service import cloudinary_service

    url = "https://res.cloudinary.com/novalabs-bo/image/upload/v123/uyuni/avatars/old_pic.png"

    with (
        patch.object(cloudinary_service, "is_configured", return_value=True),
        patch(
            "cloudinary.uploader.destroy", return_value={"result": "ok"}
        ) as mock_destroy,
    ):
        success = cloudinary_service.delete_image_by_url(url)
        assert success is True
        mock_destroy.assert_called_once_with("uyuni/avatars/old_pic")


def test_profile_update_deletes_old_avatar_on_replacement(
    client: TestClient, auth_user: User, auth_headers: dict, session: Session
):
    """
    When a user updates their avatar_url, the previous Cloudinary avatar is deleted.
    """
    from app.core.storage.cloudinary_service import cloudinary_service

    auth_user.avatar_url = "https://res.cloudinary.com/novalabs-bo/image/upload/v1/uyuni/avatars/old_avatar.png"
    session.add(auth_user)
    session.commit()
    session.refresh(auth_user)

    new_avatar = "https://res.cloudinary.com/novalabs-bo/image/upload/v2/uyuni/avatars/new_avatar.png"

    with patch.object(
        cloudinary_service, "delete_image_by_url", return_value=True
    ) as mock_delete:
        res = client.patch(
            "/api/auth/me",
            json={"avatar_url": new_avatar},
            headers=auth_headers,
        )
        assert res.status_code == 200
        assert res.json()["avatar_url"] == new_avatar
        mock_delete.assert_called_once_with(
            "https://res.cloudinary.com/novalabs-bo/image/upload/v1/uyuni/avatars/old_avatar.png"
        )


def test_delete_avatar_me_endpoint(
    client: TestClient, auth_user: User, auth_headers: dict, session: Session
):
    """
    DELETE /api/auth/me/avatar removes image from Cloudinary and clears avatar_url.
    """
    from app.core.storage.cloudinary_service import cloudinary_service

    auth_user.avatar_url = "https://res.cloudinary.com/novalabs-bo/image/upload/v99/uyuni/avatars/to_delete.png"
    session.add(auth_user)
    session.commit()
    session.refresh(auth_user)

    with patch.object(
        cloudinary_service, "delete_image_by_url", return_value=True
    ) as mock_delete:
        res = client.delete("/api/auth/me/avatar", headers=auth_headers)
        assert res.status_code == 200
        assert res.json()["avatar_url"] is None
        mock_delete.assert_called_once_with(
            "https://res.cloudinary.com/novalabs-bo/image/upload/v99/uyuni/avatars/to_delete.png"
        )

    # Verify persisted in database
    get_res = client.get("/api/auth/me", headers=auth_headers)
    assert get_res.status_code == 200
    assert get_res.json()["avatar_url"] is None


def test_patch_avatar_null_or_empty_cleans_cloudinary(
    client: TestClient, auth_user: User, auth_headers: dict, session: Session
):
    """PATCH /api/auth/me with avatar_url=null or empty cleans previous image."""
    from app.core.storage.cloudinary_service import cloudinary_service

    auth_user.avatar_url = "https://res.cloudinary.com/novalabs-bo/image/upload/v10/uyuni/avatars/avatar_10.png"
    session.add(auth_user)
    session.commit()
    session.refresh(auth_user)

    with patch.object(
        cloudinary_service, "delete_image_by_url", return_value=True
    ) as mock_delete:
        res = client.patch(
            "/api/auth/me",
            json={"avatar_url": None},
            headers=auth_headers,
        )
        assert res.status_code == 200
        assert res.json()["avatar_url"] is None
        mock_delete.assert_called_once_with(
            "https://res.cloudinary.com/novalabs-bo/image/upload/v10/uyuni/avatars/avatar_10.png"
        )


def test_pending_asset_deletions_requires_superuser(
    client: TestClient, auth_headers: dict
):
    """Los endpoints de administración de la cola requieren superusuario (403 si no)."""
    assert client.get("/api/core/media/pending-deletions").status_code == 401
    res_forbidden = client.get(
        "/api/core/media/pending-deletions", headers=auth_headers
    )
    assert res_forbidden.status_code == 403
    assert (
        client.post(
            "/api/core/media/pending-deletions/process", headers=auth_headers
        ).status_code
        == 403
    )


def test_pending_asset_deletions_admin_flow(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    """Listado, filtros, procesamiento manual, reintento puntual y descarte."""
    import uuid

    from sqlmodel import select

    from app.core.storage.asset_deletion import MAX_ATTEMPTS
    from app.models.pending_asset_deletion import PendingAssetDeletion

    row_ok = PendingAssetDeletion(
        public_id="uyuni/products/1/catalog/ok",
        reason="product_master_deleted",
        attempts=1,
    )
    row_abandoned = PendingAssetDeletion(
        public_id="uyuni/products/2/real/stuck",
        reason="product_deleted",
        attempts=MAX_ATTEMPTS,
        last_error="Cloudinary timeout",
    )
    row_discard = PendingAssetDeletion(
        public_id="uyuni/products/3/real/manual",
        reason="product_image_deleted",
        attempts=2,
    )
    session.add_all([row_ok, row_abandoned, row_discard])
    session.commit()
    session.refresh(row_ok)
    session.refresh(row_abandoned)
    session.refresh(row_discard)

    # 1. Listado completo + métricas
    res_list = client.get(
        "/api/core/media/pending-deletions", headers=superuser_token_headers
    )
    assert res_list.status_code == 200
    payload = res_list.json()
    assert payload["total"] == 3
    assert payload["pending_count"] == 2
    assert payload["abandoned_count"] == 1

    # 2. Filtro por abandonadas y búsqueda
    res_abandoned = client.get(
        "/api/core/media/pending-deletions?abandoned=true&search=stuck",
        headers=superuser_token_headers,
    )
    assert res_abandoned.status_code == 200
    abandoned_data = res_abandoned.json()
    assert abandoned_data["total"] == 1
    assert abandoned_data["items"][0]["public_id"] == "uyuni/products/2/real/stuck"
    assert abandoned_data["items"][0]["is_abandoned"] is True

    # 3. Descartar manualmente una fila sin llamar a Cloudinary
    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image"
    ) as mock_del:
        res_del = client.delete(
            f"/api/core/media/pending-deletions/{row_discard.id}",
            headers=superuser_token_headers,
        )
        assert res_del.status_code == 200
        mock_del.assert_not_called()

    # 4. Procesar pendientes (sin incluir abandonadas)
    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=True,
    ) as mock_del:
        res_proc = client.post(
            "/api/core/media/pending-deletions/process",
            headers=superuser_token_headers,
        )
        assert res_proc.status_code == 200
        proc_data = res_proc.json()
        assert proc_data["processed_deleted"] == 1
        assert proc_data["remaining_pending"] == 0
        assert proc_data["remaining_abandoned"] == 1
        mock_del.assert_called_once_with("uyuni/products/1/catalog/ok")

    # 5. Reintentar fila abandonada: si falla suma intento, si acierta se elimina
    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=False,
    ):
        res_retry_fail = client.post(
            f"/api/core/media/pending-deletions/{row_abandoned.id}/retry",
            headers=superuser_token_headers,
        )
        assert res_retry_fail.status_code == 200
        retry_fail_data = res_retry_fail.json()
        assert retry_fail_data["deleted"] is False
        assert retry_fail_data["item"]["attempts"] == MAX_ATTEMPTS + 1

    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=True,
    ):
        res_retry_ok = client.post(
            f"/api/core/media/pending-deletions/{row_abandoned.id}/retry",
            headers=superuser_token_headers,
        )
        assert res_retry_ok.status_code == 200
        assert res_retry_ok.json()["deleted"] is True
        assert res_retry_ok.json()["item"] is None

    assert session.exec(select(PendingAssetDeletion)).all() == []

    # 6. 404 para IDs inexistentes
    missing_id = uuid.uuid4()
    assert (
        client.post(
            f"/api/core/media/pending-deletions/{missing_id}/retry",
            headers=superuser_token_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/core/media/pending-deletions/{missing_id}",
            headers=superuser_token_headers,
        ).status_code
        == 404
    )


def test_gallery_image_deletes_trigger_background_cloudinary_cleanup(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    """Borrar fotos de galería (individual o masivo) drena Cloudinary en background."""
    from sqlmodel import select

    from app.models.pending_asset_deletion import PendingAssetDeletion
    from app.modules.commerce.product_masters.models import ProductImage, ProductMaster
    from app.modules.commerce.products.models import Product

    master = ProductMaster(
        item_number=7701,
        name="Producto Galería Background",
        official_price=50.0,
        minimum_price=30.0,
        published_price=40.0,
    )
    session.add(master)
    session.commit()
    session.refresh(master)

    product = Product(
        master_product_id=master.id,
        published_price=40.0,
        minimum_price=30.0,
    )
    session.add(product)
    session.commit()
    session.refresh(product)

    m_img1 = ProductImage(
        product_master_id=master.id,
        url="https://res.cloudinary.com/test/image/upload/v1/uyuni/7701/c1.webp",
        public_id="uyuni/7701/catalog/c1",
        image_type="CATALOG",
        is_cover=True,
    )
    m_img2 = ProductImage(
        product_master_id=master.id,
        url="https://res.cloudinary.com/test/image/upload/v1/uyuni/7701/m1.webp",
        public_id="uyuni/7701/marketing/m1",
        image_type="MARKETING",
    )
    p_img1 = ProductImage(
        product_master_id=master.id,
        product_id=product.id,
        url="https://res.cloudinary.com/test/image/upload/v1/uyuni/7701/r1.webp",
        public_id="uyuni/7701/real/r1",
        image_type="REAL",
    )
    p_img2 = ProductImage(
        product_master_id=master.id,
        product_id=product.id,
        url="https://res.cloudinary.com/test/image/upload/v1/uyuni/7701/r2.webp",
        public_id="uyuni/7701/real/r2",
        image_type="REAL",
    )
    session.add_all([m_img1, m_img2, p_img1, p_img2])
    session.commit()
    for img in (m_img1, m_img2, p_img1, p_img2):
        session.refresh(img)

    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=True,
    ) as mock_del:
        res_m_single = client.delete(
            f"/api/commerce/product-masters/{master.id}/images/{m_img1.id}",
            headers=superuser_token_headers,
        )
        assert res_m_single.status_code == 200

        res_p_single = client.delete(
            f"/api/commerce/products/{product.id}/images/{p_img1.id}",
            headers=superuser_token_headers,
        )
        assert res_p_single.status_code == 200

        res_m_bulk = client.post(
            f"/api/commerce/product-masters/{master.id}/images/bulk-delete",
            json={"image_ids": [str(m_img2.id)]},
            headers=superuser_token_headers,
        )
        assert res_m_bulk.status_code == 200

        res_p_bulk = client.post(
            f"/api/commerce/products/{product.id}/images/bulk-delete",
            json={"image_ids": [str(p_img2.id)]},
            headers=superuser_token_headers,
        )
        assert res_p_bulk.status_code == 200

        deleted_ids = {call.args[0] for call in mock_del.call_args_list}
        assert deleted_ids == {
            "uyuni/7701/catalog/c1",
            "uyuni/7701/marketing/m1",
            "uyuni/7701/real/r1",
            "uyuni/7701/real/r2",
        }
        assert session.exec(select(PendingAssetDeletion)).all() == []


def test_user_deletion_only_processes_own_public_ids_leaving_others_for_admin_purge(
    client: TestClient, session: Session, superuser_token_headers: dict
):
    """Cada request borra solo sus public_ids; los rezagados quedan para admin."""
    from sqlmodel import select

    from app.models.pending_asset_deletion import PendingAssetDeletion
    from app.modules.commerce.product_masters.models import ProductImage, ProductMaster

    # Fila rezagada de otro borrado previo que falló por red
    preexisting = PendingAssetDeletion(
        public_id="uyuni/old/network_failed",
        reason="product_deleted",
        attempts=1,
        last_error="Timeout previo",
    )
    master = ProductMaster(
        item_number=7702,
        name="Producto Aislado",
        official_price=50.0,
        minimum_price=30.0,
        published_price=40.0,
    )
    session.add_all([preexisting, master])
    session.commit()
    session.refresh(master)

    own_img = ProductImage(
        product_master_id=master.id,
        url="https://res.cloudinary.com/test/image/upload/v1/uyuni/7702/c1.webp",
        public_id="uyuni/7702/catalog/c1",
        image_type="CATALOG",
    )
    session.add(own_img)
    session.commit()
    session.refresh(own_img)

    # 1. Usuario borra su imagen: solo se invoca Cloudinary para su public_id
    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=True,
    ) as mock_del:
        res = client.delete(
            f"/api/commerce/product-masters/{master.id}/images/{own_img.id}",
            headers=superuser_token_headers,
        )
        assert res.status_code == 200
        mock_del.assert_called_once_with("uyuni/7702/catalog/c1")

    remaining = session.exec(select(PendingAssetDeletion)).all()
    assert len(remaining) == 1
    assert remaining[0].public_id == "uyuni/old/network_failed"

    # 2. Administrador purga la cola restante
    with patch(
        "app.core.storage.asset_deletion.cloudinary_service.delete_image",
        return_value=True,
    ) as mock_del:
        res_purge = client.post(
            "/api/core/media/pending-deletions/process",
            headers=superuser_token_headers,
        )
        assert res_purge.status_code == 200
        assert res_purge.json()["processed_deleted"] == 1
        mock_del.assert_called_once_with("uyuni/old/network_failed")

    assert session.exec(select(PendingAssetDeletion)).all() == []
