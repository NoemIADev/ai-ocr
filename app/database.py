from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config.settings import settings

# TODO: configurer le pool et vérifier la connexion à la base au démarrage.

# mysql+aiomysql:// instead of mysql:// for async support
_url = settings.DATABASE_URL.replace("mysql://", "mysql+asyncmy://", 1)

engine = create_async_engine(_url, echo=False, pool_pre_ping=True)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        # TODO: effectuer un rollback et journaliser proprement les exceptions.
        yield session
