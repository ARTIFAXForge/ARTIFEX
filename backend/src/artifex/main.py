from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(
        title="ARTIFEX Backend",
        version="0.1.0",
        description="Backend API service for ARTIFEX.",
    )

    @app.get("/health", tags=["system"])
    def health_check() -> dict[str, str]:
        return {"status": "ok", "service": "artifex-backend"}

    return app


app = create_app()
