"""Vérification en lecture seule d'une base BaBiBus-Bot.

Usage :
    python scripts/verify_database.py
    python scripts/verify_database.py --db chemin/vers/babibus.db

Le script ne modifie rien. Il retourne un code de sortie 1 si une
incohérence est détectée, afin de pouvoir être utilisé en CI.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "babibus.db"


def check(connection: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """Retourne (lignes d'information, erreurs)."""

    info: list[str] = []
    errors: list[str] = []

    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    (info if integrity == "ok" else errors).append(f"integrity_check : {integrity}")

    foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()

    if foreign_keys:
        errors.append(f"foreign_key_check : {len(foreign_keys)} violation(s)")
    else:
        info.append("foreign_key_check : ok")

    tables = {
        name
        for (name,) in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }

    if "stops" not in tables:
        errors.append("La table stops est absente : base non initialisée.")
        return info, errors

    counts = {
        table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("stops", "bus_lines", "line_stops")
        if table in tables
    }

    info.append(
        f"Contenu : {counts.get('bus_lines', 0)} lignes, "
        f"{counts.get('stops', 0)} arrêts, "
        f"{counts.get('line_stops', 0)} occurrences"
    )

    per_line = connection.execute(
        """
        SELECT bus_lines.code, line_stops.direction, COUNT(*)
        FROM line_stops
        JOIN bus_lines ON bus_lines.id = line_stops.line_id
        GROUP BY bus_lines.code, line_stops.direction
        ORDER BY bus_lines.code, line_stops.direction
        """
    ).fetchall()

    if per_line:
        info.append(
            "Détail : "
            + " | ".join(f"{code} {direction} {count}" for code, direction, count in per_line)
        )

    orphans = connection.execute(
        "SELECT COUNT(*) FROM stops "
        "WHERE id NOT IN (SELECT stop_id FROM line_stops)"
    ).fetchone()[0]

    (info if orphans == 0 else errors).append(
        f"Arrêts inutilisés : {orphans}"
    )

    duplicate_orders = connection.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT line_id, direction, stop_order
            FROM line_stops
            GROUP BY line_id, direction, stop_order
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]

    (info if duplicate_orders == 0 else errors).append(
        f"Positions dupliquées : {duplicate_orders}"
    )

    invalid = connection.execute(
        "SELECT COUNT(*) FROM stops "
        "WHERE latitude < -90 OR latitude > 90 "
        "OR longitude < -180 OR longitude > 180 "
        "OR length(trim(name)) = 0"
    ).fetchone()[0]

    (info if invalid == 0 else errors).append(f"Arrêts invalides : {invalid}")

    if "schema_version" in tables:
        version = connection.execute(
            "SELECT version FROM schema_version ORDER BY version DESC LIMIT 1"
        ).fetchone()
        info.append(f"Version de schéma : {version[0] if version else 'inconnue'}")
    else:
        errors.append("Table schema_version absente : lancer init_db.")

    if "gtfs_sources" in tables:
        sources = connection.execute(
            "SELECT feed_publisher_name, feed_version, feed_start_date, feed_end_date "
            "FROM gtfs_sources ORDER BY imported_at DESC LIMIT 1"
        ).fetchone()

        if sources:
            info.append(
                f"Source GTFS : {sources[0]} {sources[1] or '(sans version)'} "
                f"[{sources[2] or '?'} → {sources[3] or '?'}]"
            )
        else:
            errors.append("Aucune provenance GTFS enregistrée (réimporter).")
    else:
        errors.append("Table gtfs_sources absente : lancer init_db.")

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
    parser.add_argument("--db", default=str(DEFAULT_DB), help="Chemin de la base.")
    args = parser.parse_args()

    path = Path(args.db)

    if not path.exists():
        print(f"Base introuvable : {path}")
        return 1

    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)

    try:
        info, errors = check(connection)
    finally:
        connection.close()

    print(f"Base vérifiée (lecture seule) : {path}")

    for line in info:
        print(f"  OK   {line}")

    for line in errors:
        print(f"  ÉCHEC {line}")

    if errors:
        print(f"\n{len(errors)} problème(s) détecté(s).")
        return 1

    print("\nAucune anomalie détectée.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
