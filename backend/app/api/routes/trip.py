from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends

from app.api.dependencies import get_trip_workflow, get_user_id
from app.graph.builder import TripPlanningWorkflow
from app.models.requests import TripRequest
from app.models.responses import TripPlanResponse


router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/api/trip/plan", response_model=TripPlanResponse)
async def plan_trip(
    request: TripRequest,
    workflow: TripPlanningWorkflow = Depends(get_trip_workflow),
    user_id: str = Depends(get_user_id),
) -> TripPlanResponse:
    trace_id = str(uuid.uuid4())
    return await workflow.run(request=request, user_id=user_id, trace_id=trace_id)
