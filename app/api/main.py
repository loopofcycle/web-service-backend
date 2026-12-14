from fastapi import APIRouter

from app.api.routes import (
    categories,
    db_utils,
    exports,
    family_files,
    files,
    jobs,
    projects,
    users,
    worker_logs,
)

api_router = APIRouter()
api_router.include_router(db_utils.router)
api_router.include_router(jobs.router)
api_router.include_router(family_files.router)
api_router.include_router(categories.router)
api_router.include_router(projects.router)
api_router.include_router(files.router)
api_router.include_router(users.router)
api_router.include_router(exports.router)
api_router.include_router(worker_logs.router)
