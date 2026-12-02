from typing import Literal

from fastapi import APIRouter

from app.dependencies.database import DatabaseManagerDep
from app.exceptions import DatabaseUnavailableError
from app.schemas.common import ApiResponse, ResponseModel

router = APIRouter(tags=["health"])


class HealthData(ResponseModel):
    status: Literal["ok"]


@router.get("/health")
def health_check() -> ApiResponse[HealthData]:
    return ApiResponse(data=HealthData(status="ok"))


@router.get("/health/ready")
def readiness_check(manager: DatabaseManagerDep) -> ApiResponse[HealthData]:
    if not manager.ping():
        raise DatabaseUnavailableError
    return ApiResponse(data=HealthData(status="ok"))
