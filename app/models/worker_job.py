from __future__ import annotations

from datetime import datetime
from enum import IntEnum
from typing import Any

from sqlalchemy import DateTime, Integer, JSON, String, Text, func
from sqlalchemy.dialects.mysql import INTEGER as MYSQL_INTEGER
from sqlalchemy.dialects.mysql import SMALLINT as MYSQL_SMALLINT
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class JobType(IntEnum):
    DEMAND = 1
    # TODO: ajouter des types distincts si classification, conformité et
    # extraction doivent pouvoir être relancées indépendamment.


class JobStatus(IntEnum):
    PENDING = 1
    PROCESSING = 2
    DONE = 3
    FAILED = 4
    DONE_WEBHOOK_FAILED = 5
    FAILED_WEBHOOK_FAILED = 6


STATUS_LABELS: dict[int, str] = {
    JobStatus.PENDING: "pending",
    JobStatus.PROCESSING: "processing",
    JobStatus.DONE: "done",
    JobStatus.FAILED: "failed",
    JobStatus.DONE_WEBHOOK_FAILED: "done_webhook_failed",
    JobStatus.FAILED_WEBHOOK_FAILED: "failed_webhook_failed",
}


class WorkerJob(Base):
    __tablename__ = "ai_ocr_worker_job"

    id: Mapped[int] = mapped_column(MYSQL_INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    demand_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    website_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    webhook_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    type: Mapped[int | None] = mapped_column(MYSQL_SMALLINT(unsigned=True), nullable=True)
    status: Mapped[int | None] = mapped_column(MYSQL_SMALLINT(unsigned=True), nullable=True)
    status_life: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def transition(self, new_status: JobStatus) -> None:
        # TODO: contrôler les transitions autorisées et utiliser une date UTC.
        now = datetime.now()
        entry = {"date": now.strftime("%Y-%m-%d %H:%M:%S"), "new_status": int(new_status)}
        self.status = int(new_status)
        self.status_life = [*(self.status_life or []), entry]
        self.updated_at = now
