import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response as CookieResponse, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.schemas import Response, UserRequest
from app.api.serializers import ADMIN_ROLE, is_admin, project_public_dict, user_public_dict
from app.core.config import settings
from app.core.security import (
    CurrentUser,
    clear_session_cookie,
    create_user_session,
    extract_user_session_token,
    hash_password,
    require_service_auth,
    revoke_user_session,
    set_session_cookie,
    verify_password,
)
from app.db.engine import create_missing_tables, get_session
from app.db.models import Project, User, UserProject, UserSession

router = APIRouter(prefix=f"{settings.API_V1_STR}/users", tags=["users"])

_ALLOWED_ROLES = {ADMIN_ROLE, 'member'}


async def ensure_admin_user(session: AsyncSession) -> User:
    try:
        return await _load_or_create_admin(session)
    except ProgrammingError:
        await session.rollback()
        await create_missing_tables()
        return await _load_or_create_admin(session)


async def _load_or_create_admin(session: AsyncSession) -> User:
    email = (settings.ADMIN_USER or 'admin').strip() or 'admin'
    user_query = await session.execute(select(User).where(User.email == email))
    user = user_query.scalars().first()
    if user:
        if user.role != ADMIN_ROLE:
            user.role = ADMIN_ROLE
            await session.commit()
            await session.refresh(user)
        return user

    user = User(
        id=uuid.uuid4(),
        email=email,
        name='admin',
        role=ADMIN_ROLE,
        hashed_password=hash_password(settings.ADMIN_PASSWORD) if settings.ADMIN_PASSWORD else None,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _get_user_or_404(session: AsyncSession, user_id: str) -> User:
    user_query = await session.execute(select(User).where(User.id == user_id))
    user = user_query.scalars().first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="user not found")
    return user


async def _all_project_ids(session: AsyncSession) -> list:
    projects_query = await session.execute(select(Project.id))
    return list(projects_query.scalars().all())


async def _project_ids_for_user(session: AsyncSession, user: User) -> list:
    if is_admin(user):
        return await _all_project_ids(session)
    links_query = await session.execute(select(UserProject).where(UserProject.user_id == user.id))
    return [link.project_id for link in links_query.scalars().all()]


async def _projects_for_user(session: AsyncSession, user: User) -> list[Project]:
    if is_admin(user):
        projects_query = await session.execute(
            select(Project).options(selectinload(Project.files))
        )
        return list(projects_query.scalars().all())

    user_query = await session.execute(
        select(User)
        .where(User.id == user.id)
        .options(selectinload(User.projects).selectinload(Project.files))
    )
    loaded = user_query.scalars().first()
    return list(loaded.projects) if loaded else []


async def _sync_user_projects(session: AsyncSession, user_id, project_ids: list[str]) -> None:
    unique_ids = list(dict.fromkeys(project_ids))
    if unique_ids:
        projects_query = await session.execute(select(Project).where(Project.id.in_(unique_ids)))
        found = {str(project.id) for project in projects_query.scalars().all()}
        missing = [pid for pid in unique_ids if pid not in found]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"projects not found: {', '.join(missing)}",
            )

    await session.execute(delete(UserProject).where(UserProject.user_id == user_id))
    for project_id in unique_ids:
        session.add(UserProject(id=uuid.uuid4(), user_id=user_id, project_id=project_id))


@router.post("/add", summary="add user", response_model=Response)
async def add_user(
    request_info: UserRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="email is required")
    if not request_info.name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="name is required")

    role = request_info.role or 'member'
    if role not in _ALLOWED_ROLES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="role must be admin or member")

    user = User(
        id=uuid.uuid4(),
        email=request_info.email,
        name=request_info.name,
        hashed_password=hash_password(request_info.password) if request_info.password else None,
        role=role,
    )
    session.add(user)
    await session.flush()

    if request_info.project_ids and role != ADMIN_ROLE:
        await _sync_user_projects(session, user.id, request_info.project_ids)

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email already exists") from exc

    await session.refresh(user)
    project_ids = await _project_ids_for_user(session, user)
    return Response(message='user added to db', data=user_public_dict(user, project_ids)).as_dict()


