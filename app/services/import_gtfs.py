"""Importation GTFS des cinq lignes BaBiBus-Bot.

Utilisation :

    python -m app.services.import_gtfs                       # simulation
    python -m app.services.import_gtfs --apply               # écriture
    python -m app.services.import_gtfs --apply --replace     # remplacement

Garanties :
- l'import s'exécute dans une seule transaction : en cas d'erreur, la base
  reste strictement inchangée (rollback complet) ;
- les identifiants GTFS (``route_id``, ``trip_id``, ``stop_id``) sont vérifiés
  avant toute écriture ;
- les sens aller/retour sont contrôlés contre ``direction_id`` (0 = aller,
  1 = retour) quand le flux le fournit ;
- l'ordre des arrêts suit la séquence GTFS triée (1, 2, 3…), sans dépendre de
  la valeur de départ du flux ;
- ``--replace`` remplace les parcours des lignes importées, nettoie les arrêts
  GTFS devenus orphelins et reste idempotent (deux passages → mêmes comptes) ;
- la provenance du flux (éditeur, version, période, licence) est conservée
  dans la table ``gtfs_sources``.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import os
import sys
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.database.connection import SessionLocal
from app.models import BusLine, GtfsSource, LineStop, Stop

# ==========================================================
# CONFIGURATION
# ==========================================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_GTFS_FILE = PROJECT_ROOT / "app" / "data" / "raw" / "abidjan.zip"

GTFS_FILE = Path(os.getenv("BABIBUS_GTFS_FILE", str(DEFAULT_GTFS_FILE)))

# Sens GTFS : 0 = aller, 1 = retour (vérifié sur les 5 lignes du flux Abidjan).
DIRECTION_BY_DIRECTION_ID = {
    "0": "aller",
    "1": "retour",
}

# Le flux ne déclare pas de licence. Les données sont dérivées d'OpenStreetMap
# via Jungle Bus : l'attribution OSM reste requise. À confirmer auprès de
# l'éditeur avant toute diffusion publique.
LICENSE_NOTE = (
    "Licence non déclarée dans le flux. Données dérivées d'OpenStreetMap "
    "(Jungle Bus) : attribution OpenStreetMap obligatoire, conditions ODbL "
    "à confirmer auprès de l'éditeur."
)

# Identifiants vérifiés lors de l'audit GTFS. Les cinq parcours ont été
# contrôlés contre `shapes.txt` le 2026-12-05 (écart arrêt↔tracé, projections
# croissantes, headsign) : aucune note de revue n'est nécessaire. Deux écarts
# de nommage subsistent dans le flux, documentés dans `docs/gtfs-import.md`.
SELECTED_LINES = {
    "06": {
        "route_id": "r5985016",
        "trips": {
            "r5985015_Mo-Su": "aller",
            "r5986717_Mo-Su": "retour",
        },
        "review_note": None,
    },
    # Anomalie de flux : l'aller annonce « Gare Abobo » mais se termine à
    # « Cité Universitaire Abobo », à 115 m de « Gare Sotra Abobo » (départ du
    # retour). Le tracé et l'ordre des arrêts sont corrects.
    "15": {
        "route_id": "r9589447",
        "trips": {
            "r9589445_Mo-Su": "aller",
            "r9589446_Mo-Su": "retour",
        },
        "review_note": None,
    },
    "91": {
        "route_id": "r10087961",
        "trips": {
            "r10213485_Mo-Su": "aller",
            "r10087879_Mo-Su": "retour",
        },
        "review_note": None,
    },
    "37": {
        "route_id": "r10173635",
        "trips": {
            "r10173634_Mo-Su": "aller",
            "r10173633_Mo-Su": "retour",
        },
        # Vérifié le 2026-12-05 : chaque arrêt est à moins de 15 m du tracé
        # `shapes.txt`, projections croissantes dans les deux sens, headsigns
        # conformes aux terminus.
        "review_note": None,
    },
    # Anomalie de flux : le retour annonce « Terminus Attecoube » mais son
    # dernier arrêt est « Terminus 04 », à 61 m de « Terminus Attécoubé »
    # (terminus de l'aller). Même lieu, deux arrêts GTFS distincts.
    "04": {
        "route_id": "r10187611",
        "trips": {
            "r10188362_Mo-Su": "aller",
            "r10186314_Mo-Su": "retour",
        },
        "review_note": None,
    },
}


# ==========================================================
# STRUCTURES
# ==========================================================


@dataclass
class GtfsFeed:
    """Contenu brut des fichiers GTFS utiles à l'import."""

    routes: list[dict]
    trips: list[dict]
    stop_times: list[dict]
    stops: list[dict]
    feed_info: dict
    path: Path


