import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.api.demand_routes import router as demand_router
from app.api.ocr_routes import router as ocr_router
from app.logging_config import configure_logging

configure_logging()
logger = logging.getLogger("app.main")

# TODO: ajouter un cycle de vie FastAPI pour vérifier au démarrage la connexion
# à la base de données, l'accès à S3 et la disponibilité de Bedrock.
app = FastAPI(
    title="Document AI API",
    version="1.0.0",
    description="API d'analyse et d'extraction de données de documents.",
)

app.include_router(ocr_router)
app.include_router(demand_router)


@app.get("/v1/health", tags=["health"])
async def health() -> dict[str, str]:
    # TODO: compléter ce contrôle avec l'état de la base, de S3 et du moteur OCR.
    return {"status": "ok"}


@app.exception_handler(HTTPException)
async def http_exception_handler(
    _request: Request,
    exc: HTTPException,
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "status": "error",
            "code": exc.status_code,
            "data": exc.detail,
        },
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.error(
        "Unhandled exception: %s %s",
        request.method,
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={
            "status": "error",
            "code": 500,
            "data": "Internal server error",
        },
    )
