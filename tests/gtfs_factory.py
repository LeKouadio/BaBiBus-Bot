"""Archive GTFS miniature, générée à la volée pour les tests."""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

# Deux lignes, deux sens chacune, quatre arrêts partagés.
# Les séquences de la ligne 02 commencent à 1 (et non 0) pour vérifier que
# l'ordre en base ne dépend pas du premier numéro de séquence du flux.
MINI_SELECTION = {
    "01": {
        "route_id": "r1",
        "trips": {"t1": "aller", "t2": "retour"},
        "review_note": None,
    },
    "02": {
        "route_id": "r2",
        "trips": {"t3": "aller", "t4": "retour"},
        "review_note": "Note de revue de test.",
    },
}


def mini_gtfs_rows() -> dict[str, list[dict]]:
    return {
        "routes": [
            {
                "route_id": "r1",
                "agency_id": "test",
                "route_short_name": "01",
                "route_long_name": "Ligne 01 test",
                "route_type": "3",
            },
            {
                "route_id": "r2",
                "agency_id": "test",
                "route_short_name": "02",
                "route_long_name": "Ligne 02 test",
                "route_type": "3",
            },
        ],
        "trips": [
            {
                "route_id": "r1",
                "service_id": "Mo-Su",
                "trip_id": "t1",
                "direction_id": "0",
                "trip_headsign": "Terminus C",
            },
            {
                "route_id": "r1",
                "service_id": "Mo-Su",
                "trip_id": "t2",
                "direction_id": "1",
                "trip_headsign": "Terminus A",
            },
            {
                "route_id": "r2",
                "service_id": "Mo-Su",
                "trip_id": "t3",
                "direction_id": "0",
                "trip_headsign": "Terminus D",
            },
            {
                "route_id": "r2",
                "service_id": "Mo-Su",
                "trip_id": "t4",
                "direction_id": "1",
                "trip_headsign": "Arrêt B",
            },
        ],
        "stop_times": [
            {"trip_id": "t1", "stop_id": "S1", "stop_sequence": "0"},
            {"trip_id": "t1", "stop_id": "S2", "stop_sequence": "1"},
            {"trip_id": "t1", "stop_id": "S3", "stop_sequence": "2"},
            {"trip_id": "t2", "stop_id": "S3", "stop_sequence": "0"},
            {"trip_id": "t2", "stop_id": "S2", "stop_sequence": "1"},
            {"trip_id": "t2", "stop_id": "S1", "stop_sequence": "2"},
            {"trip_id": "t3", "stop_id": "S2", "stop_sequence": "1"},
            {"trip_id": "t3", "stop_id": "S4", "stop_sequence": "2"},
            {"trip_id": "t4", "stop_id": "S4", "stop_sequence": "1"},
            {"trip_id": "t4", "stop_id": "S2", "stop_sequence": "2"},
        ],
        "stops": [
            {
                "stop_id": "S1",
                "stop_name": "Terminus A",
                "stop_lat": "5.3000",
                "stop_lon": "-4.0000",
            },
            {
                "stop_id": "S2",
                "stop_name": "Arrêt B",
                "stop_lat": "5.3100",
                "stop_lon": "-4.0100",
            },
            {
                "stop_id": "S3",
                "stop_name": "Terminus C",
                "stop_lat": "5.3200",
                "stop_lon": "-4.0200",
            },
            {
                "stop_id": "S4",
                "stop_name": "Terminus D",
                "stop_lat": "5.3300",
                "stop_lon": "-4.0300",
            },
        ],
        "feed_info": [
            {
                "feed_publisher_name": "Jeu de test",
                "feed_publisher_url": "https://example.org",
                "feed_lang": "fr",
                "feed_start_date": "20210901",
                "feed_end_date": "20220601",
                "feed_version": "v-test",
            }
        ],
    }


def write_gtfs_zip(path: Path, rows: dict[str, list[dict]] | None = None) -> Path:
    """Écrit une archive GTFS à partir des lignes fournies."""

    rows = rows if rows is not None else mini_gtfs_rows()

    with zipfile.ZipFile(path, "w") as archive:
        for name, file_rows in rows.items():
            if not file_rows:
                continue

            buffer = io.StringIO(newline="")
            writer = csv.DictWriter(
                buffer,
                fieldnames=list(file_rows[0].keys()),
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(file_rows)

            archive.writestr(f"{name}.txt", buffer.getvalue())

    return path
