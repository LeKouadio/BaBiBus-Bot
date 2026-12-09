
import zipfile
import csv
import io
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ZIP_PATH = PROJECT_ROOT / "app" / "data" / "raw" / "abidjan.zip"

SELECTED_CODES = {"06", "15", "91", "37", "04"}


def read_gtfs(archive, filename):
    with archive.open(filename) as file:
        reader = csv.DictReader(
            io.TextIOWrapper(file, encoding="utf-8-sig")
        )
        return list(reader)


with zipfile.ZipFile(ZIP_PATH, "r") as archive:
    routes = read_gtfs(archive, "routes.txt")
    trips = read_gtfs(archive, "trips.txt")
    stop_times = read_gtfs(archive, "stop_times.txt")
    stops = read_gtfs(archive, "stops.txt")

    stops_by_id = {
        stop["stop_id"]: stop for stop in stops
    }

    trips_by_route = {}

    for trip in trips:
        trips_by_route.setdefault(
            trip["route_id"], []
        ).append(trip)

    times_by_trip = {}

    for stop_time in stop_times:
        times_by_trip.setdefault(
            stop_time["trip_id"], []
        ).append(stop_time)

    for route in routes:
        code = route["route_short_name"].strip()

        if code not in SELECTED_CODES:
            continue

        print("\n" + "=" * 60)
        print(f"LIGNE {code} : {route['route_long_name']}")
        print("Agence :", route["agency_id"])

        route_trips = trips_by_route.get(
            route["route_id"], []
        )

        for trip in route_trips:
            trip_id = trip["trip_id"]
            direction = trip["direction_id"]

            ordered_times = sorted(
                times_by_trip.get(trip_id, []),
                key=lambda item: int(item["stop_sequence"])
            )

            print("\n--------------------------------")
            print("Trajet :", trip_id)
            print("Direction GTFS :", direction)
            print("Destination :", trip.get("trip_headsign", "Non précisée"))
            print("Nombre d'arrêts :", len(ordered_times))

            for item in ordered_times:
                stop = stops_by_id.get(item["stop_id"])

                if not stop:
                    continue

                print(
                    f"{item['stop_sequence']}. "
                    f"{stop['stop_name']} | "
                    f"GPS: {stop['stop_lat']}, {stop['stop_lon']}"
                )

print("\nInspection terminée.")
