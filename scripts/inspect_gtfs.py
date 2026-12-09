
import zipfile
import csv
from pathlib import Path
from io import TextIOWrapper

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ZIP_PATH = PROJECT_ROOT / "app" / "data" / "raw" / "abidjan.zip"

if not ZIP_PATH.exists():
    raise FileNotFoundError(
        f"Fichier introuvable : {ZIP_PATH}"
    )

with zipfile.ZipFile(ZIP_PATH, "r") as archive:

    print("\n=== FICHIERS GTFS DISPONIBLES ===")

    for filename in archive.namelist():
        print("-", filename)

    print("\n=== STRUCTURE DES FICHIERS CSV ===")

    for filename in archive.namelist():

        if filename.lower().endswith(".txt"):
            print(f"\nFichier : {filename}")

            with archive.open(filename) as file:
                reader = csv.reader(
                    TextIOWrapper(file, encoding="utf-8-sig")
                )

                headers = next(reader, [])

                print("Colonnes :", headers)

                for index, row in enumerate(reader):
                    if index == 1:
                        break
                    print("Exemple :", row)

print("\nInspection terminée.")
