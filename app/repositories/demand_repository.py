from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.demand import Demand


class DemandRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_by_id(self, demand_id: int) -> Demand | None:
        result = await self.session.execute(
            select(Demand).where(Demand.id == demand_id)
        )
        return result.scalar_one_or_none()

    async def find_pending(self) -> list[Demand]:
        result = await self.session.execute(
            select(Demand).where(Demand.status == "pending")
        )
        return list(result.scalars().all())
