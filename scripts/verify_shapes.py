"""Vérification géographique en lecture seule des lignes GTFS.

Usage :
    python scripts/verify_shapes.py
    python scripts/verify_shapes.py --line 06 --line 37
    python scripts/verify_shapes.py --gtfs chemin/vers/abidjan.zip
    python scripts/verify_shapes.py --max-distance 20 --tolerance 1

Pour chaque sens des lignes de ``SELECTED_LINES``, le script compare les arrêts
importés au tracé ``shapes.txt`` du flux :

- écart maximal entre un arrêt et la polyligne du trajet ;
- projections des arrêts sur le tracé croissantes, sans recul supérieur à la
  tolérance (ordre du ``stop_sequence`` cohérent avec la voirie) ;
- ``trip_headsign`` cohérent avec l'un des terminus réels.

Le script ne modifie rien (aucune écriture en base, aucune écriture disque).
Il retourne un code de sortie 1 si une incohérence est détectée, afin de
pouvoir être utilisé en CI.

Les deux anomalies de nommage connues du flux (ligne 15 aller, ligne 04
retour) sont donc signalées et font échouer le contrôle par défaut ; elles
sont documentées dans ``docs/gtfs-import.md``.
"""

from __future__ import annotations

import argparse
import math
import sys
import unicodedata
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Lancer le script par son chemin place ``scripts/`` sur sys.path, pas la
# racine du projet : on l'ajoute pour retrouver le paquet ``app``.
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.import_gtfs import (  # noqa: E402
    GTFS_FILE,
    SELECTED_LINES,
    prepare_import,
    read_gtfs_file,
)

EARTH_RADIUS = 6371000.0
DEFAULT_MAX_DISTANCE = 30.0
DEFAULT_TOLERANCE = 0.5

# Écarts de nommage connus du flux, documentés dans ``docs/gtfs-import.md``.
# Ils ne sont tolérés que si le headsign ET le terminus correspondent encore
# exactement à ces valeurs : une correction du flux ou une nouvelle anomalie
# reste donc signalée.
KNOWN_HEADSIGN_ISSUES = {
    ("15", "aller"): ("Gare Abobo", "Cité Universitaire Abobo"),
    ("04", "retour"): ("Terminus Attecoube", "Terminus 04"),
}


def _normalize(text: str) -> str:
    """Compare les libellés sans accents, casse ni espaces superflus."""

    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.upper().split())


def _significant_words(text: str) -> set[str]:
    """Mots utiles d'un libellé, sans préfixe générique ni numéro."""

    return {
        word
        for word in _normalize(text).split()
        if len(word) >= 3 and not word.isdigit() and word != "TERMINUS"
    }


def _headsign_matches(head_sign: str, names: list[str]) -> bool:
    """Vrai si le headsign désigne l'un des deux terminus.

    La comparaison tolère les variantes de libellé (« Terminus 37 Camp
    Militaire » vs « Yopougon Camp Militaire ») mais pas un terminus différent
    (« Gare Abobo » vs « Cité Universitaire Abobo »).
    """

    head_words = _significant_words(head_sign)

    if not head_words:
        return False

    for name in (names[0], names[-1]):
        words = _significant_words(name)

        if words and (head_words <= words or words <= head_words):
            return True

    return False


def _project_to_meters(latitude: float, longitude: float, origin_lat: float) -> tuple[float, float]:
    """Projection équirectangulaire locale, suffisante à l'échelle d'une ligne."""

    return (
        math.radians(longitude) * EARTH_RADIUS * math.cos(math.radians(origin_lat)),
        math.radians(latitude) * EARTH_RADIUS,
    )


