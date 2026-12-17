from sqlmodel import Field

from app.models.base_model import BaseModel
from app.models.mixins import AuditMixin, TenantScopedMixin


class Task(BaseModel, AuditMixin, TenantScopedMixin, table=True):
    """
    Task model that represents a task in the database.
    """

    __tablename__ = "task"

    title: str = Field(default=None, description="The title of the task")
    description: str | None = Field(
        default=None, description="The description of the task"
    )
    completed: bool = Field(
        default=False, description="The completion status of the task"
    )