@router.get("/list", summary="list users")
async def list_users(
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    users_query = await session.execute(select(User))
    users = users_query.scalars().all()
    links_query = await session.execute(select(UserProject))
    project_ids_by_user: dict = {}
    for link in links_query.scalars().all():
        project_ids_by_user.setdefault(link.user_id, []).append(link.project_id)

    all_project_ids = await _all_project_ids(session)
    return [
        user_public_dict(
            user,
            all_project_ids if is_admin(user) else project_ids_by_user.get(user.id, []),
        )
        for user in users
    ]


@router.get("/get", summary="get user", response_model=Response)
async def get_user(
    user_id: str,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    user = await _get_user_or_404(session, user_id)
    project_ids = await _project_ids_for_user(session, user)
    return Response(message='user data', data=user_public_dict(user, project_ids)).as_dict()


@router.post("/update", summary="update user", response_model=Response)
async def update_user(
    request_info: UserRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")

    user = await _get_user_or_404(session, request_info.id)
    payload = request_info.model_dump(exclude_unset=True)
    payload.pop('id', None)
    project_ids = payload.pop('project_ids', None)
    password = payload.pop('password', None)

    if password:
        user.hashed_password = hash_password(password)

    if 'role' in payload and payload['role'] is not None and payload['role'] not in _ALLOWED_ROLES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="role must be admin or member")

    for field_name, value in payload.items():
        if hasattr(user, field_name):
            setattr(user, field_name, value)

    if project_ids is not None and not is_admin(user):
        await _sync_user_projects(session, user.id, project_ids)

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email already exists") from exc

    await session.refresh(user)
    linked_ids = await _project_ids_for_user(session, user)
    return Response(message='user updated', data=user_public_dict(user, linked_ids)).as_dict()


@router.post("/delete", summary="delete user", response_model=Response)
async def delete_user(
    request_info: UserRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")

    user = await _get_user_or_404(session, request_info.id)
    await session.execute(delete(UserProject).where(UserProject.user_id == user.id))
    await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    await session.delete(user)
    await session.commit()
    return Response(message='user deleted', data={'id': str(user.id)}).as_dict()


@router.post("/assign_projects", summary="replace user project membership", response_model=Response)
async def assign_projects(
    request_info: UserRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")
    if request_info.project_ids is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="project_ids is required")

    user = await _get_user_or_404(session, request_info.id)
    if is_admin(user):
        project_ids = await _project_ids_for_user(session, user)
        return Response(
            message='admin already has access to all projects',
            data=user_public_dict(user, project_ids),
        ).as_dict()

    await _sync_user_projects(session, user.id, request_info.project_ids)
    await session.commit()
    project_ids = await _project_ids_for_user(session, user)
    return Response(message='user projects updated', data=user_public_dict(user, project_ids)).as_dict()


@router.post("/login", summary="log in a user")
async def login(
    request_info: UserRequest,
    request: Request,
    response: CookieResponse,
    session: AsyncSession = Depends(get_session),
):
    email = (request_info.email or '').strip()
    password = request_info.password or ''
    if not email or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="email and password are required",
        )

    try:
        user_query = await session.execute(select(User).where(User.email == email))
        user = user_query.scalars().first()
    except ProgrammingError:
        await session.rollback()
        await create_missing_tables()
        user_query = await session.execute(select(User).where(User.email == email))
        user = user_query.scalars().first()

    if not user or not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid email or password",
        )

    projects = await _projects_for_user(session, user)
    session_token = await create_user_session(session, user)
    set_session_cookie(response, request, session_token)
    return {
        'user': user_public_dict(user, [project.id for project in projects]),
        'projects': [project_public_dict(project, project.files) for project in projects],
        'session_token': session_token,
    }


@router.post("/logout", summary="end the current login session")
async def logout(
    request: Request,
    response: CookieResponse,
    session: AsyncSession = Depends(get_session),
):
    token = extract_user_session_token(
        request.headers.get("authorization"),
        request.cookies.get(settings.SESSION_COOKIE_NAME),
    )
    await revoke_user_session(session, token)
    clear_session_cookie(response, request)
    return {'message': 'logged out'}


@router.get("/workspace", summary="projects and files for the current session")
async def get_workspace(
    current_user: CurrentUser,
    session: AsyncSession = Depends(get_session),
):
    projects = await _projects_for_user(session, current_user)
    return {
        'user': user_public_dict(current_user, [project.id for project in projects]),
        'projects': [project_public_dict(project, project.files) for project in projects],
    }
