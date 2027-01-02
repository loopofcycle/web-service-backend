import os
import uuid
from typing import Optional, List, Dict

from fastapi import APIRouter, Depends, Header, HTTPException, status
from starlette.responses import FileResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import apply_redis_password, settings
from app.core.security import (
    OptionalUser,
    resolve_under_storage,
    require_service_auth,
    service_token_matches,
)
from app.db.engine import get_session
from app.db.models import Category, FamilyFile, FamilyType, SpecParamSet
from app.api.schemas import Response, FamilyFileRequest, FamilyFileStatus, FamilyRenameRequest, FamilyWriteRequest
from celery.app import Celery
from celery import group
from service.family_paths import (
    normalize_family_title,
    rename_existing_files,
    rfa_relative_with_title,
)
from service.family_write import family_saved_by_later_revit, write_mode_uses_batch
from service.revit_job import split_family_batches

router = APIRouter(prefix=f"{settings.API_V1_STR}/families", tags=["families"])

PUBLIC_FAMILY_NAME_PREFIX = "ADSK"


def family_requires_login(title: str | None) -> bool:
    return not (title or "").startswith(PUBLIC_FAMILY_NAME_PREFIX)


def parse_family_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="id must be a UUID",
        ) from exc


@router.post("/add", summary="add family to db", description="service utils", response_model=Response)
async def add_family(
    request_info: FamilyFileRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="title is required")
    if not request_info.path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="path is required")

    try:
        title = normalize_family_title(request_info.title)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    family_file = FamilyFile(
        id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        title=title,
        path=request_info.path,
        status=request_info.status or FamilyFileStatus.PENDING.value,
        size=request_info.size or 0,
        revit_version=request_info.revit_version or '2022',
        family_version=request_info.family_version or '1.0.0',
    )
    session.add(family_file)
    await session.commit()

    return Response(message='family added to db', data=family_file.as_dict()).as_dict()


@router.get("/list", summary="read family from db", description="service utils")
async def get_families(session: AsyncSession = Depends(get_session)):
    files_query = await session.execute(select(FamilyFile))
    families = files_query.scalars().all()
    # result = [f.as_dict() for f in families]

    categories_query = await session.execute(select(Category))
    categories = categories_query.scalars().all()
    category_by_id = {c.id: c.label for c in categories}
    category_by_id[None] = 'common'

    base = settings.PUBLIC_API_BASE_URL.rstrip('/')
    data = []
    for f in families:
        data.append({
            'id': f.id,
            'title': f.title,
            'name': f.title,
            'category': category_by_id.get(f.category_id, 'common'),
            'file_name': f.title + '.rfa',
            'path': f.path,
            'file_link': f'{base}{settings.API_V1_STR}/families/download?file_id={f.id}',
            'image_link': f'{base}{settings.API_V1_STR}/families/preview_pic?file_id={f.id}',
            'revit_version': f.revit_version,
            'family_version': f.family_version,
            'requires_login': family_requires_login(f.title),
        })
    return data


@router.get("/get", summary="get family details (service)", description="worker/plugin", response_model=Response)
async def get_family(
    file_id: Optional[str] = None,
    path: Optional[str] = None,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not file_id and not path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="provide at least one argument")

    family_file = None
    if file_id:
        file_query = await session.execute(
            select(FamilyFile).where(FamilyFile.id == parse_family_id(file_id))
        )
        family_file = file_query.scalars().first()
    elif path:
        file_query = await session.execute(select(FamilyFile).where(FamilyFile.path == path))
        family_file = file_query.scalars().first()

    if not family_file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="file not found")

    type_query = await session.execute(select(FamilyType)
                                        .where(FamilyType.file_id == family_file.id))
    family_types = type_query.scalars().all()

    types_data = {}
    for f_type in family_types:
        spec_params_query = await session.execute(
            select(SpecParamSet).where(SpecParamSet.type_id == f_type.id)
        )
        spec_params = spec_params_query.scalars().first()

        sp_dict = {}
        if spec_params is not None:
            for c in spec_params.__table__.columns:
                sp_dict[c.name] = getattr(spec_params, c.key)

        types_data[f_type.name] = {
            "name": f_type.name,
            "parameters": sp_dict
        }

    result = family_file.as_dict()
    result['types_data'] = types_data

    return Response(message='family data', data=result).as_dict()


