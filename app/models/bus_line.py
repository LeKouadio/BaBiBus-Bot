"""Modèle des lignes de bus."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:  # pragma: no cover
    from app.models.line_stop import LineStop


class BusLine(Base):
    """Une ligne de bus identifiée par son code commercial (06, 15, 91…).

    ``code`` est unique et non modifiable librement : c'est la clé lisible
    utilisée par le bot et par l'import GTFS pour retrouver une ligne.
    """

    __tablename__ = "bus_lines"

    __table_args__ = (
        CheckConstraint(
            "length(trim(name)) > 0",
            name="check_bus_line_name_not_empty",
        ),
        CheckConstraint(
            "length(trim(code)) > 0",
            name="check_bus_line_code_not_empty",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    # Identifiant provenant du jeu de données GTFS
    gtfs_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        unique=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    code: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        unique=True,
        index=True,
    )

    description: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    # Relations avec les arrêts.
    # La suppression d'une ligne supprime ses parcours (cascade ORM).
    line_stops: Mapped[list["LineStop"]] = relationship(
        back_populates="bus_line",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<BusLine(id={self.id}, code='{self.code}')>"
