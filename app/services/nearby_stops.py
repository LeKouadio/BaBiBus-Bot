"""Recherche des arrêts de bus proches d'une position GPS.

Contrat public :

``calculate_distance(lat1, lon1, lat2, lon2) -> float``
    Distance en mètres entre deux points (formule de Haversine).

``find_nearby_stops(db, latitude, longitude, limit=5) -> list[dict]``
    Liste d'arrêts triée par distance croissante (au plus ``limit``).
    Chaque arrêt contient : ``id``, ``gtfs_id``, ``name``, ``latitude``,
    ``longitude``, ``distance_meters``, ``line_codes`` et ``lines``.
    Une liste vide signifie « aucun arrêt trouvé dans le rayon maximal ».

``search_nearby_stops(db, latitude, longitude, limit=5) -> dict``
    Même recherche, avec le contexte utile au bot : rayon réellement
    utilisé, repli déclenché, nombre d'arrêts en base et statut.

Stratégie : recherche dans un rayon de 500 m ; si moins de ``limit`` arrêts
sont trouvés, la recherche est élargie à 2 km. Un préfiltre SQL par boîte
englobante (index ``ix_stops_latitude_longitude``) limite les arrêts chargés
avant le calcul Haversine.

Limites connues : les arrêts de même nom mais d'``id`` différent ne sont pas
fusionnés (ce sont souvent les deux côtés de la voie) ; ``line_codes`` permet
de les distinguer. L'antiméridien n'est pas géré (Abidjan est loin de cette
zone).
"""

from __future__ import annotations

import math

from sqlalchemy.orm import Session

from app.models import BusLine, LineStop, Stop

EARTH_RADIUS_METERS = 6_371_000.0

DEFAULT_RADIUS = 500.0
FALLBACK_RADIUS = 2_000.0
MAX_LIMIT = 50

METERS_PER_DEGREE_LATITUDE = 111_320.0

STATUS_FOUND = "found"
STATUS_OUT_OF_COVERAGE = "out_of_coverage"
STATUS_EMPTY_DATABASE = "empty_database"


def _validate_coordinates(latitude: float, longitude: float) -> None:
    """Refuse les coordonnées non numériques, booléennes ou hors bornes."""

    for value, name, bound in (
        (latitude, "latitude", 90),
        (longitude, "longitude", 180),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(
                f"{name.capitalize()} invalide : un nombre est attendu, "
                f"reçu {type(value).__name__}."
            )

        if not math.isfinite(value):
            raise ValueError(f"{name.capitalize()} invalide : valeur non finie.")

        if not -bound <= value <= bound:
            raise ValueError(f"{name.capitalize()} invalide : {value}.")


def _validate_limit(limit: int) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("La limite doit être un entier.")

    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(
            f"La limite doit être comprise entre 1 et {MAX_LIMIT}."
        )


def _validate_radius(radius: float, name: str) -> None:
    if isinstance(radius, bool) or not isinstance(radius, (int, float)):
        raise ValueError(f"{name} doit être un nombre.")

    if not math.isfinite(radius) or radius <= 0:
        raise ValueError(f"{name} doit être strictement positif.")


def calculate_distance(
    latitude1: float,
    longitude1: float,
    latitude2: float,
    longitude2: float,
) -> float:
    """Calcule la distance en mètres entre deux coordonnées (Haversine)."""

    _validate_coordinates(latitude1, longitude1)
    _validate_coordinates(latitude2, longitude2)

    lat1 = math.radians(latitude1)
    lat2 = math.radians(latitude2)

    delta_lat = math.radians(latitude2 - latitude1)
    delta_lon = math.radians(longitude2 - longitude1)

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(delta_lon / 2) ** 2
    )

    # Arrondi de sécurité contre les erreurs de virgule flottante.
    a = min(1.0, max(0.0, a))

    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return EARTH_RADIUS_METERS * c


def _bounding_box(latitude: float, longitude: float, radius: float) -> tuple:
    """Boîte englobante (degrés) utilisée comme préfiltre SQL."""

    latitude_delta = radius / METERS_PER_DEGREE_LATITUDE

    cos_latitude = math.cos(math.radians(latitude))
    cos_latitude = max(cos_latitude, 1e-6)

    longitude_delta = radius / (METERS_PER_DEGREE_LATITUDE * cos_latitude)

    return (
        max(-90.0, latitude - latitude_delta),
        min(90.0, latitude + latitude_delta),
        max(-180.0, longitude - longitude_delta),
        min(180.0, longitude + longitude_delta),
    )


def _candidate_stops(
    db: Session,
    latitude: float,
    longitude: float,
    radius: float,
) -> list[Stop]:
    """Arrêts situés dans la boîte englobante, candidats au calcul exact."""

    min_lat, max_lat, min_lon, max_lon = _bounding_box(
        latitude,
        longitude,
        radius,
    )

    return (
        db.query(Stop)
        .filter(
            Stop.latitude.between(min_lat, max_lat),
            Stop.longitude.between(min_lon, max_lon),
        )
        .all()
    )