@router.get("/preview_pic", summary="download family preview picture", description="service utils")
@router.get("/preview_pic/", include_in_schema=False)
async def download_preview(file_id: str, session: AsyncSession = Depends(get_session)):
    file_query = await session.execute(select(FamilyFile).where(FamilyFile.id == file_id))
    family_file = file_query.scalars().first()
    if not family_file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="file not found")
    
    picture_rel = family_file.path.replace('.rfa', '.jpg').replace('.RFA', '.jpg')
    picture_path = resolve_under_storage(picture_rel)
    if not picture_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="file not found")

    return FileResponse(
        path=str(picture_path),
        media_type='image/jpeg',
        filename=family_file.title + '.jpg',
        content_disposition_type='inline',
    )


@router.get("/download", summary="download family file", description="service utils")
async def download_family(
    file_id: str,
    current_user: OptionalUser,
    session: AsyncSession = Depends(get_session),
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    file_query = await session.execute(select(FamilyFile).where(FamilyFile.id == file_id))
    family_file = file_query.scalars().first()
    if not family_file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="file not found")

    if family_requires_login(family_file.title):
        service_ok = service_token_matches(authorization, x_api_key)
        if not service_ok and current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="registration required to download this family",
            )

    file_path = resolve_under_storage(family_file.path)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="file not found")

    return FileResponse(path=str(file_path),
                        media_type='application/octet-stream',
                        filename=family_file.title + '.rfa')

@router.post("/update", summary="update family info in db", description="for service", response_model=Response)
async def update_family(
    request_info: FamilyFileRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not request_info.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")

    file_query = await session.execute(
        select(FamilyFile).where(FamilyFile.id == parse_family_id(request_info.id))
    )
    family_file = file_query.scalars().first()
    if not family_file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="file not found")

    payload = request_info.model_dump(exclude_unset=True)
    payload.pop('id', None)
    category_name = payload.pop('category', None)

    if category_name is not None:
        category_query = await session.execute(
            select(Category).where(Category.name == category_name)
        )
        category = category_query.scalars().first()
        if not category:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"category '{category_name}' not found",
            )
        family_file.category_id = category.id

    for field_name, value in payload.items():
        if hasattr(family_file, field_name):
            setattr(family_file, field_name, value)

    await session.commit()
    await session.refresh(family_file)
    return Response(message='file updated', data=family_file.as_dict()).as_dict()


_SPEC_SKIP_COLUMNS = {'id', 'type_id', 'created_at', 'updated_at'}


def _spec_column_key(name: str) -> str | None:
    for column in SpecParamSet.__table__.columns:
        if column.name in _SPEC_SKIP_COLUMNS or column.key in _SPEC_SKIP_COLUMNS:
            continue
        if name in (column.name, column.key):
            return column.key
    return None


async def _upsert_type_parameters(
    session: AsyncSession,
    family_file: FamilyFile,
    type_name: str,
    parameters: dict,
) -> None:
    type_query = await session.execute(
        select(FamilyType).where(
            FamilyType.name == type_name,
            FamilyType.file_id == family_file.id,
        )
    )
    family_type = type_query.scalars().first()
    if not family_type:
        family_type = FamilyType(
            id=uuid.uuid4(),
            name=type_name,
            file_id=family_file.id,
        )
        session.add(family_type)
        await session.flush()

    await session.execute(delete(SpecParamSet).where(SpecParamSet.type_id == family_type.id))
    spec_params_set = SpecParamSet(id=uuid.uuid4(), type_id=family_type.id)
    for raw_name, raw_value in (parameters or {}).items():
        key = _spec_column_key(str(raw_name))
        if not key:
            continue
        column = SpecParamSet.__table__.columns[key]
        if raw_value is None or raw_value == '':
            setattr(spec_params_set, key, None)
            continue
        if str(column.type) == 'INTEGER':
            setattr(spec_params_set, key, int(float(raw_value)))
        else:
            setattr(spec_params_set, key, str(raw_value))
    session.add(spec_params_set)


