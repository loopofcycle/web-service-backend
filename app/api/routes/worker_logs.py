import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import Response, WorkerLogRequest
from app.api.serializers import worker_log_public_dict
from app.core.config import settings
from app.core.security import require_service_auth
from app.db.engine import get_session
from app.db.models import WorkerLog

router = APIRouter(prefix=f"{settings.API_V1_STR}/worker-logs", tags=["worker-logs"])

_ALLOWED_LEVELS = {'debug', 'info', 'warning', 'error'}
_MAX_LIMIT = 500


@router.post("", summary="store a worker activity log", response_model=Response)
@router.post("/", summary="store a worker activity log", response_model=Response, include_in_schema=False)
async def add_worker_log(
    request_info: WorkerLogRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    message = (request_info.message or '').strip()
    if not message:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="message is required")

    level = (request_info.level or 'info').strip().lower()
    if level not in _ALLOWED_LEVELS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="level must be debug, info, warning, or error")

    item = WorkerLog(
        id=uuid.uuid4(),
        worker_name=request_info.worker_name,
        task_name=request_info.task_name,
        task_id=request_info.task_id,
        target_id=request_info.target_id,
        level=level,
        event=request_info.event,
        message=message[:2048],
        details=request_info.details,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return Response(message='worker log stored', data=worker_log_public_dict(item)).as_dict()


@router.get("", summary="list recent worker activity logs")
@router.get("/", summary="list recent worker activity logs", include_in_schema=False)
async def list_worker_logs(
    limit: int = Query(default=100, ge=1, le=_MAX_LIMIT),
    level: Optional[str] = None,
    target_id: Optional[str] = None,
    worker_name: Optional[str] = None,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    query = select(WorkerLog).order_by(WorkerLog.created_at.desc()).limit(limit)
    if level:
        query = query.where(WorkerLog.level == level.strip().lower())
    if target_id:
        query = query.where(WorkerLog.target_id == target_id)
    if worker_name:
        query = query.where(WorkerLog.worker_name == worker_name.strip())

    rows = (await session.execute(query)).scalars().all()
    return [worker_log_public_dict(item) for item in rows]