@dataclass
class PreparedImport:
    """Données validées, prêtes à être affichées ou enregistrées."""

    lines: list[dict] = field(default_factory=list)
    stop_ids: set[str] = field(default_factory=set)
    metadata: dict = field(default_factory=dict)
    path: Path | None = None

    @property
    def occurrences(self) -> int:
        return sum(
            len(direction["stops"])
            for line in self.lines
            for direction in line["directions"]
        )


# ==========================================================
# LECTURE DES FICHIERS GTFS
# ==========================================================


def read_gtfs_file(archive: zipfile.ZipFile, filename: str) -> list[dict]:
    """Lit un fichier CSV contenu dans l'archive GTFS.

    ``io.StringIO(..., newline="")`` est utilisé plutôt que ``splitlines``
    pour que les champs entre guillemets contenant des séparateurs Unicode
    ne cassent pas le découpage des lignes.
    """

    try:
        with archive.open(filename) as file:
            content = file.read().decode("utf-8-sig")
    except KeyError:
        raise ValueError(f"Le fichier {filename} est absent de l'archive GTFS.")

    return list(csv.DictReader(io.StringIO(content, newline="")))


def _resolve_gtfs_path(gtfs_path: Path | str | None = None) -> Path:
    path = Path(gtfs_path) if gtfs_path is not None else GTFS_FILE

    if not path.is_absolute():
        path = PROJECT_ROOT / path

    return path


def load_gtfs_data(gtfs_path: Path | str | None = None) -> GtfsFeed:
    """Charge les fichiers nécessaires. ``feed_info.txt`` est optionnel."""

    path = _resolve_gtfs_path(gtfs_path)

    if not path.exists():
        raise FileNotFoundError(f"Archive GTFS introuvable : {path}")

    try:
        archive = zipfile.ZipFile(path, "r")
    except zipfile.BadZipFile as error:
        raise ValueError(f"Archive GTFS illisible : {path}") from error

    with archive:
        routes = read_gtfs_file(archive, "routes.txt")
        trips = read_gtfs_file(archive, "trips.txt")
        stop_times = read_gtfs_file(archive, "stop_times.txt")
        stops = read_gtfs_file(archive, "stops.txt")

        try:
            feed_info = read_gtfs_file(archive, "feed_info.txt")
        except ValueError:
            feed_info = []

    return GtfsFeed(
        routes=routes,
        trips=trips,
        stop_times=stop_times,
        stops=stops,
        feed_info=feed_info[0] if feed_info else {},
        path=path,
    )


def _parse_gtfs_date(value: str | None) -> date | None:
    if not value:
        return None

    try:
        return datetime.strptime(value.strip(), "%Y%m%d").date()
    except (ValueError, AttributeError):
        return None


def build_metadata(feed: GtfsFeed) -> dict:
    """Métadonnées de provenance du flux, enregistrées avec les données."""

    info = feed.feed_info or {}

    return {
        "publisher_name": (info.get("feed_publisher_name") or "").strip() or "Inconnu",
        "publisher_url": (info.get("feed_publisher_url") or "").strip() or None,
        "version": (info.get("feed_version") or "").strip() or None,
        "lang": (info.get("feed_lang") or "").strip() or None,
        "start_date": _parse_gtfs_date(info.get("feed_start_date")),
        "end_date": _parse_gtfs_date(info.get("feed_end_date")),
        "license_note": LICENSE_NOTE,
        "source_path": str(feed.path),
    }


