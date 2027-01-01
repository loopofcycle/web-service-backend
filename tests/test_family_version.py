import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.db.engine import async_session_factory, create_missing_tables
from app.db.models import FamilyFile
from app.main import app


FAMILY_ID = uuid.UUID("bbbbbbbb-cccc-dddd-eeee-ffffffffffff")
SERVICE_HEADERS = {"X-API-Key": "test-service-token"}


@pytest.fixture
async def family_row():
    await create_missing_tables()
    async with async_session_factory() as session:
        await session.execute(delete(FamilyFile).where(FamilyFile.id == FAMILY_ID))
        session.add(
            FamilyFile(
                id=FAMILY_ID,
                version_id=uuid.uuid4(),
                title="VersionDoor",
                path="cat/VersionDoor.rfa",
                status="synchronized",
                size=3,
                revit_version="2022",
                family_version="1.0.0",
            )
        )
        await session.commit()
    return FAMILY_ID


@pytest.fixture
async def client():
    await create_missing_tables()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client


@pytest.mark.asyncio
async def test_list_and_get_return_family_version(client, family_row):
    listed = await client.get("/api/v1/families/list")
    assert listed.status_code == 200
    match = next(item for item in listed.json() if item["id"] == str(family_row))
    assert match["family_version"] == "1.0.0"

    fetched = await client.get(
        "/api/v1/families/get",
        params={"file_id": str(family_row)},
        headers=SERVICE_HEADERS,
    )
    assert fetched.status_code == 200
    assert fetched.json()["data"]["family_version"] == "1.0.0"


@pytest.mark.asyncio
async def test_update_stores_family_version(client, family_row):
    updated = await client.post(
        "/api/v1/families/update",
        json={"id": str(family_row), "family_version": "1.0.1"},
        headers=SERVICE_HEADERS,
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["family_version"] == "1.0.1"

    restored = await client.post(
        "/api/v1/families/update",
        json={"id": str(family_row), "family_version": "1.0.0"},
        headers=SERVICE_HEADERS,
    )
    assert restored.status_code == 200
    assert restored.json()["data"]["family_version"] == "1.0.0"
