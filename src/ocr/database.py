from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from ocr.config.settings import settings


def _get_async_database_url() -> str:
    url = make_url(settings.DATABASE_URL)

    if url.drivername == "mysql":
        url = url.set(drivername="mysql+asyncmy")

    return url.render_as_string(hide_password=False)


engine = create_async_engine(
    _get_async_database_url(),
    echo=False,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session


async def check_database_connection() -> None:
    """Open a connection and make sure the database answers."""
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def close_database_connection() -> None:
    """Close all connections held by the application pool."""
    await engine.dispose()
