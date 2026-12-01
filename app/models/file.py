from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.website import Website

if TYPE_CHECKING:
    from app.models.demand import Demand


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

    # TODO: stocker le type MIME, la taille, le checksum, le nombre de pages et
    # le type de document détecté afin de sécuriser et tracer le traitement S3.
