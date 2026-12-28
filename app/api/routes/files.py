import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import FileResponse

from app.api.schemas import FileRequest, Response, ViewerFileStatus
from app.api.serializers import file_public_dict, is_admin
from app.core.config import settings
from app.core.security import (
    OptionalUser,
    require_service_auth,
    resolve_under_storage,
    service_token_matches,
)
from app.db.engine import get_session
from app.db.models import File, Project, UserProject

router = APIRouter(prefix=f"{settings.API_V1_STR}/files", tags=["files"])


async def _get_file_or_404(session: AsyncSession, file_id: str) -> File:
    try:
        parsed_id = uuid.UUID(str(file_id))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found") from exc
    file_query = await session.execute(select(File).where(File.id == parsed_id))
    item = file_query.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")
    return item


@router.post("/add", summary="add viewer file", response_model=Response)
async def add_file(
    request_info: FileRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="title is required")
    if not request_info.project_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="project_id is required")

    project_query = await session.execute(select(Project).where(Project.id == request_info.project_id))
    project = project_query.scalars().first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="project not found")

    item = File(
        id=uuid.uuid4(),
        title=request_info.title,
        size=request_info.size or 0,
        url=request_info.url,
        author=request_info.author,
        status=request_info.status or ViewerFileStatus.PENDING.value,
        source_path=request_info.source_path,
        project_id=project.id,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return Response(message='file added to db', data=file_public_dict(item)).as_dict()


@router.get("/list", summary="list viewer files")
async def list_files(
    project_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    query = select(File)
    if project_id:
        query = query.where(File.project_id == project_id)
    files_query = await session.execute(query)
    return [file_public_dict(item) for item in files_query.scalars().all()]


@router.get("/get", summary="get viewer file (service)", response_model=Response)
async def get_file(
    file_id: str,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    item = await _get_file_or_404(session, file_id)
    return Response(message='file data', data=file_public_dict(item)).as_dict()


@router.post("/update", summary="update viewer file", response_model=Response)
async def update_file(
    request_info: FileRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")

    item = await _get_file_or_404(session, request_info.id)
    payload = request_info.model_dump(exclude_unset=True)
    payload.pop('id', None)

    if 'project_id' in payload and payload['project_id'] is not None:
        project_query = await session.execute(select(Project).where(Project.id == payload['project_id']))
        project = project_query.scalars().first()
        if not project:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="project not found")
        item.project_id = project.id
        payload.pop('project_id')

    for field_name, value in payload.items():
        if hasattr(item, field_name):
            setattr(item, field_name, value)

    await session.commit()
    await session.refresh(item)
    return Response(message='file updated', data=file_public_dict(item)).as_dict()


@router.post("/delete", summary="delete viewer file", response_model=Response)
async def delete_file(
    request_info: FileRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")

    item = await _get_file_or_404(session, request_info.id)
    await session.delete(item)
    await session.commit()
    return Response(message='file deleted', data={'id': str(item.id)}).as_dict()


async def _user_can_access_project(session: AsyncSession, user, project_id) -> bool:
    if is_admin(user):
        return True
    link_query = await session.execute(
        select(UserProject).where(
            UserProject.user_id == user.id,
            UserProject.project_id == project_id,
        )
    )
    return link_query.scalars().first() is not None


@router.get("/download", summary="download IFC file")
async def download_file(
    file_id: str,
    current_user: OptionalUser,
    session: AsyncSession = Depends(get_session),
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
):
    service_ok = service_token_matches(authorization, x_api_key)
    if not service_ok and current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="login session required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    item = await _get_file_or_404(session, file_id)
    if not service_ok and not await _user_can_access_project(session, current_user, item.project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")
    if not item.url:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")

    file_path = resolve_under_storage(item.url, settings.MOUNTED_IFC_STORAGE_PATH)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")

    filename = item.title if item.title.lower().endswith('.ifc') else f'{item.title}.ifc'
    return FileResponse(
        path=str(file_path),
        media_type='application/octet-stream',
        filename=filename,
    )
