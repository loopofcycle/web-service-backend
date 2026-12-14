import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import ProjectRequest, Response
from app.api.serializers import project_public_dict
from app.core.config import settings
from app.core.security import require_service_auth
from app.db.engine import get_session
from app.db.models import File, Project, UserProject

router = APIRouter(prefix=f"{settings.API_V1_STR}/projects", tags=["projects"])


@router.post("/add", summary="add project", response_model=Response)
async def add_project(
    request_info: ProjectRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="name is required")

    project = Project(
        id=uuid.uuid4(),
        name=request_info.name,
        company=request_info.company,
        address=request_info.address,
    )
    session.add(project)
    await session.commit()
    await session.refresh(project)
    return Response(message='project added to db', data=project_public_dict(project)).as_dict()


@router.get("/list", summary="list projects")
async def list_projects(
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    projects_query = await session.execute(select(Project))
    projects = projects_query.scalars().all()
    files_query = await session.execute(select(File))
    files = files_query.scalars().all()

    files_by_project: dict = {}
    for item in files:
        files_by_project.setdefault(item.project_id, []).append(item)

    return [project_public_dict(project, files_by_project.get(project.id, [])) for project in projects]


@router.get("/get", summary="get project", response_model=Response)
async def get_project(
    project_id: str,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    project_query = await session.execute(select(Project).where(Project.id == project_id))
    project = project_query.scalars().first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="project not found")

    files_query = await session.execute(select(File).where(File.project_id == project.id))
    files = files_query.scalars().all()
    return Response(message='project data', data=project_public_dict(project, files)).as_dict()


@router.post("/update", summary="update project", response_model=Response)
async def update_project(
    request_info: ProjectRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")

    project_query = await session.execute(select(Project).where(Project.id == request_info.id))
    project = project_query.scalars().first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="project not found")

    payload = request_info.model_dump(exclude_unset=True)
    payload.pop('id', None)
    for field_name, value in payload.items():
        if hasattr(project, field_name):
            setattr(project, field_name, value)

    await session.commit()
    await session.refresh(project)
    return Response(message='project updated', data=project_public_dict(project)).as_dict()


@router.post("/delete", summary="delete project", response_model=Response)
async def delete_project(
    request_info: ProjectRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")

    project_query = await session.execute(select(Project).where(Project.id == request_info.id))
    project = project_query.scalars().first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="project not found")

    await session.execute(delete(UserProject).where(UserProject.project_id == project.id))
    await session.delete(project)
    await session.commit()
    return Response(message='project deleted', data={'id': str(project.id)}).as_dict()
