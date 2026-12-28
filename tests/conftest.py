import os
from pathlib import Path

# Configure a local sqlite database before any app import.
_TEST_DB = Path("/tmp/web-service-backend-session-tests.db")
if _TEST_DB.exists():
    _TEST_DB.unlink()

os.environ.setdefault("POSTGRES_PASSWORD", "test-password")
os.environ.setdefault("API_SERVICE_TOKEN", "test-service-token")
os.environ.setdefault("ADMIN_USER", "admin@example.com")
os.environ.setdefault("ADMIN_PASSWORD", "admin-password")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB}"
os.environ.setdefault("DEV_MODE", "false")
