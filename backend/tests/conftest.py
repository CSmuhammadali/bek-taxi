import os
import subprocess
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.main import create_app
from tests.helpers import BOT_TOKEN, FakeTelegram

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://taxi:taxi@localhost:55432/taxi_test"
)


@pytest.fixture(scope="session")
def settings(tmp_path_factory) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=TEST_DATABASE_URL,
        database_null_pool=True,
        bot_token=BOT_TOKEN,
        bot_mode="disabled",
        webapp_url="https://example.test/",
        jwt_secret="test-secret-value-that-is-long-enough-123",
        sweeper_enabled=False,
        media_dir=tmp_path_factory.mktemp("media"),
        log_json=False,
        log_level="WARNING",
        offer_timeout_seconds=30,
        rate_limit_ride_create_per_minute=1000,
        rate_limit_nearby_per_minute=1000,
        rate_limit_auth_per_minute=1000,
        min_location_interval_seconds=0,
    )


@pytest.fixture(scope="session", autouse=True)
def migrated_database(settings: Settings) -> None:
    """Runs the real Alembic migrations (down then up) so the schema under test is the deployed one."""
    env = {**os.environ, "DATABASE_URL": TEST_DATABASE_URL}
    for args in (["downgrade", "base"], ["upgrade", "head"]):
        subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND_DIR, env=env, check=True,
                       capture_output=True)


@pytest.fixture(autouse=True)
async def clean_database() -> None:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.execute(
            text("TRUNCATE ride_events, ride_offers, rides, driver_locations, driver_profiles, users RESTART IDENTITY CASCADE")
        )
    await engine.dispose()


@pytest.fixture
def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
async def app(settings: Settings, telegram: FakeTelegram):
    application = create_app(settings, telegram)
    yield application
    await application.state.container.engine.dispose()


@pytest.fixture
def container(app):
    return app.state.container


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