@router.post("/write", summary="save parameter values and write them into the .rfa", response_model=Response)
async def write_family(
    request_info: FamilyWriteRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    family_id = request_info.id
    if not family_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="id is required")

    file_query = await session.execute(select(FamilyFile).where(FamilyFile.id == family_id))
    family_file = file_query.scalars().first()
    if not family_file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")

    if request_info.types:
        for type_name, parameters in request_info.types.items():
            await _upsert_type_parameters(session, family_file, type_name, parameters or {})
        await session.commit()

    queued = await process_group_of_files(
        id_list=[str(family_file.id)],
        mode='add,write',
        session=session,
    )
    return Response(
        message='write task transmitted to worker',
        data={'id': str(family_file.id), 'queue': queued},
    ).as_dict()


async def rename_family_record(session: AsyncSession, family_file: FamilyFile, new_title: str) -> dict:
    try:
        new_title = normalize_family_title(new_title)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    old_title = family_file.title
    old_relative = family_file.path.replace('\\', '/')
    new_relative = rfa_relative_with_title(old_relative, new_title)
    if new_relative != old_relative:
        clash_query = await session.execute(
            select(FamilyFile).where(
                FamilyFile.path == new_relative,
                FamilyFile.id != family_file.id,
            )
        )
        if clash_query.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f'family already exists at {new_relative}',
            )

    storage_root = settings.MOUNTED_STORAGE_PATH
    source = resolve_under_storage(old_relative, storage_root)
    if not source.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="family file not found on disk")

    try:
        renamed = rename_existing_files(storage_root, old_relative, new_title)
    except FileExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f'target file already exists: {exc}',
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f'could not rename files: {exc}',
        ) from exc

    family_file.title = new_title
    family_file.path = new_relative
    new_abs = resolve_under_storage(new_relative, storage_root)
    if new_abs.is_file():
        family_file.size = new_abs.stat().st_size
    await session.commit()
    await session.refresh(family_file)
    payload = family_file.as_dict()
    payload['renamed'] = renamed
    payload['from_title'] = old_title
    return payload


