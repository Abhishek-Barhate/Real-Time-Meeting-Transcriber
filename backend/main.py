import logging

from fastapi import FastAPI

from .config import get_settings
from .db import init_db
from .websocket import router as websocket_router


def configure_logging() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )


configure_logging()
logger = logging.getLogger(__name__)

app = FastAPI(title=get_settings().app_name)
app.include_router(websocket_router)


@app.on_event("startup")
def startup() -> None:
    try:
        init_db()
        logger.info("Backend started")
    except Exception as e:
        logger.error("Failed to initialize database: %s", e)
        logger.info("Backend started without database")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
