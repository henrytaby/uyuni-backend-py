from sqlmodel import Session

from app.core.filters import FilterOp
from app.core.repository import BaseRepository
from app.modules.commerce.storage_locations.models import StorageLocation


class StorageLocationRepository(BaseRepository[StorageLocation]):
    searchable_fields = ["code", "name", "label", "description"]
    filter_fields = {
        "is_active": FilterOp.EQ,
    }

    def __init__(self, session: Session):
        super().__init__(session, StorageLocation)
