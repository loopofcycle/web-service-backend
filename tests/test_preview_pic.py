import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.db.engine import async_session_factory, create_missing_tables
from app.db.models import FamilyFile
from app.main import app


FAMILY_ID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
JPEG_BYTES = b"\xff\xd8\xff\xd9preview"


@pytest.fixture
async def preview_family(tmp_path, monkeypatch):
    family_dir = tmp_path / "cat"
    family_dir.mkdir()
    (family_dir / "Door.rfa").write_bytes(b"rfa")
    (family_dir / "Door.jpg").write_bytes(JPEG_BYTES)

    monkeypatch.setattr("app.core.config.settings.MOUNTED_STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr("app.api.routes.family_files.settings.MOUNTED_STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr("app.core.security.settings.MOUNTED_STORAGE_PATH", str(tmp_path))

    await create_missing_tables()
    async with async_session_factory() as session:
        await session.execute(delete(FamilyFile).where(FamilyFile.id == FAMILY_ID))
        session.add(
            FamilyFile(
                id=FAMILY_ID,
                version_id=uuid.uuid4(),
                title="Door",
                path="cat/Door.rfa",
                status="synchronized",
                size=3,
                revit_version="2022",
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
@pytest.mark.parametrize("path", ["/api/v1/families/preview_pic", "/api/v1/families/preview_pic/"])
async def test_preview_pic_serves_jpeg_without_redirect(client, preview_family, path):
    response = await client.get(path, params={"file_id": str(preview_family)}, follow_redirects=False)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("image/jpeg")
    assert "inline" in response.headers.get("content-disposition", "")
    assert response.content == JPEG_BYTES
