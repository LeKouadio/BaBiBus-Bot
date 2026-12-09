"""Migrations SQLite versionnées pour BaBiBus-Bot.

Le schéma de référence est celui des modèles SQLAlchemy (``Base.metadata``).
Ce module compare la base existante à ce schéma et reconstruit, en une seule
transaction, les tables qui en divergent (contraintes, clés étrangères,
index). SQLite ne permet pas d'ajouter une contrainte CHECK à une table
existante : la reconstruction est la procédure officielle recommandée.

Garanties :
- tout se déroule dans une transaction unique → un échec laisse la base
  strictement inchangée ;
- les identifiants (``id``) sont préservés ;
- le nombre de lignes est vérifié table par table ;
- ``PRAGMA foreign_key_check`` et ``PRAGMA integrity_check`` sont exécutés
  avant validation ;
- si l'ancienne table contient une colonne absente du nouveau schéma, la
  migration refuse de s'exécuter au lieu de perdre la donnée.

La version du schéma est stockée dans la table ``schema_version``.
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, inspect

from app.database.base import Base

# Version courante du schéma. À incrémenter lors d'une évolution structurante.
SCHEMA_VERSION = 1

VERSION_TABLE = "schema_version"


class MigrationError(RuntimeError):
    """Erreur de migration : la base a été laissée intacte."""


def _normalize(sql: str | None) -> str:
    """Normalise une requête DDL pour comparer deux schémas."""

    return " ".join((sql or "").split()).lower()


def target_schema() -> dict[str, dict]:
    """Construit le schéma cible depuis les modèles, hors base réelle.

    Une base SQLite en mémoire est créée avec ``Base.metadata`` puis son DDL
    est relu depuis ``sqlite_master`` : la définition de référence reste donc
    toujours exactement celle des modèles.
    """

    temporary_engine = create_engine("sqlite://")

    try:
        Base.metadata.create_all(bind=temporary_engine)

        with temporary_engine.connect() as connection:
            tables = connection.exec_driver_sql(
                "SELECT name, sql FROM sqlite_master "
                "WHERE type = 'table' AND sql IS NOT NULL"
            ).fetchall()

            indexes = connection.exec_driver_sql(
                "SELECT tbl_name, name, sql FROM sqlite_master "
                "WHERE type = 'index' AND sql IS NOT NULL"
            ).fetchall()
    finally:
        temporary_engine.dispose()

    schema: dict[str, dict] = {}

    for name, sql in tables:
        if name == VERSION_TABLE:
            continue

        schema[name] = {"create": sql, "indexes": {}}

    for table_name, index_name, sql in indexes:
        if table_name in schema:
            schema[table_name]["indexes"][index_name] = sql

    return schema


def get_schema_version(engine: Engine) -> int | None:
    """Retourne la version enregistrée, ou None si la base n'est pas versionnée."""

    inspector = inspect(engine)

    if VERSION_TABLE not in inspector.get_table_names():
        return None

    with engine.connect() as connection:
        row = connection.exec_driver_sql(
            f"SELECT version FROM {VERSION_TABLE} ORDER BY version DESC LIMIT 1"
        ).fetchone()

    return int(row[0]) if row else None


def _current_tables(engine: Engine) -> dict[str, dict]:
    """Lit le DDL réel des tables et index présents dans la base."""

    with engine.connect() as connection:
        tables = connection.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'table' AND sql IS NOT NULL"
        ).fetchall()

        indexes = connection.exec_driver_sql(
            "SELECT tbl_name, name, sql FROM sqlite_master "
            "WHERE type = 'index' AND sql IS NOT NULL"
        ).fetchall()

    existing = {}

    for name, sql in tables:
        if name == VERSION_TABLE:
            continue
        existing[name] = {"create": sql, "indexes": {}}

    for table_name, index_name, sql in indexes:
        if table_name in existing:
            existing[table_name]["indexes"][index_name] = sql

    return existing


def tables_to_rebuild(engine: Engine) -> list[str]:
    """Liste les tables dont le DDL ou les index diffèrent du schéma cible."""

    target = target_schema()
    current = _current_tables(engine)
    stale: list[str] = []

    for table_name, expected in target.items():
        actual = current.get(table_name)

        if actual is None:
            # La table sera créée par create_all ; rien à reconstruire.
            continue

        if _normalize(expected["create"]) != _normalize(actual["create"]):
            stale.append(table_name)
            continue

        expected_indexes = {
            name: _normalize(sql) for name, sql in expected["indexes"].items()
        }
        actual_indexes = {
            name: _normalize(sql) for name, sql in actual["indexes"].items()
        }

        if expected_indexes != actual_indexes:
            stale.append(table_name)

    return stale


