from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ocr.database import Base
from ocr.models.website import Website

if TYPE_CHECKING:
    from ocr.models.demand import Demand


class File(Base):
    __tablename__ = "file"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    demand_id: Mapped[int] = mapped_column(Integer, ForeignKey("demand.id"))
    website_id: Mapped[int] = mapped_column(Integer, ForeignKey("website.id"))
    s3_key: Mapped[str] = mapped_column(String(512), name="ref")
    filename: Mapped[str] = mapped_column(String(255))
    extension: Mapped[str | None] = mapped_column(String(255), name="extention")

    demand: Mapped[Demand] = relationship("Demand", back_populates="files")
    website: Mapped[Website] = relationship(lazy="selectin")
