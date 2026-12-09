# BaBiBus-Bot

Chatbot permettant de localiser l'arrêt de bus le plus proche en fonction de
la position de l'utilisateur.

Ce dépôt contient le **module base de données / import GTFS / arrêts proches** :
base SQLite + SQLAlchemy, importation de cinq lignes GTFS d'Abidjan, recherche
d'arrêts proches réutilisable par le bot et par les API.

Hors périmètre de ce module : webhook WhatsApp, intégration Meta Cloud API,
gestion des conversations et moteur d'itinéraires.

## Prérequis

- Python 3.11 ou plus récent (testé avec Python 3.14.5)
- `pip`
- l'archive GTFS `app/data/raw/abidjan.zip` (fournie dans le dépôt)

## Installation

```bash
python -m venv .venv

# Windows (Git Bash / PowerShell)
.venv/Scripts/activate

# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

## Configuration

Facultative : des valeurs par défaut sont utilisées si rien n'est défini.

| Variable | Défaut | Rôle |
| --- | --- | --- |
| `BABIBUS_DB_PATH` | `babibus.db` à la racine | Chemin de la base SQLite |
| `BABIBUS_GTFS_FILE` | `app/data/raw/abidjan.zip` | Archive GTFS par défaut |

Ces variables peuvent être placées dans un fichier `.env` à la racine du
projet (déjà ignoré par git). Les chemins relatifs sont résolus depuis la
racine du projet.

## Initialiser la base

```bash
python -m app.database.init_db
```

- crée les tables manquantes ;
- met à niveau une base existante dont le schéma diverge (contraintes, clés
  étrangères, index), **dans une seule transaction et sans perdre de données** ;
- enregistre la version du schéma dans `schema_version`.

La commande est idempotente : la relancer ne change rien. La migration
reconstruit les tables si nécessaire mais préserve les `id` et vérifie le
nombre de lignes ainsi que l'intégrité avant de valider.

> Sur une base existante, faire une copie de sauvegarde avant la première
> exécution : `cp babibus.db babibus.db.bak`.

## Importer les données GTFS

```bash
# Simulation : aucune écriture, affiche lignes / arrêts / occurrences
python -m app.services.import_gtfs

# Écriture (refusée si des parcours existent déjà)
python -m app.services.import_gtfs --apply

# Remplacement des parcours des cinq lignes
python -m app.services.import_gtfs --apply --replace
```

Résultat attendu : **5 lignes, 204 arrêts distincts, 263 occurrences**.

| Ligne | `route_id` GTFS | Aller | Retour |
| --- | --- | --- | --- |
| 06 — Aéroport ↔ Gare Sud | `r5985016` | 31 | 31 |
| 15 — Gare Sud ↔ Gare Abobo | `r9589447` | 35 | 31 |
| 91 — Adjamé Liberté ↔ Gare Sud | `r10087961` | 10 | 8 |
| 37 — Yopougon Camp Militaire ↔ Gare Sud | `r10173635` | 28 | 27 |
| 04 — Terminus Attecoube ↔ Gare Marcory | `r10187611` | 32 | 30 |

L'import est transactionnel : en cas d'erreur, aucune écriture partielle ne
subsiste. `--replace` est idempotent et supprime les arrêts GTFS devenus
orphelins (les arrêts créés manuellement ne sont jamais supprimés).

## Rechercher les arrêts proches

```python
from app.database.connection import SessionLocal
from app.services.nearby_stops import find_nearby_stops, search_nearby_stops

db = SessionLocal()

# Liste simple, triée par distance
stops = find_nearby_stops(db, latitude=5.3047, longitude=-4.0103, limit=5)

# Version enrichie pour le bot / les API
result = search_nearby_stops(db, 5.3047, -4.0103, limit=5)
# {
#   "stops": [...],           # arrêts + distance + lignes desservantes
#   "radius_used": 500.0,
#   "fallback_used": False,
#   "status": "found" | "out_of_coverage" | "empty_database",
#   "database_stop_count": 204,
# }
```

Chaque arrêt contient `id`, `gtfs_id`, `name`, `latitude`, `longitude`,
`distance_meters`, `line_codes` et `lines` (code, nom, sens, position).
Voir [docs/nearby-stops.md](docs/nearby-stops.md) pour le contrat complet.

## Autres fonctions utiles

```python
from app.services.catalog import (
    get_line_by_code, list_lines, get_line_route,
    get_lines_for_stop, search_stops_by_name, delete_stop,
)
```

`delete_stop` refuse la suppression d'un arrêt utilisé par un parcours
(`StopInUseError`) : un cascade laisserait un trou dans l'ordre des parcours.

## Tests

```bash
pytest
```

Les tests utilisent une base SQLite en mémoire isolée (ou un fichier
temporaire) : `babibus.db` n'est jamais touché. Les clés étrangères sont
actives dans les tests.

Vérification d'une base réelle, en lecture seule :

```bash
python scripts/verify_database.py
python scripts/verify_database.py --db chemin/vers/une/base.db
```

## Structure

```
app/
  database/
    connection.py     # moteur SQLite, PRAGMA, sessions
    base.py           # Base déclarative
    init_db.py        # création + migration
    migrations.py     # migrations versionnées, non destructives
  models/
    stop.py           # arrêts
    bus_line.py       # lignes
    line_stop.py      # parcours (ligne, sens, ordre)
    data_source.py    # provenance du flux GTFS
  services/
    import_gtfs.py    # import GTFS transactionnel
    nearby_stops.py   # Haversine + recherche d'arrêts proches
    catalog.py        # lecture lignes/parcours/arrêts, suppression sûre
    gtfs_metadata.py  # provenance et avertissement « données historiques »
  data/raw/abidjan.zip
scripts/              # outils de diagnostic (lecture seule)
tests/                # pytest, base isolée
docs/                 # documentation détaillée
```

## Provenance et limites des données

- Source : flux GTFS **Jungle Bus** — Abidjan Transport 2021,
  version `202112291340`, période **2021-09-01 → 2022-06-01**.
  Ces données sont **historiques** : ce ne sont pas des horaires temps réel.
- Cinq lignes seulement sont importées : une position hors de leur zone
  d'influence renvoie `out_of_coverage`, pas une erreur.
- Les arrêts de même nom mais de `stop_id` différents (souvent les deux côtés
  de la voie) ne sont **pas** fusionnés ; `line_codes` les distingue.
- Licence : non déclarée dans le flux. Les données sont dérivées
  d'OpenStreetMap (Jungle Bus) : l'attribution OpenStreetMap reste requise et
  les conditions ODbL doivent être confirmées auprès de l'éditeur avant toute
  diffusion publique. La mention est stockée dans `gtfs_sources.license_note`.

## Documentation détaillée

- [Base de données et modèles](docs/database.md)
- [Importation GTFS](docs/gtfs-import.md)
- [Recherche des arrêts proches](docs/nearby-stops.md)
