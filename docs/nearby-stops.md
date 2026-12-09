# Recherche des arrêts proches

## Contrat

### `calculate_distance(lat1, lon1, lat2, lon2) -> float`

Distance en mètres entre deux points, formule de Haversine
(rayon terrestre 6 371 000 m). Les coordonnées sont validées (type, valeurs
finies, bornes) et lèvent `ValueError` sinon.

### `find_nearby_stops(db, latitude, longitude, limit=5, radius=500, fallback_radius=2000) -> list[dict]`

Liste d'arrêts triée par distance croissante, longueur ≤ `limit`.

```python
[
    {
        "id": 12,
        "gtfs_id": "r5985016_1234",
        "name": "Gare Sud",
        "latitude": 5.3047,
        "longitude": -4.0103,
        "distance_meters": 125.3,
        "line_codes": ["06", "15"],
        "lines": [
            {"code": "06", "name": "Aéroport ↔ Gare Sud", "direction": "aller", "stop_order": 1},
            ...
        ],
    },
    ...
]
```

### `search_nearby_stops(...) -> dict`

Même recherche, avec le contexte nécessaire au bot :

```python
{
    "stops": [...],
    "radius_used": 500.0,      # rayon réellement utilisé
    "fallback_used": False,    # repli à 2 km déclenché ?
    "status": "found",         # "found" | "out_of_coverage" | "empty_database"
    "database_stop_count": 204,
}
```

| `status` | Signification |
| --- | --- |
| `found` | au moins un arrêt trouvé |
| `out_of_coverage` | aucun arrêt dans le rayon maximal : position hors de la zone des lignes importées |
| `empty_database` | la base ne contient aucun arrêt (import non effectué) |

`out_of_coverage` ne distingue pas « hors d'Abidjan » de « quartier d'Abidjan
non desservi par les cinq lignes » : la base ne le permet pas. Le message
utilisateur doit rester général (« aucune ligne couverte à proximité »).

## Algorithme

1. validation des coordonnées, de `limit` (1 à 50) et des rayons ;
2. recherche dans un rayon de 500 m ;
3. si moins de `limit` arrêts sont trouvés, élargissement à 2 km ;
4. tri par `(distance, nom, id)` puis troncature à `limit` ;
5. une requête unique joint `line_stops` + `bus_lines` pour ajouter les lignes
   desservantes aux arrêts retournés.

Chaque recherche est bornée par une boîte englobante calculée en degrés
(`radius / 111 320` pour la latitude, corrigée par `cos(latitude)` pour la
longitude). Le préfiltre SQL s'appuie sur l'index
`ix_stops_latitude_longitude` : seuls les arrêts de la zone sont chargés, et
non toute la table. La distance exacte est ensuite calculée en Python.

## Validation des entrées

| Entrée | Comportement |
| --- | --- |
| latitude hors [-90, 90] | `ValueError` |
| longitude hors [-180, 180] | `ValueError` |
| `NaN` / `inf` | `ValueError` |
| chaîne, `None`, booléen, liste | `ValueError` (message explicite) |
| `limit < 1` ou `limit > 50` | `ValueError` |
| `limit` non entier | `ValueError` |
| rayon ≤ 0 ou non numérique | `ValueError` |
| `fallback_radius < radius` | `ValueError` |

Aucun résultat n'est une situation normale : la fonction retourne `[]` (ou
`status = "out_of_coverage"`), sans lever d'exception.

## Choix et limites

- **Arrêts homonymes non fusionnés** : deux arrêts de même nom ont des `id`
  distincts (souvent les deux côtés de la voie). Les fusionner fausserait les
  parcours. `line_codes` et `directions` permettent de les distinguer à
  l'affichage.
- **Sens** : un arrêt desservi à l'aller et au retour expose les deux entrées
  dans `lines` ; c'est au bot de choisir le sens utile.
- **Antiméridien** : non géré (la zone d'Abidjan n'est pas concernée).
- **Pas de cache** : la base est locale et petite (204 arrêts) ; chaque appel
  coûte une requête préfiltrée et une requête de lignes.

## Exemple

```python
from app.database.connection import SessionLocal
from app.services.nearby_stops import search_nearby_stops

db = SessionLocal()

result = search_nearby_stops(db, 5.3047, -4.0103, limit=3)

if result["status"] == "found":
    for stop in result["stops"]:
        print(stop["name"], stop["distance_meters"], stop["line_codes"])
elif result["status"] == "out_of_coverage":
    print("Aucune ligne couverte à proximité.")
else:
    print("Base non initialisée : lancer l'import GTFS.")
```

## Réutilisation par le moteur d'itinéraires

`find_nearby_stops` renvoie l'`id` interne de l'arrêt et les lignes qui le
desservent : le moteur d'itinéraires peut enchaîner sur
`app.services.catalog.get_line_route(db, code, direction)` pour récupérer le
parcours ordonné, sans requête supplémentaire sur les arrêts.
