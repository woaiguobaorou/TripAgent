from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.poi import router as poi_router
from app.api.routes.trip import router as trip_router
from app.core.config import get_settings
from app.core.exceptions import TripAgentError
from app.core.startup import run_startup_checks


@asynccontextmanager
async def lifespan(_: FastAPI):
    await run_startup_checks()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(TripAgentError)
    async def trip_agent_exception_handler(_: Request, exc: TripAgentError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": exc.message,
                "code": exc.code.value,
                "details": exc.details,
            },
        )

    app.include_router(trip_router)
    app.include_router(poi_router)
    return app


app = create_app()
