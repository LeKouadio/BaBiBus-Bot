"""Métadonnées de provenance des données GTFS.

Utilisé par l'import (écriture) et par le bot / les API (lecture).
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import GtfsSource

HISTORICAL_DATA_WARNING = (
    "Les horaires proviennent d'un flux GTFS historique et ne sont pas "
    "temps réel."
)


def get_gtfs_source(db: Session) -> GtfsSource | None:
    """Retourne le flux GTFS le plus récemment importé."""

    return (
        db.query(GtfsSource)
        .order_by(GtfsSource.imported_at.desc(), GtfsSource.id.desc())
        .first()
    )


def get_data_warning(db: Session) -> str | None:
    """Avertissement à afficher quand les données sont historiques."""

    source = get_gtfs_source(db)

    if source is None:
        return None

    if not source.is_historical:
        return None

    return (
        f"{HISTORICAL_DATA_WARNING} Source : {source.feed_publisher_name}, "
        f"période {source.period}."
    )