def _locate_on_polyline(
    point: tuple[float, float],
    polyline: list[tuple[float, float]],
) -> tuple[float, float]:
    """Retourne ``(distance au tracé, abscisse curviligne du projeté)``."""

    best_distance = math.inf
    best_arc = 0.0
    travelled = 0.0
    px, py = point

    for (ax, ay), (bx, by) in zip(polyline, polyline[1:]):
        dx, dy = bx - ax, by - ay
        length_squared = dx * dx + dy * dy
        length = math.sqrt(length_squared)

        if length_squared:
            ratio = max(
                0.0,
                min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_squared),
            )
        else:
            ratio = 0.0

        qx, qy = ax + ratio * dx, ay + ratio * dy
        distance = math.hypot(px - qx, py - qy)

        if distance < best_distance:
            best_distance = distance
            best_arc = travelled + ratio * length

        travelled += length

    return best_distance, best_arc


def _load_trip_geometry(
    gtfs_path: Path,
) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """Charge ``trips.txt`` et ``shapes.txt`` en une seule ouverture."""

    with zipfile.ZipFile(gtfs_path, "r") as archive:
        trips = read_gtfs_file(archive, "trips.txt")
        shape_rows = read_gtfs_file(archive, "shapes.txt")

    shapes: dict[str, list[dict]] = {}

    for row in shape_rows:
        shapes.setdefault(row["shape_id"], []).append(row)

    for points in shapes.values():
        points.sort(key=lambda point: int(point["shape_pt_sequence"]))

    return {trip["trip_id"]: trip for trip in trips}, shapes


def check_line(
    line: dict,
    trips_by_id: dict[str, dict],
    shapes: dict[str, list[dict]],
    *,
    max_distance: float,
    tolerance: float,
    allow_known: bool = False,
) -> tuple[list[str], list[str]]:
    """Vérifie une ligne. Retourne ``(informations, erreurs)``."""

    code = line["code"]
    info: list[str] = []
    errors: list[str] = []

    for direction in line["directions"]:
        label = f"Ligne {code} {direction['direction']}"
        trip = trips_by_id.get(direction["trip_id"])

        if trip is None:
            errors.append(f"{label} : trajet {direction['trip_id']} absent de trips.txt.")
            continue

        shape_id = (trip.get("shape_id") or "").strip()
        shape_points = shapes.get(shape_id)

        if not shape_points:
            errors.append(f"{label} : tracé {shape_id or '(vide)'} absent de shapes.txt.")
            continue

        if len(shape_points) < 2:
            errors.append(f"{label} : tracé {shape_id} trop court (moins de 2 points).")
            continue

        origin_lat = float(shape_points[0]["shape_pt_lat"])
        polyline = [
            _project_to_meters(
                float(point["shape_pt_lat"]),
                float(point["shape_pt_lon"]),
                origin_lat,
            )
            for point in shape_points
        ]

        names = [stop["name"] for stop in direction["stops"]]
        worst_distance = 0.0
        worst_stop = names[0]
        previous_arc = -math.inf
        inversions: list[str] = []

        for index, stop in enumerate(direction["stops"], start=1):
            distance, arc = _locate_on_polyline(
                _project_to_meters(stop["latitude"], stop["longitude"], origin_lat),
                polyline,
            )

            if distance > worst_distance:
                worst_distance = distance
                worst_stop = stop["name"]

            if arc <= previous_arc - tolerance:
                inversions.append(f"#{index} {stop['name']}")

            previous_arc = max(previous_arc, arc)

        head_sign = (trip.get("trip_headsign") or "").strip()
        headsign_ok = _headsign_matches(head_sign, names)

        if worst_distance > max_distance:
            errors.append(
                f"{label} : écart arrêt↔tracé {worst_distance:.1f} m "
                f"({worst_stop}), au-delà de {max_distance:.0f} m."
            )
        else:
            info.append(
                f"{label} : {len(names)} arrêts, écart max "
                f"{worst_distance:.1f} m ({worst_stop})."
            )

        if inversions:
            errors.append(
                f"{label} : projections non croissantes pour "
                + ", ".join(inversions[:5])
                + ("…" if len(inversions) > 5 else "")
                + "."
            )
        else:
            info.append(f"{label} : projections croissantes.")

        known_issue = KNOWN_HEADSIGN_ISSUES.get((code, direction["direction"]))
        is_known_issue = bool(
            known_issue
            and _normalize(head_sign) == _normalize(known_issue[0])
            and _normalize(names[-1]) == _normalize(known_issue[1])
        )

        if headsign_ok:
            info.append(f"{label} : headsign « {head_sign} » conforme au terminus.")
        elif allow_known and is_known_issue:
            info.append(
                f"{label} : écart de nommage connu accepté "
                f"(headsign « {head_sign} », terminus « {names[-1]} »)."
            )
        else:
            errors.append(
                f"{label} : headsign « {head_sign or '(vide)'} » incohérent avec "
                f"les terminus « {names[0]} » / « {names[-1]} »."
            )

    return info, errors


