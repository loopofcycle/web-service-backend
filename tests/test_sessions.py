import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.security import hash_password, hash_session_token
from app.db.engine import async_session_factory, create_missing_tables
from app.db.models import File, Project, User, UserProject, UserSession
from sqlalchemy import delete
from app.main import app


MEMBER_EMAIL = "member@example.com"
MEMBER_PASSWORD = "member-password"
OTHER_EMAIL = "other@example.com"
OTHER_PASSWORD = "other-password"


async def _seed_users_and_file(ifc_dir: Path) -> dict:
    await create_missing_tables()
    ifc_path = ifc_dir / "project-a.ifc"
    ifc_path.write_bytes(b"ISO-10303-21;")

    async with async_session_factory() as session:
        await session.execute(delete(UserSession))
        await session.execute(delete(UserProject))
        await session.execute(delete(File))
        await session.execute(delete(Project))
        await session.execute(delete(User).where(User.email.in_([MEMBER_EMAIL, OTHER_EMAIL])))
        await session.commit()

    async with async_session_factory() as session:
        member = User(
            id=uuid.uuid4(),
            email=MEMBER_EMAIL,
            name="member",
            role="member",
            hashed_password=hash_password(MEMBER_PASSWORD),
        )
        other = User(
            id=uuid.uuid4(),
            email=OTHER_EMAIL,
            name="other",
            role="member",
            hashed_password=hash_password(OTHER_PASSWORD),
        )
        project = Project(id=uuid.uuid4(), name="Project A")
        session.add_all([member, other, project])
        await session.flush()
        session.add(UserProject(id=uuid.uuid4(), user_id=member.id, project_id=project.id))
        item = File(
            id=uuid.uuid4(),
            title="Model",
            size=ifc_path.stat().st_size,
            url=ifc_path.name,
            project_id=project.id,
            status="ready",
        )
        session.add(item)
        await session.commit()
        return {
            "member_id": str(member.id),
            "other_id": str(other.id),
            "file_id": str(item.id),
            "project_id": str(project.id),
        }


@pytest.fixture
async def seeded(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.MOUNTED_IFC_STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr("app.api.routes.files.settings.MOUNTED_IFC_STORAGE_PATH", str(tmp_path))
    return await _seed_users_and_file(tmp_path)


@pytest.fixture
async def client():
    await create_missing_tables()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client


async def _login(client: AsyncClient, email: str, password: str) -> dict:
    response = await client.post(
        "/api/v1/users/login",
        json={"email": email, "password": password, "include_api_key": True},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "api_key" not in payload
    assert payload.get("session_token")
    return payload


@pytest.mark.asyncio
async def test_workspace_rejects_user_id_without_session(client, seeded):
    response = await client.get(f"/api/v1/users/workspace?user_id={seeded['member_id']}")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_workspace_accepts_login_session(client, seeded):
    payload = await _login(client, MEMBER_EMAIL, MEMBER_PASSWORD)
    token = payload["session_token"]

    by_header = await client.get(
        "/api/v1/users/workspace",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert by_header.status_code == 200
    assert by_header.json()["user"]["id"] == seeded["member_id"]

    by_cookie = await client.get("/api/v1/users/workspace")
    assert by_cookie.status_code == 200
    assert by_cookie.json()["user"]["email"] == MEMBER_EMAIL


@pytest.mark.asyncio
async def test_workspace_ignores_forged_user_id(client, seeded):
    payload = await _login(client, MEMBER_EMAIL, MEMBER_PASSWORD)
    response = await client.get(
        f"/api/v1/users/workspace?user_id={seeded['other_id']}",
        headers={"Authorization": f"Bearer {payload['session_token']}"},
    )
    assert response.status_code == 200
    assert response.json()["user"]["id"] == seeded["member_id"]


@pytest.mark.asyncio
async def test_file_download_requires_session(client, seeded):
    response = await client.get(f"/api/v1/files/download?file_id={seeded['file_id']}")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_file_download_allows_assigned_member(client, seeded):
    payload = await _login(client, MEMBER_EMAIL, MEMBER_PASSWORD)
    response = await client.get(
        f"/api/v1/files/download?file_id={seeded['file_id']}",
        headers={"Authorization": f"Bearer {payload['session_token']}"},
    )
    assert response.status_code == 200
    assert response.content == b"ISO-10303-21;"


@pytest.mark.asyncio
async def test_file_download_hides_unassigned_project(client, seeded):
    payload = await _login(client, OTHER_EMAIL, OTHER_PASSWORD)
    response = await client.get(
        f"/api/v1/files/download?file_id={seeded['file_id']}",
        headers={"Authorization": f"Bearer {payload['session_token']}"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_file_download_keeps_service_token_for_machines(client, seeded):
    response = await client.get(
        f"/api/v1/files/download?file_id={seeded['file_id']}",
        headers={"X-API-Key": "test-service-token"},
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_login_does_not_return_service_token(client, seeded):
    payload = await _login(client, MEMBER_EMAIL, MEMBER_PASSWORD)
    assert "api_key" not in payload
    assert payload["session_token"] != "test-service-token"


@pytest.mark.asyncio
async def test_logout_revokes_session(client, seeded):
    payload = await _login(client, MEMBER_EMAIL, MEMBER_PASSWORD)
    token = payload["session_token"]
    logout = await client.post(
        "/api/v1/users/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logout.status_code == 200
    workspace = await client.get(
        "/api/v1/users/workspace",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert workspace.status_code == 401


@pytest.mark.asyncio
async def test_session_store_keeps_only_token_hash(client, seeded):
    payload = await _login(client, MEMBER_EMAIL, MEMBER_PASSWORD)
    token = payload["session_token"]
    async with async_session_factory() as session:
        rows = (await session.execute(select(UserSession))).scalars().all()
        hashes = {row.token_hash for row in rows}
        assert hash_session_token(token) in hashes
        assert token not in hashes


@pytest.mark.asyncio
async def test_docs_are_disabled_without_dev_mode(client):
    assert (await client.get("/docs")).status_code == 404
    assert (await client.get("/redoc")).status_code == 404
    assert (await client.get("/openapi.json")).status_code == 404


@pytest.mark.asyncio
async def test_cors_allows_configured_frontend_origin(client):
    response = await client.options(
        "/api/v1/users/login",
        headers={
            "Origin": "http://localhost",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code in {200, 204}
    assert response.headers.get("access-control-allow-origin") == "http://localhost"
    allowed_methods = response.headers.get("access-control-allow-methods", "")
    assert "POST" in allowed_methods
    assert "*" not in [part.strip() for part in allowed_methods.split(",")]


@pytest.mark.asyncio
async def test_cors_rejects_unknown_origin(client):
    response = await client.options(
        "/api/v1/users/login",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.headers.get("access-control-allow-origin") != "https://evil.example"