# ==========================================================
# PRÉPARATION DES DONNÉES
# ==========================================================


def prepare_import(
    gtfs_path: Path | str | None = None,
    selected_lines: dict | None = None,
) -> PreparedImport:
    """Prépare et valide les données GTFS, sans toucher à la base."""

    feed = load_gtfs_data(gtfs_path)
    selection = selected_lines if selected_lines is not None else SELECTED_LINES

    routes_by_id = {route["route_id"]: route for route in feed.routes}
    trips_by_id = {trip["trip_id"]: trip for trip in feed.trips}
    stops_by_id = {stop["stop_id"]: stop for stop in feed.stops}

    times_by_trip: dict[str, list] = defaultdict(list)

    for item in feed.stop_times:
        times_by_trip[item["trip_id"]].append(item)

    prepared_lines = []
    unique_stop_ids: set[str] = set()
    declared_directions: set[tuple[str, str]] = set()

    for code, config in selection.items():
        route_id = config["route_id"]
        route = routes_by_id.get(route_id)

        if route is None:
            raise ValueError(f"Ligne {code} introuvable : {route_id}")

        if route.get("route_short_name") != code:
            raise ValueError(f"Le code GTFS de la ligne {code} ne correspond pas.")

        prepared_directions = []

        for trip_id, direction in config["trips"].items():
            trip = trips_by_id.get(trip_id)

            if trip is None:
                raise ValueError(f"Trajet GTFS introuvable : {trip_id}")

            if trip["route_id"] != route_id:
                raise ValueError(
                    f"Le trajet {trip_id} ne correspond pas à la ligne {code}."
                )

            # Contrairement aux identifiants codés en dur, direction_id est
            # relu dans le flux : une inversion romprait l'ordre des parcours.
            direction_id = (trip.get("direction_id") or "").strip()

            if direction_id:
                expected = DIRECTION_BY_DIRECTION_ID.get(direction_id)

                if expected is None:
                    raise ValueError(
                        f"direction_id inconnu ({direction_id}) pour {trip_id}."
                    )

                if expected != direction:
                    raise ValueError(
                        f"Le trajet {trip_id} est déclaré « {expected} » dans le "
                        f"flux GTFS mais « {direction} » dans la configuration."
                    )

            occurrences = times_by_trip.get(trip_id, [])

            if not occurrences:
                raise ValueError(f"Aucun arrêt trouvé pour le trajet {trip_id}.")

            occurrences = sorted(
                occurrences,
                key=lambda item: int(item["stop_sequence"]),
            )

            sequence_numbers = [int(item["stop_sequence"]) for item in occurrences]

            if len(sequence_numbers) != len(set(sequence_numbers)):
                raise ValueError(f"Ordres d'arrêts dupliqués dans {trip_id}.")

            prepared_stops = []

            # L'ordre en base est recalculé : il ne dépend pas du premier
            # numéro de séquence du flux (0 ou 1) et reste toujours > 0.
            for stop_order, occurrence in enumerate(occurrences, start=1):
                stop_id = occurrence["stop_id"]
                stop = stops_by_id.get(stop_id)

                if stop is None:
                    raise ValueError(f"Arrêt GTFS introuvable : {stop_id}")

                try:
                    latitude = float(stop["stop_lat"])
                    longitude = float(stop["stop_lon"])
                except (ValueError, TypeError):
                    raise ValueError(f"Coordonnées invalides pour {stop_id}.")

                if not math.isfinite(latitude) or not -90 <= latitude <= 90:
                    raise ValueError(f"Latitude invalide pour {stop_id}.")

                if not math.isfinite(longitude) or not -180 <= longitude <= 180:
                    raise ValueError(f"Longitude invalide pour {stop_id}.")

                name = (stop.get("stop_name") or "").strip()

                if not name:
                    raise ValueError(f"Nom d'arrêt vide pour {stop_id}.")

                prepared_stops.append(
                    {
                        "gtfs_id": stop_id,
                        "name": name,
                        "latitude": latitude,
                        "longitude": longitude,
                        "stop_order": stop_order,
                        "gtfs_sequence": int(occurrence["stop_sequence"]),
                    }
                )

                unique_stop_ids.add(stop_id)

            key = (code, direction)

            if key in declared_directions:
                raise ValueError(
                    f"Le sens {direction} de la ligne {code} est déclaré deux fois."
                )

            declared_directions.add(key)

            prepared_directions.append(
                {
                    "direction": direction,
                    "trip_id": trip_id,
                    "stops": prepared_stops,
                }
            )

        prepared_lines.append(
            {
                "code": code,
                "gtfs_id": route_id,
                "name": route.get("route_long_name") or code,
                "review_note": config["review_note"],
                "directions": prepared_directions,
            }
        )

    return PreparedImport(
        lines=prepared_lines,
        stop_ids=unique_stop_ids,
        metadata=build_metadata(feed),
        path=feed.path,
    )