def _configure_stdout() -> None:
    """Évite un plantage d'encodage sur les consoles Windows (cp1252)."""

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass


def main() -> int:
    _configure_stdout()

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gtfs",
        default=str(GTFS_FILE),
        help="Archive GTFS à contrôler (par défaut celle de l'import).",
    )
    parser.add_argument(
        "--line",
        action="append",
        dest="lines",
        metavar="CODE",
        help="Limiter le contrôle à une ligne (répétable).",
    )
    parser.add_argument(
        "--max-distance",
        type=float,
        default=DEFAULT_MAX_DISTANCE,
        metavar="METRES",
        help=f"Écart maximal admis arrêt↔tracé (défaut : {DEFAULT_MAX_DISTANCE:.0f} m).",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=DEFAULT_TOLERANCE,
        metavar="METRES",
        help=(
            "Tolérance de recul des projections, en mètres "
            f"(défaut : {DEFAULT_TOLERANCE})."
        ),
    )
    parser.add_argument(
        "--allow-known",
        action="store_true",
        help=(
            "Tolérer les deux écarts de headsign documentés "
            "(ligne 15 aller, ligne 04 retour)."
        ),
    )
    args = parser.parse_args()

    if args.max_distance <= 0:
        parser.error("--max-distance doit être strictement positif.")

    if args.tolerance < 0:
        parser.error("--tolerance doit être positif ou nul.")

    gtfs_path = Path(args.gtfs)

    if not gtfs_path.is_absolute():
        gtfs_path = PROJECT_ROOT / gtfs_path

    selection = dict(SELECTED_LINES)
    requested = list(dict.fromkeys(code.strip() for code in (args.lines or [])))

    if requested:
        unknown = [code for code in requested if code not in SELECTED_LINES]

        if unknown:
            print(f"Ligne(s) inconnue(s) dans SELECTED_LINES : {', '.join(unknown)}")
            print(f"Lignes disponibles : {', '.join(sorted(SELECTED_LINES))}")
            return 1

        selection = {code: SELECTED_LINES[code] for code in requested}

    if not gtfs_path.exists():
        print(f"Archive GTFS introuvable : {gtfs_path}")
        return 1

    try:
        prepared = prepare_import(gtfs_path, selection)
        trips_by_id, shapes = _load_trip_geometry(gtfs_path)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(f"Lecture GTFS impossible : {error}")
        return 1

    info: list[str] = []
    errors: list[str] = []

    for line in prepared.lines:
        line_info, line_errors = check_line(
            line,
            trips_by_id,
            shapes,
            max_distance=args.max_distance,
            tolerance=args.tolerance,
            allow_known=args.allow_known,
        )
        info.extend(line_info)
        errors.extend(line_errors)

    print(f"Flux GTFS vérifié (lecture seule) : {gtfs_path}")
    print(f"Lignes contrôlées : {', '.join(line['code'] for line in prepared.lines)}")
    print()

    for line in info:
        print(f"  OK    {line}")

    for line in errors:
        print(f"  ÉCHEC {line}")

    if errors:
        print(f"\n{len(errors)} problème(s) détecté(s).")
        return 1

    print(
        "\nAucune anomalie inattendue détectée."
        if args.allow_known
        else "\nAucune anomalie détectée."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
