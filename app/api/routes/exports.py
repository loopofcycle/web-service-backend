import os

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from celery.app import Celery

from app.api.routes.files import _get_file_or_404
from app.api.schemas import IfcExportRequest, Response, ViewerFileStatus
from app.api.serializers import file_public_dict
from app.core.config import apply_redis_password, settings
from app.core.security import require_service_auth
from app.db.engine import get_session

router = APIRouter(prefix=f"{settings.API_V1_STR}/exports", tags=["exports"])


def _celery_app() -> Celery:
    broker_url = apply_redis_password(
        os.getenv("CELERY_BROKER_URL")
        or settings.CELERY_BROKER_URL
        or settings.BROKER_URL
    )
    return Celery(settings.CELERY_WORKER_NAME, broker=broker_url)


@router.post("/rvt-to-ifc", summary="start RVT to IFC export", response_model=Response)
async def start_rvt_to_ifc(
    request_info: IfcExportRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    item = await _get_file_or_404(session, request_info.file_id)
    if not item.source_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="source_path is required to start IFC export",
        )

    item.status = ViewerFileStatus.IN_PROGRESS.value
    await session.commit()
    await session.refresh(item)

    celery_app = _celery_app()
    result = celery_app.send_task("export_ifc", args=[str(item.id)])
    payload = file_public_dict(item)
    payload['task_id'] = result.id
    return Response(message='ifc export task transmitted to worker', data=payload).as_dict()


@router.get("/status", summary="ifc export status", response_model=Response)
async def export_status(
    file_id: str,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    item = await _get_file_or_404(session, file_id)
    return Response(message='export status', data=file_public_dict(item)).as_dict()