def prepare_import_data(
    gtfs_path: Path | str | None = None,
) -> tuple[list[dict], set[str]]:
    """Compatibilité : retourne ``(lignes préparées, identifiants d'arrêts)``."""

    prepared = prepare_import(gtfs_path)

    return prepared.lines, prepared.stop_ids


# ==========================================================
# AFFICHAGE DE LA SIMULATION
# ==========================================================


def display_preview(prepared: PreparedImport) -> None:
    """Affiche un aperçu sans modifier la base de données."""

    if isinstance(prepared, tuple):  # pragma: no cover - ancien appel
        prepared = PreparedImport(lines=prepared[0], stop_ids=prepared[1])

    print("\n========== SIMULATION DE L'IMPORTATION ==========\n")

    for line in prepared.lines:
        print(f"\nLIGNE {line['code']} : {line['name']}")
        print(f"GTFS ID : {line['gtfs_id']}")

        if line["review_note"]:
            print(f"ATTENTION : {line['review_note']}")

        for direction in line["directions"]:
            print(
                f"  {direction['direction'].upper()} : "
                f"{len(direction['stops'])} arrêts"
            )

    metadata = prepared.metadata or {}

    print("\n---------------------------------------")
    print(f"Lignes sélectionnées : {len(prepared.lines)}")
    print(f"Arrêts distincts GTFS : {len(prepared.stop_ids)}")
    print(f"Occurrences sur les lignes : {prepared.occurrences}")

    if metadata.get("publisher_name"):
        period = " / ".join(
            filter(
                None,
                [
                    metadata.get("start_date").isoformat()
                    if metadata.get("start_date")
                    else None,
                    metadata.get("end_date").isoformat()
                    if metadata.get("end_date")
                    else None,
                ],
            )
        )
        print(f"Source : {metadata['publisher_name']} ({period or 'période inconnue'})")

    print("---------------------------------------")

    print("\nSIMULATION TERMINÉE.")
    print("Aucune donnée n'a été enregistrée dans SQLite.")


# ==========================================================
# IMPORTATION DANS SQLITE
# ==========================================================


def _record_source(db: Session, metadata: dict | None) -> None:
    """Enregistre (ou met à jour) la provenance du flux GTFS."""

    if not metadata:
        return

    publisher = metadata.get("publisher_name") or "Inconnu"
    version = metadata.get("version")

    query = db.query(GtfsSource).filter(
        GtfsSource.feed_publisher_name == publisher
    )

    if version is None:
        query = query.filter(GtfsSource.feed_version.is_(None))
    else:
        query = query.filter(GtfsSource.feed_version == version)

    source = query.one_or_none()

    if source is None:
        source = GtfsSource(
            feed_publisher_name=publisher,
            feed_version=version,
        )
        db.add(source)

    end_date = metadata.get("end_date")

    source.feed_publisher_url = metadata.get("publisher_url")
    source.feed_lang = metadata.get("lang")
    source.feed_start_date = metadata.get("start_date")
    source.feed_end_date = end_date
    source.is_historical = end_date is not None and end_date < date.today()
    source.license_note = metadata.get("license_note")
    source.source_path = metadata.get("source_path")
    source.imported_at = datetime.now(timezone.utc)


