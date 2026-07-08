from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dishka.integrations.fastapi import setup_dishka
from fastapi import FastAPI

from artifex.ioc.container import create_container
from artifex.api.router import api_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await app.state.dishka_container.close()


def create_app() -> FastAPI:
    app = FastAPI(
        title="ARTIFEX API",
        lifespan=lifespan,
    )

    container = create_container()
    setup_dishka(
        container=container,
        app=app,
    )

    app.include_router(api_router)
    return app

app = create_app()