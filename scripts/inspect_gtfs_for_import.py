
import csv
import re
import zipfile
from collections import defaultdict
from pathlib import Path


# Chemin de l'archive GTFS
PROJECT_ROOT = Path(__file__).resolve().parents[1]
GTFS_FILE = PROJECT_ROOT / "app" / "data" / "raw" / "abidjan.zip"

# Les cinq lignes retenues
TARGET_LINES = {
    "06": "Aéroport / Gare Sud",
    "15": "Gare Sud / Gare Abobo",
    "91": "Adjamé Liberté / Gare Sud",
    "37": "Yopougon Camp Militaire / Gare Sud",
    "04": "Attécoubé / Gare Marcory",
}


def read_csv_from_zip(archive, filename):
    """Lit un fichier CSV directement depuis l'archive ZIP."""
    with archive.open(filename) as file:
        content = file.read().decode("utf-8-sig")

    return list(csv.DictReader(content.splitlines()))


def normalize_code(value):
    """Normalise un code de ligne : 06 devient 6."""
    digits = re.sub(r"\D", "", value or "")
    return digits.lstrip("0") or "0" if digits else ""


def main():
    if not GTFS_FILE.exists():
        print(f"ERREUR : archive introuvable : {GTFS_FILE}")
        return

    with zipfile.ZipFile(GTFS_FILE, "r") as archive:
        routes = read_csv_from_zip(archive, "routes.txt")
        trips = read_csv_from_zip(archive, "trips.txt")
        stop_times = read_csv_from_zip(archive, "stop_times.txt")
        stops = read_csv_from_zip(archive, "stops.txt")

    stops_by_id = {
        stop["stop_id"]: stop
        for stop in stops
    }

    trips_by_route = defaultdict(list)

    for trip in trips:
        trips_by_route[trip["route_id"]].append(trip)

    times_by_trip = defaultdict(list)

    for stop_time in stop_times:
        times_by_trip[stop_time["trip_id"]].append(stop_time)

    for trip_id in times_by_trip:
        times_by_trip[trip_id].sort(
            key=lambda item: int(item["stop_sequence"])
        )

    print("\n========== AUDIT DES CINQ LIGNES GTFS ==========\n")

    for code, description in TARGET_LINES.items():
        normalized_target = normalize_code(code)

        matching_routes = []

        for route in routes:
            short_name = normalize_code(route.get("route_short_name", ""))

            long_name = route.get("route_long_name", "")
            starts_with_code = bool(
                re.match(rf"^\s*0*{int(code)}\b", long_name)
            )

            if short_name == normalized_target or starts_with_code:
                matching_routes.append(route)

        print(f"\n{'=' * 65}")
        print(f"LIGNE {code} : {description}")
        print(f"{'=' * 65}")

        if not matching_routes:
            print("AUCUNE LIGNE TROUVÉE avec le code recherché.")
            continue

        for route in matching_routes:
            route_id = route["route_id"]

            print(f"\nRoute ID       : {route_id}")
            print(f"Nom court      : {route.get('route_short_name', '')}")
            print(f"Nom complet    : {route.get('route_long_name', '')}")
            print(f"Agence         : {route.get('agency_id', '')}")

            route_trips = trips_by_route.get(route_id, [])

            if not route_trips:
                print("Aucun trajet trouvé.")
                continue

            directions = defaultdict(list)

            for trip in route_trips:
                directions[trip.get("direction_id", "")].append(trip)

            for direction_id, direction_trips in sorted(directions.items()):
                print(f"\n  DIRECTION {direction_id}")
                print(f"  Nombre de trajets : {len(direction_trips)}")

                # Regrouper les trajets ayant exactement la même séquence
                sequence_groups = defaultdict(list)

                for trip in direction_trips:
                    trip_id = trip["trip_id"]

                    sequence = tuple(
                        item["stop_id"]
                        for item in times_by_trip.get(trip_id, [])
                    )

                    sequence_groups[sequence].append(trip)

                for group_number, (sequence, grouped_trips) in enumerate(
                    sequence_groups.items(), start=1
                ):
                    print(
                        f"\n  Parcours {group_number} : "
                        f"{len(sequence)} arrêts"
                    )

                    print(
                        "  Trip IDs : "
                        + ", ".join(trip["trip_id"] for trip in grouped_trips)
                    )

                    headsigns = sorted({
                        trip.get("trip_headsign", "")
                        for trip in grouped_trips
                    })

                    print(f"  Destinations : {', '.join(headsigns)}")

                    for position, stop_id in enumerate(sequence, start=1):
                        stop = stops_by_id.get(stop_id, {})

                        stop_name = stop.get(
                            "stop_name", "ARRÊT INTROUVABLE"
                        )

                        print(
                            f"    {position:02d}. {stop_name} "
                            f"[stop_id={stop_id}]"
                        )

    print("\n\n========== FIN DE L'AUDIT ==========")


if __name__ == "__main__":
    main()
