"""Modèle de l'association ordonnée entre une ligne et ses arrêts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:  # pragma: no cover
    from app.models.bus_line import BusLine
    from app.models.stop import Stop


class LineStop(Base):
    """Occurrence d'un arrêt dans un parcours (ligne + sens + ordre).

    Contraintes :
    - ``direction`` limitée à ``aller`` / ``retour`` ;
    - ``stop_order`` strictement positif ;
    - unicité de ``(line_id, direction, stop_order)`` : deux arrêts ne
      peuvent pas occuper la même position dans un même sens ;
    - ``line_id`` supprimé en cascade avec la ligne ;
    - ``stop_id`` en RESTRICT : un arrêt utilisé par un parcours ne peut pas
      être supprimé (la suppression laisserait un trou dans l'ordre).
    """

    __tablename__ = "line_stops"

    __table_args__ = (
        CheckConstraint(
            "direction IN ('aller', 'retour')",
            name="check_valid_direction",
        ),
        CheckConstraint(
            "stop_order > 0",
            name="check_positive_stop_order",
        ),
        UniqueConstraint(
            "line_id",
            "direction",
            "stop_order",
            name="uq_line_direction_order",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    line_id: Mapped[int] = mapped_column(
        ForeignKey("bus_lines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    stop_id: Mapped[int] = mapped_column(
        ForeignKey("stops.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    stop_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    direction: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    # Relation avec la ligne
    bus_line: Mapped["BusLine"] = relationship(
        back_populates="line_stops",
    )

    # Relation avec l'arrêt
    stop: Mapped["Stop"] = relationship(
        back_populates="line_stops",
    )

    def __repr__(self):
        return (
            f"<LineStop(line_id={self.line_id}, "
            f"stop_id={self.stop_id}, "
            f"direction='{self.direction}', "
            f"order={self.stop_order})>"
        )
