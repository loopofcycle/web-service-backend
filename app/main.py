import logging
import typer
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from pytz import utc


from fastapi.responses import FileResponse
from pathlib import Path

from app.api.main import api_router
from app.core.config import settings
from app.db.engine import create_missing_tables

_ADMIN_PAGE = Path(__file__).resolve().parent / "admin" / "index.html"

scheduler = AsyncIOScheduler(timezone=utc)


@scheduler.scheduled_job(trigger='interval', max_instances=1, minutes=60)
async def periodic_job():
    from app.api.routes.jobs import run_storage_scan

    try:
        data = await run_storage_scan()
        logging.info('%s: storage sync: %s', __name__, data)
    except Exception:
        logging.exception('%s: storage scan failed', __name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_missing_tables()
    yield


@asynccontextmanager
async def lifespan_with_scheduler(app: FastAPI):
    await create_missing_tables()
    scheduler.start()
    yield
    scheduler.shutdown()


description = """
this API provide high level management of .rfa files. 🚀

## Upload .rfa files, manage shared parameters

You can:

* **browse available .rfa files** .
* **read, write and sync parameters with db** .

"""
_docs_enabled = settings.DEV_MODE
app = FastAPI(
    title='Enhanced BIM API',
    description=description,
    summary="FastAPI based backend",
    version="0.0.1",
    contact={
        "name": "Igor Eliseev",
        "email": "loopofcycle@gmail.com",
    },
    license_info={
        "name": "Apache 2.0",
        "url": "https://www.apache.org/licenses/LICENSE-2.0.html",
    },
    lifespan=lifespan_with_scheduler,
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)
app.include_router(api_router)


@app.get("/admin", include_in_schema=False)
async def admin_panel():
    return FileResponse(_ADMIN_PAGE, media_type="text/html; charset=utf-8")


_cors_origins = settings.cors_origin_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "HEAD", "OPTIONS"],
    allow_headers=["Accept", "Authorization", "Content-Type", "X-API-Key"],
)

cli = typer.Typer()


@cli.command()
def db_init_models():
    print("Done")


if __name__ == "__main__":
    cli()
