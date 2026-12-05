"""Modèle des arrêts de bus."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Float, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:  # pragma: no cover - uniquement pour les type checkers
    from app.models.line_stop import LineStop


class Stop(Base):
    """Un arrêt physique desservi par une ou plusieurs lignes.

    Politique de suppression : un arrêt utilisé par un parcours ne peut pas
    être supprimé (``ON DELETE RESTRICT``). Un CASCADE laisserait des trous
    dans ``stop_order`` et fausserait l'ordre des parcours. Utiliser
    ``app.services.catalog.delete_stop`` pour obtenir une erreur explicite.

    ``gtfs_id`` est unique mais nullable : SQLite autorise plusieurs NULL
    sous une contrainte UNIQUE, ce qui permet de créer des arrêts manuels.
    """

    __tablename__ = "stops"

    __table_args__ = (
        CheckConstraint(
            "latitude >= -90 AND latitude <= 90",
            name="check_stop_latitude",
        ),
        CheckConstraint(
            "longitude >= -180 AND longitude <= 180",
            name="check_stop_longitude",
        ),
        CheckConstraint(
            "length(trim(name)) > 0",
            name="check_stop_name_not_empty",
        ),
        # Index composite utilisé par le préfiltre de la recherche d'arrêts proches.
        Index(
            "ix_stops_latitude_longitude",
            "latitude",
            "longitude",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    # Identifiant provenant du fichier GTFS stops.txt
    gtfs_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        unique=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
        index=True,
    )

    latitude: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    longitude: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    # Relations avec les lignes de bus.
    # passive_deletes=True : l'ORM n'émet pas de UPDATE stop_id=NULL et laisse
    # la base appliquer ON DELETE RESTRICT / CASCADE.
    line_stops: Mapped[list["LineStop"]] = relationship(
        back_populates="stop",
        passive_deletes=True,
    )

    def __repr__(self):
        return f"<Stop(id={self.id}, name='{self.name}')>"