def _apply_import(
    db: Session,
    prepared_lines: list[dict],
    *,
    replace: bool,
    metadata: dict | None,
) -> dict:
    """Écrit les données dans une transaction déjà ouverte."""

    database_lines = {}
    existing_lines = []

    # 1. Identifier les lignes existantes (par gtfs_id puis par code).
    for line_data in prepared_lines:
        line = (
            db.query(BusLine)
            .filter(BusLine.gtfs_id == line_data["gtfs_id"])
            .one_or_none()
        )

        if line is None:
            line = (
                db.query(BusLine)
                .filter(BusLine.code == line_data["code"])
                .one_or_none()
            )

        if (
            line is not None
            and line.gtfs_id is not None
            and line.gtfs_id != line_data["gtfs_id"]
        ):
            raise ValueError(
                f"Le code {line_data['code']} appartient déjà à un autre "
                "identifiant GTFS."
            )

        database_lines[line_data["code"]] = line

        if line is not None:
            existing_lines.append(line)

    # 2. Refuser un réimport silencieux : les parcours existants seraient
    #    dupliqués (violation de l'unicité ligne/sens/ordre).
    if existing_lines and not replace:
        existing_count = (
            db.query(LineStop)
            .filter(LineStop.line_id.in_([line.id for line in existing_lines]))
            .count()
        )

        if existing_count:
            raise ValueError(
                "Des parcours existent déjà pour certaines lignes. "
                "Relance avec --replace si tu souhaites les remplacer."
            )

    # 3. Créer ou actualiser les lignes.
    for line_data in prepared_lines:
        line = database_lines[line_data["code"]]

        if line is None:
            line = BusLine(
                code=line_data["code"],
                name=line_data["name"],
                gtfs_id=line_data["gtfs_id"],
            )
            db.add(line)
        else:
            line.name = line_data["name"]
            line.gtfs_id = line_data["gtfs_id"]

        # L'import est propriétaire de ces lignes : la note de revue remplace
        # la description, et disparaît si la note est retirée.
        line.description = line_data["review_note"] or None

        database_lines[line_data["code"]] = line

    db.flush()

    # 4. Remplacer les parcours existants si demandé.
    if replace and existing_lines:
        db.query(LineStop).filter(
            LineStop.line_id.in_([line.id for line in existing_lines])
        ).delete(synchronize_session=False)

    # 5. Charger les arrêts GTFS en une requête, puis les créer/actualiser.
    gtfs_stop_ids = {
        stop_data["gtfs_id"]
        for line_data in prepared_lines
        for direction_data in line_data["directions"]
        for stop_data in direction_data["stops"]
    }

    existing_stops = {}

    if gtfs_stop_ids:
        existing_stops = {
            stop.gtfs_id: stop
            for stop in db.query(Stop).filter(Stop.gtfs_id.in_(gtfs_stop_ids))
        }

    stops_by_gtfs_id = {}

    for line_data in prepared_lines:
        for direction_data in line_data["directions"]:
            for stop_data in direction_data["stops"]:
                gtfs_id = stop_data["gtfs_id"]
                stop = existing_stops.get(gtfs_id) or stops_by_gtfs_id.get(gtfs_id)

                if stop is None:
                    stop = Stop(
                        gtfs_id=gtfs_id,
                        name=stop_data["name"],
                        latitude=stop_data["latitude"],
                        longitude=stop_data["longitude"],
                    )
                    db.add(stop)
                    stops_by_gtfs_id[gtfs_id] = stop
                else:
                    stop.name = stop_data["name"]
                    stop.latitude = stop_data["latitude"]
                    stop.longitude = stop_data["longitude"]

    db.flush()

    # 6. Enregistrer les parcours.
    for line_data in prepared_lines:
        line = database_lines[line_data["code"]]

        for direction_data in line_data["directions"]:
            for stop_data in direction_data["stops"]:
                stop = stops_by_gtfs_id.get(stop_data["gtfs_id"]) or existing_stops[
                    stop_data["gtfs_id"]
                ]

                db.add(
                    LineStop(
                        line_id=line.id,
                        stop_id=stop.id,
                        stop_order=stop_data["stop_order"],
                        direction=direction_data["direction"],
                    )
                )

    db.flush()

    # 7. Nettoyer les arrêts GTFS devenus orphelins après un remplacement.
    orphans_removed = 0

    if replace:
        orphan_ids = [
            stop_id
            for (stop_id,) in (
                db.query(Stop.id)
                .outerjoin(LineStop, LineStop.stop_id == Stop.id)
                .filter(LineStop.id.is_(None), Stop.gtfs_id.is_not(None))
                .all()
            )
        ]

        if orphan_ids:
            db.query(Stop).filter(Stop.id.in_(orphan_ids)).delete(
                synchronize_session=False
            )
            orphans_removed = len(orphan_ids)

    # 8. Conserver la provenance des données.
    _record_source(db, metadata)

    return {
        "lines": len(prepared_lines),
        "stops": len(gtfs_stop_ids),
        "occurrences": sum(
            len(direction_data["stops"])
            for line_data in prepared_lines
            for direction_data in line_data["directions"]
        ),
        "orphans_removed": orphans_removed,
    }


