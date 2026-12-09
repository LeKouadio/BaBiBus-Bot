"""Modèle des métadonnées de provenance du flux GTFS importé."""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class GtfsSource(Base):
    """Décrit le flux GTFS dont les données de la base sont issues.

    Une ligne par (éditeur, version de flux). Ces métadonnées permettent au
    bot d'avertir l'utilisateur que les horaires sont historiques et de citer
    la provenance des données (obligatoire pour des données dérivées d'OSM).
    """

    __tablename__ = "gtfs_sources"

    __table_args__ = (
        UniqueConstraint(
            "feed_publisher_name",
            "feed_version",
            name="uq_gtfs_source_publisher_version",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    feed_publisher_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    feed_publisher_url: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    feed_version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    feed_lang: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )

    feed_start_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    feed_end_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    # Vrai quand la période de validité du flux est terminée.
    is_historical: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    license_note: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    source_path: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    imported_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=_utcnow,
    )

    @property
    def period(self) -> str:
        """Période de validité lisible, par exemple ``2021-09-01 → 2022-06-01``."""

        if self.feed_start_date and self.feed_end_date:
            return f"{self.feed_start_date.isoformat()} → {self.feed_end_date.isoformat()}"

        return "période inconnue"

    def __repr__(self):
        return (
            f"<GtfsSource(publisher='{self.feed_publisher_name}', "
            f"version='{self.feed_version}', period='{self.period}')>"
        )
