from unittest.mock import MagicMock, patch

from sqlmodel import Session

from app.modules.commerce.product_masters.models import ProductMaster
from app.modules.commerce.product_masters.service import ProductMasterService


def test_import_external_images_service(session: Session):
    master = ProductMaster(
        item_number=9999,
        name="Producto Test Import",
        official_price=100.0,
        minimum_price=80.0,
    )
    session.add(master)
    session.commit()
    session.refresh(master)

    service = ProductMasterService(session)

    mock_resp = MagicMock()
    mock_resp.read.return_value = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 50
    mock_resp.headers = {"Content-Type": "image/jpeg"}
    mock_resp.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_resp):
        with patch(
            "app.modules.commerce.product_masters.service.cloudinary_service.upload_image"
        ) as mock_upload:
            mock_upload.return_value = {
                "url": "https://res.cloudinary.com/test/image/upload/v1/prod.jpg",
                "public_id": "test_prod_1",
                "format": "jpg",
                "bytes": 58,
                "width": 800,
                "height": 800,
            }

            created = service.import_external_images(
                master_id=master.id,
                image_urls=["https://example.com/photo1.jpg"],
                image_type="CATALOG",
                set_first_as_cover=True,
            )

            assert len(created) == 1
            assert created[0].product_master_id == master.id
            assert created[0].is_cover is True
            assert master.cover_image_url == created[0].url