def import_into_database(
    prepared_lines: list[dict],
    replace: bool = False,
    db: Session | None = None,
    metadata: dict | None = None,
) -> dict:
    """Enregistre lignes, arrêts et parcours dans une transaction unique.

    ``db`` permet d'injecter une session (tests). Sans session fournie, une
    session applicative est créée puis fermée. En cas d'exception, la
    transaction est annulée : aucune écriture partielle ne subsiste.
    """

    owns_session = db is None
    session = db if db is not None else SessionLocal()

    try:
        # begin_nested si l'appelant a déjà ouvert une transaction (tests) :
        # l'atomicité reste garantie par le SAVEPOINT.
        context = (
            session.begin_nested()
            if session.in_transaction()
            else session.begin()
        )

        with context:
            summary = _apply_import(
                session,
                prepared_lines,
                replace=replace,
                metadata=metadata,
            )
    finally:
        if owns_session:
            session.close()

    return summary


# ==========================================================
# POINT D'ENTRÉE
# ==========================================================


def _configure_stdout() -> None:
    """Évite un plantage d'encodage sur les consoles Windows (cp1252)."""

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass


def main() -> None:
    _configure_stdout()

    parser = argparse.ArgumentParser(
        description="Importation GTFS des cinq lignes BaBiBus-Bot."
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Enregistrer réellement les données dans SQLite.",
    )

    parser.add_argument(
        "--replace",
        action="store_true",
        help="Remplacer les parcours existants des cinq lignes.",
    )

    parser.add_argument(
        "--gtfs",
        default=None,
        help="Chemin d'une autre archive GTFS (optionnel).",
    )

    args = parser.parse_args()

    if args.replace and not args.apply:
        parser.error("--replace nécessite également --apply.")

    try:
        prepared = prepare_import(args.gtfs)

        display_preview(prepared)

        if args.apply:
            summary = import_into_database(
                prepared.lines,
                replace=args.replace,
                metadata=prepared.metadata,
            )

            print(
                f"\nIMPORTATION ENREGISTRÉE : {summary['lines']} lignes, "
                f"{summary['stops']} arrêts, {summary['occurrences']} occurrences"
                + (
                    f", {summary['orphans_removed']} arrêt(s) orphelin(s) supprimé(s)"
                    if summary["orphans_removed"]
                    else ""
                )
                + "."
            )
        else:
            print("\nMODE SIMULATION : aucune modification effectuée.")
            print(
                "Pour importer, utilise : "
                "python -m app.services.import_gtfs --apply"
            )

    except Exception as error:
        print(f"\nERREUR : {error}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
