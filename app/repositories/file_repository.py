from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.file import File


class FileRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_by_s3_key(self, s3_key: str) -> File | None:
        result = await self.session.execute(select(File).where(File.s3_key == s3_key))
        return result.scalar_one_or_none()

    async def find_by_s3_keys(self, s3_keys: list[str]) -> list[File]:
        result = await self.session.execute(select(File).where(File.s3_key.in_(s3_keys)))
        return list(result.scalars().all())
