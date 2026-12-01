import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.website import Website

logger = logging.getLogger("app.repositories.website")


class WebsiteRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_by_id(self, website_id: int) -> Website | None:
        logger.info("[WebsiteRepository.find_by_id] Données reçues : website_id=%s", website_id)
        logger.info("[WebsiteRepository.find_by_id] Appel de session.execute()")
        result = await self.session.execute(select(Website).where(Website.id == website_id))
        website = result.scalar_one_or_none()
        logger.info(
            "[WebsiteRepository.find_by_id] Valeur renvoyée à la fonction appelante : trouvé=%s%s",
            "oui" if website else "non",
            f", website_id={website.id}, nom={website.name}" if website else "",
        )
        return website
