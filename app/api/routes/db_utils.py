import json
import os
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import require_service_auth
from app.db.engine import get_session, engine, async_session_factory
from app.db.models import Base, Category, FamilyFile, FamilyType, SpecParamSet
from app.api.routes.users import ensure_admin_user
from app.api.schemas import Response, FamilyFileStatus
from app.api.serializers import user_public_dict
from service.family_seed import iter_rfa_files, plan_family_catalog_sync
from service.file_utils import FileUtils

router = APIRouter(prefix=f"{settings.API_V1_STR}/utils", tags=["utils"])


@router.post("/init_db", summary="initiate db (destructive)", description="Prefer: alembic upgrade head. This drops and recreates all tables.", response_model=Response)
async def init_db(_auth: None = Depends(require_service_auth)):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    await engine.dispose()
    async with async_session_factory() as session:
        admin = await ensure_admin_user(session)
    return Response(message='db initiated', data=user_public_dict(admin)).as_dict()


@router.post("/ensure_admin", summary="create or promote the admin user", response_model=Response)
async def ensure_admin(_auth: None = Depends(require_service_auth), session: AsyncSession = Depends(get_session)):
    admin = await ensure_admin_user(session)
    return Response(message='admin user ready', data=user_public_dict(admin)).as_dict()


@router.post("/seed_db", summary="seed family names and paths from storage", response_model=Response)
async def seed_db(_auth: None = Depends(require_service_auth), session: AsyncSession = Depends(get_session)):
    admin = await ensure_admin_user(session)

    FileUtils.clean_revit_backups(settings.SERVER_STORAGE_PATH)

    categories_added = await _seed_categories(session)
    sync = await sync_families_from_storage(session)

    return Response(
        message=(
            f'seeded {sync["added"]} families '
            f'({sync["updated"]} updated, {sync["restored"]} restored, '
            f'{sync["skipped"]} unchanged, {sync["missing"]} missing), '
            f'{categories_added} categories'
        ),
        data=user_public_dict(admin),
    ).as_dict()


async def _seed_categories(session: AsyncSession) -> int:
    with open(settings.CATEGORIES_JSON_PATH, 'r', encoding='utf-8') as f:
        categories_dict = json.load(f)

    existing_query = await session.execute(select(Category.number))
    existing_numbers = {number for number in existing_query.scalars().all()}
    added = 0
    for ost_name, cat_dict in categories_dict.items():
        number = str(cat_dict['id'])
        if number in existing_numbers:
            continue
        session.add(Category(
            id=uuid.uuid4(),
            name=ost_name,
            number=number,
            label=str(cat_dict['label']),
        ))
        existing_numbers.add(number)
        added += 1

    if added:
        await session.commit()
    return added


def is_family_revit_backup(family: FamilyFile) -> bool:
    path_name = os.path.basename((family.path or '').replace('\\', '/'))
    title_as_file = f'{family.title}.rfa'
    return FileUtils.is_revit_backup(path_name) or FileUtils.is_revit_backup(title_as_file)


async def delete_revit_backup_families(session: AsyncSession) -> list[dict]:
    existing_query = await session.execute(select(FamilyFile))
    backups = [item for item in existing_query.scalars().all() if is_family_revit_backup(item)]
    removed = []
    for family in backups:
        type_query = await session.execute(select(FamilyType.id).where(FamilyType.file_id == family.id))
        type_ids = list(type_query.scalars().all())
        if type_ids:
            await session.execute(delete(SpecParamSet).where(SpecParamSet.type_id.in_(type_ids)))
            await session.execute(delete(FamilyType).where(FamilyType.file_id == family.id))
        removed.append({'id': str(family.id), 'title': family.title, 'path': family.path})
        await session.delete(family)
    if removed:
        await session.commit()
    return removed


async def sync_families_from_storage(session: AsyncSession) -> dict:
    backups_removed = await delete_revit_backup_families(session)
    root_dir = os.getenv("SCAN_PATH", settings.MOUNTED_STORAGE_PATH)
    scanned = iter_rfa_files(root_dir)

    existing_query = await session.execute(select(FamilyFile))
    families = list(existing_query.scalars().all())
    by_path = {item.path.replace('\\', '/'): item for item in families}
    plan = plan_family_catalog_sync(
        scanned,
        [
            {
                'path': item.path,
                'title': item.title,
                'size': item.size,
                'status': item.status,
            }
            for item in families
        ],
    )

    for item in plan['creates']:
        session.add(FamilyFile(
            id=uuid.uuid4(),
            version_id=uuid.uuid4(),
            title=item['title'],
            path=item['path'],
            status=item['status'],
            size=item['size'],
            revit_version='2022',
            family_version='1.0.0',
        ))

    for item in plan['updates']:
        family = by_path[item['path']]
        family.title = item['title']
        family.size = item['size']
        family.status = item['status']

    for item in plan['restores']:
        family = by_path[item['path']]
        family.title = item['title']
        family.size = item['size']
        family.status = item['status']
        if item.get('new_path'):
            family.path = item['new_path']

    for item in plan['missing']:
        family = by_path[item['path']]
        family.status = FamilyFileStatus.MISSING.value

    added = len(plan['creates'])
    updated = len(plan['updates'])
    restored = len(plan['restores'])
    missing = len(plan['missing'])
    skipped = plan['skipped']
    if added or updated or restored or missing:
        await session.commit()
    return {
        'added': added,
        'updated': updated,
        'restored': restored,
        'missing': missing,
        'skipped': skipped,
        'backups_removed': len(backups_removed),
    }
