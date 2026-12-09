"""Initialisation et migration de la base BaBiBus-Bot.

Usage :
    python -m app.database.init_db

L'opération est idempotente : les tables manquantes sont créées, les tables
divergentes (contraintes, clés étrangères, index) sont reconstruites en
préservant identifiants et données, et la version du schéma est enregistrée.
Aucune donnée n'est supprimée : si une migration ne peut pas préserver une
colonne, elle est refusée.
"""

from __future__ import annotations

from sqlalchemy import Engine, inspect

from app.database.base import Base
from app.database.connection import engine as default_engine
from app.database.migrations import SCHEMA_VERSION, migrate

# Importation des modèles pour les enregistrer dans Base.metadata
from app.models import BusLine, GtfsSource, LineStop, Stop  # noqa: F401


def init_db(target_engine: Engine | None = None, *, verbose: bool = True) -> dict:
    """Crée les tables manquantes puis applique les migrations de schéma."""

    database_engine = target_engine if target_engine is not None else default_engine

    existing_tables = set(inspect(database_engine).get_table_names())

    # Création des tables inexistantes (aucune table existante n'est modifiée)
    Base.metadata.create_all(bind=database_engine)

    report = migrate(database_engine)

    if verbose:
        created = sorted(
            existing_tables.symmetric_difference(
                set(inspect(database_engine).get_table_names())
            )
        )

        if created:
            print(f"Tables créées : {', '.join(created)}")

        if report["rebuilt_tables"]:
            print(
                "Tables mises à niveau : "
                + ", ".join(report["rebuilt_tables"])
            )
        else:
            print("Schéma déjà à jour, aucune reconstruction nécessaire.")

        print(
            f"Version du schéma : {report['version']} "
            f"(attendue : {SCHEMA_VERSION})"
        )
        print("Base de données BaBiBus-Bot initialisée avec succès !")

    return report


if __name__ == "__main__":
    init_db()