@router.post("/rename", summary="rename family in db and on disk, including jpg/txt/ifc sidecars", response_model=Response)
async def rename_family(
    request_info: FamilyRenameRequest,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    file_query = await session.execute(select(FamilyFile).where(FamilyFile.id == request_info.id))
    family_file = file_query.scalars().first()
    if not family_file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file not found")
    payload = await rename_family_record(session, family_file, request_info.title)
    return Response(message='family renamed', data=payload).as_dict()


@router.post("/normalize", summary="apply title normalization to all families", response_model=Response)
async def normalize_family_titles(
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    from app.api.routes.db_utils import delete_revit_backup_families, is_family_revit_backup

    backups_removed = await delete_revit_backup_families(session)
    files_query = await session.execute(select(FamilyFile.id, FamilyFile.title).order_by(FamilyFile.title))
    snapshots = [(row.id, row.title) for row in files_query.all()]
    changed = []
    skipped = 0
    errors = []
    for family_id, old_title in snapshots:
        family_file = await session.get(FamilyFile, family_id)
        if family_file is None:
            errors.append({'id': str(family_id), 'title': old_title, 'detail': 'file not found'})
            continue
        if is_family_revit_backup(family_file):
            skipped += 1
            continue
        try:
            new_title = normalize_family_title(old_title)
        except ValueError as exc:
            errors.append({'id': str(family_id), 'title': old_title, 'detail': str(exc)})
            continue
        if new_title == old_title:
            skipped += 1
            continue
        try:
            payload = await rename_family_record(session, family_file, new_title)
            changed.append({
                'id': str(family_id),
                'from': old_title,
                'to': new_title,
                'files': payload.get('renamed') or [],
            })
        except HTTPException as exc:
            await session.rollback()
            errors.append({
                'id': str(family_id),
                'title': old_title,
                'detail': exc.detail,
            })
    return Response(
        message=(
            f'normalized {len(changed)} titles, skipped {skipped}, '
            f'errors {len(errors)}, backups removed {len(backups_removed)}'
        ),
        data={
            'changed': len(changed),
            'skipped': skipped,
            'errors': errors,
            'items': changed,
            'backups_removed': backups_removed,
        },
    ).as_dict()


@router.post("/batch_io", summary="update files from storage", description="for auto tests", response_model=Response)
async def process_group_of_files(
    id_list: List[str],
    mode: str,
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not id_list:
        return Response(message='0 tasks transmited to worker', data={'result_id': None}).as_dict()

    queued_ids = []
    skipped_later_version = []
    for family_id in id_list:
        file_query = await session.execute(select(FamilyFile).where(FamilyFile.id == family_id))
        family_file = file_query.scalars().first()
        if not family_file:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"family id={family_id} not found")
        if 'write' in (mode or ''):
            family_path = resolve_under_storage(family_file.path)
            if family_path.is_file() and family_saved_by_later_revit(str(family_path)):
                skipped_later_version.append(str(family_file.id))
                continue
        queued_ids.append(str(family_file.id))

    if not queued_ids:
        return Response(
            message='0 tasks transmited to worker',
            data={'result_id': None, 'skipped_later_version': skipped_later_version},
        ).as_dict()

    broker_url = apply_redis_password(
        os.getenv("CELERY_BROKER_URL")
        or settings.CELERY_BROKER_URL
        or settings.BROKER_URL
    )
    celery_app = Celery(settings.CELERY_WORKER_NAME, broker=broker_url)

    if write_mode_uses_batch(mode):
        job_signatures = [
            celery_app.signature("process_family_batch", args=[batch, mode])
            for batch in split_family_batches(queued_ids)
        ]
    else:
        job_signatures = [
            celery_app.signature("process_family", args=[family_id, mode])
            for family_id in queued_ids
        ]
    
    job_group = group(job_signatures)
    result = job_group.apply_async()
    
    return Response(
        message=f'{len(queued_ids)} tasks transmited to worker',
        data={'result_id': result.id, 'skipped_later_version': skipped_later_version},
    ).as_dict()


@router.post("/create_types", summary="revit plugin bound", description="for service", response_model=Response)
async def create_types(
    types: Dict[str, str],
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    if not types:
        return Response(message='no types to add', data={}).as_dict()

    for type_name, family_id in types.items():
        file_query = await session.execute(select(FamilyFile).where(FamilyFile.id == family_id))
        family_file = file_query.scalars().first()
        if not family_file:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="file not found")
        
        type_query = await session.execute(select(FamilyType)
                                           .where(FamilyType.name == type_name,
                                                  FamilyType.file_id == family_id))
        family_type = type_query.scalars().first()
        if family_type:
            # print(f'type {type_name} already exist')
            continue
        
        family_type = FamilyType(
            id=uuid.uuid4(),
            name=type_name,
            file_id=family_id
        )
        session.add(family_type)

    await session.commit()
    return Response(message=f'{len(types)} added to a family {family_file.id}', data=types).as_dict()


@router.post("/update_type_parameters", summary="revit plugin bound", description="for service", response_model=Response)
async def update_type_parameters(
    data: Dict[str, str],
    session: AsyncSession = Depends(get_session),
    _auth: None = Depends(require_service_auth),
):
    # print(f'received')
    # print(data)
    file_id = data['file_id']
    file_query = await session.execute(select(FamilyFile).where(FamilyFile.id == file_id))
    family_file = file_query.scalars().first()
    if not family_file:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="file not found")

    type_name = data['type_name']
    type_query = await session.execute(select(FamilyType)
                                        .where(FamilyType.name == type_name,
                                                FamilyType.file_id == family_file.id))
    family_type = type_query.scalars().first()
    if not family_type:
        family_type = FamilyType(
            id=uuid.uuid4(),
            name=type_name,
            file_id=family_file.id
        )
        session.add(family_type)

    await session.execute(delete(SpecParamSet).where(SpecParamSet.type_id == family_type.id))
    await session.commit()

    spec_params_set = SpecParamSet(
        id=uuid.uuid4(),
        type_id=family_type.id
    )
    
    for c in SpecParamSet.__table__.columns:
        if c.name not in data:
            continue
        
        if str(c.type) == 'INTEGER':
            value = int(float(data[c.name]))
        else:
            value = data[c.name]

        setattr(spec_params_set, c.key, value)

    session.add(spec_params_set)
    await session.commit()

    return Response(message='file updated', data=family_type.as_dict()).as_dict()
