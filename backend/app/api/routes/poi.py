from __future__ import annotations

from fastapi import APIRouter, Query

from app.models.responses import PoiPhotoData, PoiPhotoResponse


router = APIRouter()


@router.get("/api/poi/photo", response_model=PoiPhotoResponse)
async def get_poi_photo(name: str = Query(..., min_length=1)) -> PoiPhotoResponse:
    _ = name
    return PoiPhotoResponse(success=False, data=PoiPhotoData(photo_url=None))
