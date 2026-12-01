from typing import Any

from sqlalchemy import JSON, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ocr.database import Base


class Website(Base):
    __tablename__ = "website"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=True)

    @property
    def s3_profile(self) -> str | None:
        return (self.config or {}).get("AWS_S3_PROFILE")

    @property
    def s3_bucket(self) -> str | None:
        return (self.config or {}).get("AWS_S3_ATTACHMENT_BUCKET")

    @property
    def bedrock_profile(self) -> str | None:
        return (self.config or {}).get("AWS_PROFILE")
