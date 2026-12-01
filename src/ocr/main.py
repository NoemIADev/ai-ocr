import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from ocr.api.demand_routes import router as demand_router
from ocr.api.ocr_routes import router as ocr_router
from ocr.database import check_database_connection, close_database_connection
from ocr.logging_config import configure_logging

configure_logging()
logger = logging.getLogger("ocr.main")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await check_database_connection()
    logger.info("Database connection established")
    try:
        yield
    finally:
        await close_database_connection()
        logger.info("Database connection closed")


app = FastAPI(title="AI OCR", lifespan=lifespan)

app.include_router(ocr_router)
app.include_router(demand_router)


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"status": "error", "code": exc.status_code, "data": exc.detail},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled exception: %s %s",
        request.method,
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={"status": "error", "code": 500, "data": "Internal server error"},
    )
