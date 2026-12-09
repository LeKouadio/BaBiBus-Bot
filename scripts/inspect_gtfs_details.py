
import zipfile
import csv
import io
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ZIP_PATH = PROJECT_ROOT / "app" / "data" / "raw" / "abidjan.zip"


def read_gtfs(archive, filename):
    with archive.open(filename) as file:
        reader = csv.DictReader(
            io.TextIOWrapper(file, encoding="utf-8-sig")
        )
        return list(reader)


with zipfile.ZipFile(ZIP_PATH, "r") as archive:

    routes = read_gtfs(archive, "routes.txt")
    trips = read_gtfs(archive, "trips.txt")

    trips_by_route = {}

    for trip in trips:
        trips_by_route.setdefault(
            trip["route_id"], []
        ).append(trip)

    print("\n=== LIGNES AVEC UN CODE COMMERCIAL ===")

    candidates = []

    for route in routes:
        short_name = route["route_short_name"].strip()
        long_name = route["route_long_name"].strip()

        name_lower = long_name.lower()

        if (
            short_name
            and "gbaka" not in name_lower
            and "woro woro" not in name_lower
        ):
            candidates.append(route)

    print("Nombre de lignes candidates :", len(candidates))

    for route in candidates:
        route_id = route["route_id"]

        print("\n--------------------------------")
        print("ID :", route_id)
        print("Code :", route["route_short_name"])
        print("Nom :", route["route_long_name"])
        print("Type GTFS :", route["route_type"])
        print("Agence :", route["agency_id"])
        print("Nombre de trajets :", len(
            trips_by_route.get(route_id, [])
        ))

print("\nIdentification terminée.")