def _search_radius(
    db: Session,
    latitude: float,
    longitude: float,
    radius: float,
    limit: int,
) -> list[dict]:
    """Arrêts situés dans ``radius``, triés par distance croissante."""

    results = []

    for stop in _candidate_stops(db, latitude, longitude, radius):
        distance = calculate_distance(
            latitude,
            longitude,
            stop.latitude,
            stop.longitude,
        )

        if distance <= radius:
            results.append(
                {
                    "id": stop.id,
                    "gtfs_id": stop.gtfs_id,
                    "name": stop.name,
                    "latitude": stop.latitude,
                    "longitude": stop.longitude,
                    "distance_meters": round(distance, 2),
                }
            )

    results.sort(key=lambda item: (item["distance_meters"], item["name"], item["id"]))

    return results[:limit]


def _attach_serving_lines(db: Session, stops: list[dict]) -> None:
    """Ajoute ``line_codes`` et ``lines`` à chaque arrêt du résultat."""

    stop_ids = [stop["id"] for stop in stops]

    if not stop_ids:
        return

    rows = (
        db.query(
            LineStop.stop_id,
            LineStop.direction,
            LineStop.stop_order,
            BusLine.code,
            BusLine.name,
        )
        .join(BusLine, LineStop.line_id == BusLine.id)
        .filter(LineStop.stop_id.in_(stop_ids))
        .order_by(BusLine.code, LineStop.direction, LineStop.stop_order)
        .all()
    )

    lines_by_stop: dict[int, list[dict]] = {stop_id: [] for stop_id in stop_ids}

    for stop_id, direction, stop_order, code, name in rows:
        lines_by_stop[stop_id].append(
            {
                "code": code,
                "name": name,
                "direction": direction,
                "stop_order": stop_order,
            }
        )

    for stop in stops:
        lines = lines_by_stop.get(stop["id"], [])
        stop["lines"] = lines
        stop["line_codes"] = sorted({line["code"] for line in lines})


def _run_search(
    db: Session,
    latitude: float,
    longitude: float,
    limit: int,
    radius: float,
    fallback_radius: float,
) -> tuple[list[dict], float]:
    """Exécute la recherche et retourne (arrêts, rayon utilisé)."""

    stops = _search_radius(db, latitude, longitude, radius, limit)

    radius_used = radius

    if len(stops) < limit:
        stops = _search_radius(db, latitude, longitude, fallback_radius, limit)
        radius_used = fallback_radius

    _attach_serving_lines(db, stops)

    return stops, radius_used


def find_nearby_stops(
    db: Session,
    latitude: float,
    longitude: float,
    limit: int = 5,
    radius: float = DEFAULT_RADIUS,
    fallback_radius: float = FALLBACK_RADIUS,
) -> list[dict]:
    """Retourne les arrêts proches, triés par distance croissante.

    Lève ``ValueError`` pour des coordonnées, une limite ou un rayon invalides.
    Retourne une liste vide si aucun arrêt n'est trouvé.
    """

    _validate_coordinates(latitude, longitude)
    _validate_limit(limit)
    _validate_radius(radius, "Le rayon")
    _validate_radius(fallback_radius, "Le rayon de repli")

    if fallback_radius < radius:
        raise ValueError(
            "Le rayon de repli doit être supérieur ou égal au rayon initial."
        )

    stops, _ = _run_search(
        db,
        latitude,
        longitude,
        limit,
        radius,
        fallback_radius,
    )

    return stops


def search_nearby_stops(
    db: Session,
    latitude: float,
    longitude: float,
    limit: int = 5,
    radius: float = DEFAULT_RADIUS,
    fallback_radius: float = FALLBACK_RADIUS,
) -> dict:
    """Recherche enrichie, destinée aux API et au bot.

    Retourne ::

        {
            "stops": [...],
            "radius_used": 500.0,
            "fallback_used": False,
            "status": "found" | "out_of_coverage" | "empty_database",
            "database_stop_count": 204,
        }

    ``out_of_coverage`` signifie qu'aucun arrêt n'existe dans le rayon maximal :
    la position est hors de la zone couverte par les lignes importées
    (la base ne permet pas de distinguer « hors d'Abidjan » de « quartier non
    couvert par les 5 lignes »).
    """

    _validate_coordinates(latitude, longitude)
    _validate_limit(limit)
    _validate_radius(radius, "Le rayon")
    _validate_radius(fallback_radius, "Le rayon de repli")

    if fallback_radius < radius:
        raise ValueError(
            "Le rayon de repli doit être supérieur ou égal au rayon initial."
        )

    database_stop_count = db.query(Stop).count()

    stops, radius_used = _run_search(
        db,
        latitude,
        longitude,
        limit,
        radius,
        fallback_radius,
    )

    if stops:
        status = STATUS_FOUND
    elif database_stop_count == 0:
        status = STATUS_EMPTY_DATABASE
    else:
        status = STATUS_OUT_OF_COVERAGE

    return {
        "stops": stops,
        "radius_used": radius_used,
        "fallback_used": radius_used > radius,
        "status": status,
        "database_stop_count": database_stop_count,
    }
