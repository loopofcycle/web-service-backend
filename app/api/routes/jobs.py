from typing import Optional
from pathlib import Path
import os
import time

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import apply_redis_password, settings
from app.core.security import require_service_auth
from app.db.engine import get_session, async_session_factory
from app.db.models import FamilyFile
from app.api.routes.db_utils import sync_families_from_storage
from app.api.routes.family_files import process_group_of_files
from app.api.schemas import Response, FamilyFileStatus, FamilyWriteRequest
from service.file_utils import FileUtils
from service.revit_job import requested_family_ids, should_queue_family_for_read


router = APIRouter(prefix=f"{settings.API_V1_STR}/jobs", tags=["jobs"])


@router.post("/periodic", summary="sync family catalog with storage", description="Scans .rfa files on disk and syncs the DB: new files become pending rows, size changes mark synchronized/failed families as updated, files gone from disk become missing, and a missing family that reappears (same path or unique title) is restored as pending.", response_model=Response)
async def periodic(_auth: None = Depends(require_service_auth)):
    data = await run_storage_scan()
    return Response(
        message=(
            f'synced storage: {data["added"]} new, {data["updated"]} updated, '
            f'{data["restored"]} restored, {data["missing"]} missing, '
            f'{data["skipped"]} unchanged, '
            f'{data.get("backups_removed", 0)} backups removed'
        ),
        data=data,
    ).as_dict()


async def run_storage_scan() -> dict:
    FileUtils.clean_revit_backups(settings.SERVER_STORAGE_PATH)
    FileUtils.clean_revit_backups(settings.MOUNTED_STORAGE_PATH)
    async with async_session_factory() as session:
        return await sync_families_from_storage(session)


@router.post("/read_from_storage", summary="read family data in Revit 2022", description="Opens pending family files via revit-family-parameters-management and writes category, types, and parameters to db. Optional body ids limits the run to those families.", response_model=Response)
async def read_from_storage(
    request_info: Optional[FamilyWriteRequest] = Body(default=None),
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    statuses = (
        FamilyFileStatus.PENDING.value,
        FamilyFileStatus.UPDATED.value,
        FamilyFileStatus.FAILED.value,
        FamilyFileStatus.IN_PROGRESS.value,
        'new',
    )
    requested_ids = requested_family_ids(request_info)
    filters = [
        or_(
            FamilyFile.status.in_(statuses),
            and_(
                FamilyFile.category_id.is_(None),
                FamilyFile.status == FamilyFileStatus.SYNCHRONIZED.value,
            ),
        )
    ]
    if requested_ids:
        for family_id in requested_ids:
            file_query = await session.execute(select(FamilyFile).where(FamilyFile.id == family_id))
            if not file_query.scalars().first():
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"family id={family_id} not found",
                )
        filters.append(FamilyFile.id.in_(requested_ids))

    files_query = await session.execute(select(FamilyFile).where(*filters))
    families = [
        family for family in files_query.scalars().all()
        if should_queue_family_for_read(family)
    ]
    response = await process_group_of_files(
        id_list=[str(family.id) for family in families],
        mode='read',
        session=session,
    )

    return Response(
        message=f'transmitted {len(families)} read tasks to worker',
        data=response,
    ).as_dict()


@router.post("/write_to_storage", summary="write db parameter values into Revit families", response_model=Response)
async def write_to_storage(
    request_info: Optional[FamilyWriteRequest] = Body(default=None),
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    ids = []
    if request_info:
        if request_info.id:
            ids.append(request_info.id)
        if request_info.ids:
            ids.extend(request_info.ids)
    ids = list(dict.fromkeys(ids))
    if not ids:
        files_query = await session.execute(
            select(FamilyFile).where(
                FamilyFile.status.in_(
                    (
                        FamilyFileStatus.SYNCHRONIZED.value,
                        FamilyFileStatus.UPDATED.value,
                    )
                )
            )
        )
        ids = [str(family.id) for family in files_query.scalars().all()]
    if not ids:
        return Response(message='no families to write', data={'count': 0}).as_dict()

    response = await process_group_of_files(id_list=ids, mode='add,write', session=session)
    return Response(
        message=f'transmitted {len(ids)} write tasks to worker',
        data=response,
    ).as_dict()


def _broker_urls() -> list[str]:
    urls = []
    for url in (
        os.getenv('CELERY_BROKER_URL'),
        os.getenv('REDIS_URL'),
        settings.CELERY_BROKER_URL,
        settings.REDIS_URL,
        settings.BROKER_URL,
    ):
        if not url:
            continue
        authenticated = apply_redis_password(url)
        if authenticated not in urls:
            urls.append(authenticated)
    return urls


def _queue_names() -> list[str]:
    names = ['celery']
    names.extend(settings.CELERY_QUEUES or [])
    names.extend(['worker_1', 'worker_2', 'worker_3'])
    unique = []
    for name in names:
        if name and name not in unique:
            unique.append(str(name))
    return unique


def _read_queue(url: str) -> dict:
    import redis

    client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=2)
    queues = {}
    pending = 0
    try:
        for name in _queue_names():
            length = int(client.llen(name) or 0)
            queues[name] = length
            pending += length
        unacked = int(client.hlen('unacked') or 0)
        locks = 0
        for _key in client.scan_iter(match='lock:*', count=200):
            locks += 1
    finally:
        client.close()
    return {
        'pending': pending,
        'in_progress': unacked,
        'locks': locks,
        'queues': queues,
    }


@router.get("/queue", summary="pending Celery/Redis task counts", response_model=Response)
async def queue_status(_auth: None = Depends(require_service_auth)):
    import redis

    last_error = None
    for url in _broker_urls():
        try:
            data = _read_queue(url)
            return Response(
                message=f"{data['pending']} tasks waiting, {data['in_progress']} in progress",
                data=data,
            ).as_dict()
        except redis.RedisError as exc:
            last_error = exc
    return Response(
        message='could not read Redis queue',
        data={
            'pending': 0,
            'in_progress': 0,
            'locks': 0,
            'queues': {},
            'error': str(last_error) if last_error else 'no broker url',
        },
    ).as_dict()


def parse_worker_number(worker_id: str) -> int:
    text = (worker_id or '').strip().lower()
    if text in {'1', '2', '3'}:
        return int(text)
    for number in (1, 2, 3):
        if text in {f'worker_{number}', f'worker_{number}@host'}:
            return number
    raise ValueError(f'unknown worker {worker_id}')


def worker_control_dir() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / 'scripts' / 'run_worker_1.ps1').is_file():
            return parent / 'scripts' / '.control'
    return here.parents[3] / 'scripts' / '.control'


def request_worker_restart(number: int) -> Path:
    folder = worker_control_dir()
    folder.mkdir(parents=True, exist_ok=True)
    flag = folder / f'restart_{number}'
    flag.write_text(str(time.time()), encoding='utf-8')
    return flag


@router.post("/workers/{worker_id}/restart", summary="restart one interactive desktop worker", response_model=Response)
async def restart_worker(worker_id: str, _auth: None = Depends(require_service_auth)):
    try:
        number = parse_worker_number(worker_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    flag = request_worker_restart(number)
    name = f'worker_{number}@host'
    return Response(
        message=f'restart requested for {name}',
        data={'worker': name, 'flag': str(flag)},
    ).as_dict()


