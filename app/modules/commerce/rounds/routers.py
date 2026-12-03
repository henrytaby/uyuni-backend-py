from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.auth.permissions import PermissionAction, PermissionChecker
from app.auth.schemas import UserModulePermission
from app.core.db import SessionDep
from app.core.exceptions import NotFoundException
from app.modules.commerce.constants import CommerceModuleSlug
from app.modules.commerce.rounds.models import InvestmentRound
from app.modules.commerce.rounds.schemas import (
    InvestmentRoundCreate,
    InvestmentRoundFilterParams,
    InvestmentRoundListQuery,
    InvestmentRoundMetricsRead,
    InvestmentRoundRead,
    InvestmentRoundUpdate,
)
from app.modules.commerce.rounds.service import InvestmentRoundService

router = APIRouter(prefix="/rounds", tags=["Commerce - Investment Rounds"])


@router.post("/", response_model=InvestmentRoundRead)
def create_round(
    session: SessionDep,
    data: InvestmentRoundCreate,
    _: UserModulePermission = Depends(
        PermissionChecker(
            module_slug=CommerceModuleSlug.GENERAL,
            required_permission=PermissionAction.CREATE,
        )
    ),
):
    service = InvestmentRoundService(session)
    return service.create(InvestmentRound(**data.model_dump()))


@router.get("/", response_model=list[InvestmentRoundRead])
def get_rounds(
    session: SessionDep,
    query: Annotated[InvestmentRoundListQuery, Query()],
    _: UserModulePermission = Depends(
        PermissionChecker(
            module_slug=CommerceModuleSlug.GENERAL,
            required_permission=PermissionAction.READ,
        )
    ),
):
    service = InvestmentRoundService(session)
    return service.get_all(
        offset=query.offset,
        limit=query.limit,
        sort_by=query.sort_by,
        sort_order=query.sort_order,
        search=query.search,
        filters=query,
    )


@router.get("/count")
def count_rounds(
    session: SessionDep,
    query: Annotated[InvestmentRoundFilterParams, Query()],
    _: UserModulePermission = Depends(
        PermissionChecker(
            module_slug=CommerceModuleSlug.GENERAL,
            required_permission=PermissionAction.READ,
        )
    ),
):
    service = InvestmentRoundService(session)
    return {"total": service.count(search=query.search, filters=query)}


@router.get("/{id}", response_model=InvestmentRoundRead)
def get_round(
    id: UUID,
    session: SessionDep,
    _: UserModulePermission = Depends(
        PermissionChecker(
            module_slug=CommerceModuleSlug.GENERAL,
            required_permission=PermissionAction.READ,
        )
    ),
):
    service = InvestmentRoundService(session)
    round_obj = service.get_by_id(id)
    if not round_obj:
        raise NotFoundException(detail="Ronda de inversión no encontrada")
    return round_obj


@router.put("/{id}", response_model=InvestmentRoundRead)
def update_round(
    id: UUID,
    data: InvestmentRoundUpdate,
    session: SessionDep,
    _: UserModulePermission = Depends(
        PermissionChecker(
            module_slug=CommerceModuleSlug.GENERAL,
            required_permission=PermissionAction.UPDATE,
        )
    ),
):
    service = InvestmentRoundService(session)
    round_obj = service.update(id, data.model_dump(exclude_unset=True))
    if not round_obj:
        raise NotFoundException(detail="Ronda de inversión no encontrada")
    return round_obj


@router.delete("/{id}")
def delete_round(
    id: UUID,
    session: SessionDep,
    _: UserModulePermission = Depends(
        PermissionChecker(
            module_slug=CommerceModuleSlug.GENERAL,
            required_permission=PermissionAction.DELETE,
        )
    ),
):
    service = InvestmentRoundService(session)
    if not service.delete(id):
        raise NotFoundException(detail="Ronda de inversión no encontrada")
    return {"message": "Ronda de inversión eliminada correctamente"}


@router.get("/{id}/metrics", response_model=InvestmentRoundMetricsRead)
def get_round_metrics(
    id: UUID,
    session: SessionDep,
    _: UserModulePermission = Depends(
        PermissionChecker(
            module_slug=CommerceModuleSlug.GENERAL,
            required_permission=PermissionAction.READ,
        )
    ),
):
    service = InvestmentRoundService(session)
    metrics = service.get_round_metrics(id)
    if not metrics:
        raise NotFoundException(detail="Ronda de inversión no encontrada")
    return metrics


@router.post("/{id}/recalculate", response_model=InvestmentRoundRead)
def recalculate_round(
    id: UUID,
    session: SessionDep,
    _: UserModulePermission = Depends(
        PermissionChecker(
            module_slug=CommerceModuleSlug.GENERAL,
            required_permission=PermissionAction.UPDATE,
        )
    ),
):
    service = InvestmentRoundService(session)
    round_obj = service.recalculate_round(id)
    if not round_obj:
        raise NotFoundException(detail="Ronda de inversión no encontrada")
    return round_obj
