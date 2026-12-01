from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ocr.database import Base
from ocr.models.website import Website

if TYPE_CHECKING:
    from ocr.models.file import File


class Demand(Base):
    __tablename__ = "demand"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    website_id: Mapped[int] = mapped_column(Integer, ForeignKey("website.id"))
    status: Mapped[str] = mapped_column(String(64))

    website: Mapped[Website] = relationship(lazy="selectin")
    files: Mapped[list[File]] = relationship("File", back_populates="demand", lazy="selectin")