def _column_names(cursor, table_name: str) -> list[str]:
    cursor.execute(f'PRAGMA table_info("{table_name}")')
    return [row[1] for row in cursor.fetchall()]


def _rebuild(engine: Engine, target: dict[str, dict], tables: list[str]) -> None:
    """Reconstruit les tables indiquées, en une seule transaction."""

    raw = engine.raw_connection()
    cursor = raw.cursor()

    try:
        # PRAGMA foreign_keys ne peut pas être modifié dans une transaction :
        # il est donc désactivé avant le BEGIN explicite.
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.execute("BEGIN")

        try:
            cursor.execute(
                f"CREATE TABLE IF NOT EXISTS {VERSION_TABLE} "
                "(version INTEGER NOT NULL)"
            )

            for table_name in tables:
                spec = target[table_name]
                old_columns = _column_names(cursor, table_name)

                cursor.execute(f'SELECT * FROM "{table_name}"')
                rows = cursor.fetchall()

                cursor.execute(f'DROP TABLE "{table_name}"')
                cursor.execute(spec["create"])

                for index_sql in spec["indexes"].values():
                    cursor.execute(index_sql)

                new_columns = _column_names(cursor, table_name)
                shared = [name for name in old_columns if name in new_columns]
                dropped = [name for name in old_columns if name not in new_columns]

                if dropped:
                    raise MigrationError(
                        f"La table {table_name} contient des colonnes absentes "
                        f"du nouveau schéma ({', '.join(dropped)}). "
                        "Migration refusée pour ne pas perdre de données."
                    )

                if rows:
                    columns_sql = ", ".join(f'"{name}"' for name in shared)
                    placeholders = ", ".join("?" for _ in shared)
                    cursor.executemany(
                        f'INSERT INTO "{table_name}" ({columns_sql}) '
                        f"VALUES ({placeholders})",
                        rows,
                    )

                cursor.execute(f'SELECT COUNT(*) FROM "{table_name}"')
                new_count = cursor.fetchone()[0]

                if new_count != len(rows):
                    raise MigrationError(
                        f"Nombre de lignes incohérent après reconstruction de "
                        f"{table_name} : {len(rows)} avant, {new_count} après."
                    )

            foreign_key_problems = cursor.execute(
                "PRAGMA foreign_key_check"
            ).fetchall()

            if foreign_key_problems:
                raise MigrationError(
                    "Clés étrangères invalides après migration : "
                    f"{foreign_key_problems[:5]}"
                )

            integrity = cursor.execute("PRAGMA integrity_check").fetchone()

            if not integrity or integrity[0] != "ok":
                raise MigrationError(
                    f"Vérification d'intégrité échouée : {integrity}"
                )

            cursor.execute(f"DELETE FROM {VERSION_TABLE}")
            cursor.execute(
                f"INSERT INTO {VERSION_TABLE} (version) VALUES (?)",
                (SCHEMA_VERSION,),
            )

            cursor.execute("COMMIT")

        except Exception:
            cursor.execute("ROLLBACK")
            raise

    finally:
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        except Exception:  # pragma: no cover - connexion déjà fermée
            pass

        cursor.close()
        raw.close()


def _stamp_version(engine: Engine) -> None:
    """Enregistre la version courante sans toucher aux données."""

    with engine.begin() as connection:
        connection.exec_driver_sql(
            f"CREATE TABLE IF NOT EXISTS {VERSION_TABLE} (version INTEGER NOT NULL)"
        )
        connection.exec_driver_sql(f"DELETE FROM {VERSION_TABLE}")
        connection.exec_driver_sql(
            f"INSERT INTO {VERSION_TABLE} (version) VALUES (?)",
            (SCHEMA_VERSION,),
        )


def migrate(engine: Engine) -> dict:
    """Aligne la base sur le schéma des modèles.

    Retourne un compte rendu : version courante et tables reconstruites.
    """

    target = target_schema()
    stale = tables_to_rebuild(engine)

    if stale:
        _rebuild(engine, target, stale)
    else:
        _stamp_version(engine)

    return {
        "version": SCHEMA_VERSION,
        "rebuilt_tables": stale,
    }
