from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.website import Website

if TYPE_CHECKING:
    from app.models.file import File


class Demand(Base):
    __tablename__ = "demand"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    website_id: Mapped[int] = mapped_column(Integer, ForeignKey("website.id"))
    status: Mapped[str] = mapped_column(String(64))

    website: Mapped[Website] = relationship(lazy="selectin")
    files: Mapped[list[File]] = relationship("File", back_populates="demand", lazy="selectin")

    # TODO: ajouter le résultat global de conformité, le type de document détecté,
    # les erreurs métier et les dates de début/fin du traitement.
