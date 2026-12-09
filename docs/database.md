# Base de données et modèles

## Vue d'ensemble

| Table | Rôle |
| --- | --- |
| `stops` | arrêts physiques (nom, coordonnées, identifiant GTFS) |
| `bus_lines` | lignes commerciales (code, nom, identifiant GTFS) |
| `line_stops` | occurrence d'un arrêt dans un parcours (ligne + sens + ordre) |
| `gtfs_sources` | provenance du flux GTFS (éditeur, version, période, licence) |
| `schema_version` | version du schéma, utilisée par les migrations |

Moteur : SQLite, accès SQLAlchemy 2.x (déclaratif typé).
Chaque connexion applique `PRAGMA foreign_keys=ON`, `busy_timeout=5000`,
`journal_mode=WAL` et `synchronous=NORMAL` (`app/database/connection.py`).

## `stops`

| Colonne | Type | Contraintes |
| --- | --- | --- |
| `id` | INTEGER | clé primaire |
| `gtfs_id` | VARCHAR(100) | unique, nullable (plusieurs NULL autorisés) |
| `name` | VARCHAR(150) | NOT NULL, non vide (`length(trim(name)) > 0`) |
| `latitude` | FLOAT | NOT NULL, entre -90 et 90 |
| `longitude` | FLOAT | NOT NULL, entre -180 et 180 |
| `description` | VARCHAR(255) | nullable |

Index : `ix_stops_name`, `ix_stops_gtfs_id` (unique),
`ix_stops_latitude_longitude` (préfiltre géographique).

## `bus_lines`

| Colonne | Type | Contraintes |
| --- | --- | --- |
| `id` | INTEGER | clé primaire |
| `gtfs_id` | VARCHAR(100) | unique, nullable |
| `name` | VARCHAR(150) | NOT NULL, non vide |
| `code` | VARCHAR(50) | NOT NULL, unique, non vide |
| `description` | VARCHAR(255) | nullable (note de revue GTFS) |

## `line_stops`

| Colonne | Type | Contraintes |
| --- | --- | --- |
| `id` | INTEGER | clé primaire |
| `line_id` | INTEGER | FK → `bus_lines.id`, `ON DELETE CASCADE` |
| `stop_id` | INTEGER | FK → `stops.id`, `ON DELETE RESTRICT` |
| `stop_order` | INTEGER | NOT NULL, `> 0` |
| `direction` | VARCHAR(10) | NOT NULL, `IN ('aller', 'retour')` |

Contrainte d'unicité `uq_line_direction_order (line_id, direction, stop_order)` :
deux arrêts ne peuvent pas occuper la même position dans un même sens.
L'index de cette contrainte garantit aussi l'unicité d'un arrêt à une position
donnée ; un même arrêt peut apparaître deux fois dans un sens (boucle), à deux
positions différentes.

## Relations

```
BusLine 1 ──── n LineStop n ──── 1 Stop
```

- `BusLine.line_stops` : cascade ORM `all, delete-orphan` — supprimer une
  ligne supprime ses parcours.
- `Stop.line_stops` : `passive_deletes=True`, sans cascade. L'ORM n'émet pas
  `UPDATE stop_id = NULL` et laisse la base appliquer la règle.

## Politique de suppression d'un arrêt

Un arrêt **utilisé par au moins un parcours ne peut pas être supprimé** :
`ON DELETE RESTRICT` et `StopInUseError` via
`app.services.catalog.delete_stop`. Un `CASCADE` laisserait des trous dans
`stop_order` et fausserait l'ordre des parcours. Pour supprimer un arrêt
utilisé : retirer d'abord ses parcours (ou remplacer les parcours des lignes
concernées par un import `--replace`).

Un arrêt inutilisé se supprime librement, y compris un arrêt GTFS.

## Transactions

- Import GTFS : une transaction par exécution (`session.begin()`), rollback
  complet en cas d'erreur.
- Migrations : une transaction unique, `PRAGMA foreign_key_check` et
  `PRAGMA integrity_check` avant validation.
- API FastAPI : `get_db()` annule la transaction courante si la requête lève
  une exception, puis ferme la session.

## Schéma, versions et migrations

`app/database/init_db.py` :

1. `Base.metadata.create_all` crée uniquement les tables manquantes ;
2. `app/database/migrations.py` compare le DDL réel à celui des modèles ;
3. les tables divergentes sont reconstruites (procédure officielle SQLite pour
   ajouter des contraintes `CHECK`) ;
4. la version courante est écrite dans `schema_version`.

La migration conserve les `id`, refuse de s'exécuter si une colonne de
l'ancienne table n'existe pas dans le nouveau schéma, et vérifie le nombre de
lignes table par table. Un échec annule tout : la base reste inchangée.

Le schéma de référence est **uniquement** celui des modèles : aucun `ALTER
TABLE` ad hoc, aucun index unique en double. Une base créée par `init_db` et
une base migrée ont exactement le même schéma (vérifié par
`tests/test_database.py`).

Pour faire évoluer le schéma : modifier le modèle, incrémenter
`SCHEMA_VERSION`, lancer `python -m app.database.init_db`, puis
`pytest`. La reconstruction est automatique ; ajouter un test si l'évolution
touche des données existantes.

## Vérification d'une base

```bash
python scripts/verify_database.py
```

Contrôle en lecture seule : `integrity_check`, `foreign_key_check`, comptes
lignes/arrêts/occurrences, détail par ligne et par sens, arrêts inutilisés,
positions dupliquées, arrêts aux coordonnées invalides, version de schéma et
provenance GTFS. Code de sortie 1 si une anomalie est détectée.
