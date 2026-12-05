"""Couche de lecture du catalogue (lignes, parcours, arrêts).

Ces fonctions sont volontairement sans effet de bord : elles peuvent être
utilisées par le bot WhatsApp et par le futur moteur d'itinéraires.
"""

from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import BusLine, LineStop, Stop

VALID_DIRECTIONS = ("aller", "retour")


class StopInUseError(ValueError):
    """Un arrêt utilisé par un parcours ne peut pas être supprimé."""

    def __init__(self, stop_id: int, line_codes: list[str]):
        self.stop_id = stop_id
        self.line_codes = line_codes

        lines = ", ".join(line_codes) if line_codes else "des parcours"
        super().__init__(
            f"L'arrêt {stop_id} est utilisé par la ou les lignes {lines} : "
            "suppression refusée (elle laisserait un trou dans l'ordre des "
            "parcours). Supprimer d'abord les parcours concernés."
        )


def get_line_by_code(db: Session, code: str) -> BusLine | None:
    """Retourne une ligne par son code commercial (``06``, ``15``…)."""

    return db.query(BusLine).filter(BusLine.code == code).one_or_none()


def list_lines(db: Session) -> list[BusLine]:
    """Toutes les lignes, triées par code."""

    return db.query(BusLine).order_by(BusLine.code).all()


def get_line_route(
    db: Session,
    code: str,
    direction: str = "aller",
) -> list[dict]:
    """Parcours ordonné d'une ligne, dans un sens donné.

    Lève ``ValueError`` pour un sens invalide et ``LookupError`` si la ligne
    n'existe pas.
    """

    if direction not in VALID_DIRECTIONS:
        raise ValueError(
            f"Sens invalide : {direction!r}. Valeurs attendues : "
            f"{', '.join(VALID_DIRECTIONS)}."
        )

    line = get_line_by_code(db, code)

    if line is None:
        raise LookupError(f"Ligne inconnue : {code}")

    rows = (
        db.query(LineStop, Stop)
        .join(Stop, LineStop.stop_id == Stop.id)
        .filter(
            LineStop.line_id == line.id,
            LineStop.direction == direction,
        )
        .order_by(LineStop.stop_order)
        .all()
    )

    return [
        {
            "stop_order": line_stop.stop_order,
            "direction": line_stop.direction,
            "id": stop.id,
            "gtfs_id": stop.gtfs_id,
            "name": stop.name,
            "latitude": stop.latitude,
            "longitude": stop.longitude,
        }
        for line_stop, stop in rows
    ]


def get_lines_for_stop(db: Session, stop_id: int) -> list[dict]:
    """Lignes et sens desservant un arrêt, triés par code puis sens."""

    rows = (
        db.query(LineStop, BusLine)
        .join(BusLine, LineStop.line_id == BusLine.id)
        .filter(LineStop.stop_id == stop_id)
        .order_by(BusLine.code, LineStop.direction)
        .all()
    )

    return [
        {
            "line_id": line.id,
            "code": line.code,
            "name": line.name,
            "direction": line_stop.direction,
            "stop_order": line_stop.stop_order,
        }
        for line_stop, line in rows
    ]


def search_stops_by_name(
    db: Session,
    query: str,
    limit: int = 20,
) -> list[Stop]:
    """Recherche partielle insensible à la casse sur le nom d'arrêt."""

    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("La limite doit être un entier supérieur à zéro.")

    term = (query or "").strip()

    if not term:
        return []

    pattern = f"%{term.casefold()}%"

    return (
        db.query(Stop)
        .filter(func.lower(Stop.name).like(pattern))
        .order_by(Stop.name)
        .limit(limit)
        .all()
    )


def delete_stop(db: Session, stop_id: int) -> None:
    """Supprime un arrêt inutilisé.

    Lève ``LookupError`` si l'arrêt n'existe pas et ``StopInUseError`` s'il est
    référencé par au moins un parcours. Aucune suppression en cascade n'est
    autorisée : elle laisserait des trous dans ``stop_order``.
    """

    stop = db.get(Stop, stop_id)

    if stop is None:
        raise LookupError(f"Arrêt inconnu : {stop_id}")

    line_codes = [
        code
        for (code,) in (
            db.query(BusLine.code)
            .join(LineStop, LineStop.line_id == BusLine.id)
            .filter(LineStop.stop_id == stop_id)
            .distinct()
            .order_by(BusLine.code)
            .all()
        )
    ]

    if line_codes:
        raise StopInUseError(stop_id, line_codes)

    db.delete(stop)

    try:
        db.flush()
    except IntegrityError as error:  # pragma: no cover - filet de sécurité
        db.rollback()
        raise StopInUseError(stop_id, []) from error
