"""Initialisation de la base et migrations de schéma."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.database.init_db import init_db
from app.database.migrations import SCHEMA_VERSION, get_schema_version, migrate
from app.models import BusLine, LineStop, Stop

# Schéma historique livré avec le projet (avant migration) : pas de contrainte
# CHECK, FK stop_id en CASCADE, index uniques partiels sur gtfs_id.
LEGACY_SCHEMA = [
    """
    CREATE TABLE stops (
        id INTEGER NOT NULL,
        name VARCHAR(150) NOT NULL,
        latitude FLOAT NOT NULL,
        longitude FLOAT NOT NULL,
        description VARCHAR(255),
        gtfs_id VARCHAR(100),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE bus_lines (
        id INTEGER NOT NULL,
        gtfs_id VARCHAR(100),
        name VARCHAR(150) NOT NULL,
        code VARCHAR(50) NOT NULL,
        description VARCHAR(255),
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE TABLE line_stops (
        id INTEGER NOT NULL,
        line_id INTEGER NOT NULL,
        stop_id INTEGER NOT NULL,
        stop_order INTEGER NOT NULL,
        direction VARCHAR(10) NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT check_valid_direction CHECK (direction IN ('aller', 'retour')),
        CONSTRAINT check_positive_stop_order CHECK (stop_order > 0),
        CONSTRAINT uq_line_direction_order UNIQUE (line_id, direction, stop_order),
        FOREIGN KEY(line_id) REFERENCES bus_lines (id) ON DELETE CASCADE,
        FOREIGN KEY(stop_id) REFERENCES stops (id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX ix_stops_id ON stops (id)",
    "CREATE INDEX ix_stops_name ON stops (name)",
    "CREATE INDEX ix_bus_lines_id ON bus_lines (id)",
    "CREATE UNIQUE INDEX ix_bus_lines_code ON bus_lines (code)",
    "CREATE INDEX ix_line_stops_line_id ON line_stops (line_id)",
    "CREATE INDEX ix_line_stops_stop_id ON line_stops (stop_id)",
    "CREATE UNIQUE INDEX uq_stops_gtfs_id ON stops(gtfs_id) WHERE gtfs_id IS NOT NULL",
    "CREATE UNIQUE INDEX uq_bus_lines_gtfs_id ON bus_lines(gtfs_id) WHERE gtfs_id IS NOT NULL",
]


def _schema_snapshot(engine) -> dict:
    """DDL des tables et index, normalisé, pour comparaison."""

    with engine.connect() as connection:
        tables = connection.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'table' AND sql IS NOT NULL AND name != 'schema_version'"
        ).fetchall()
        indexes = connection.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'index' AND sql IS NOT NULL"
        ).fetchall()

    return {
        "tables": {
            name: " ".join((sql or "").split()).lower() for name, sql in tables
        },
        "indexes": {
            name: " ".join((sql or "").split()).lower() for name, sql in indexes
        },
    }


def _build_legacy_database(engine) -> None:
    with engine.begin() as connection:
        for statement in LEGACY_SCHEMA:
            connection.exec_driver_sql(statement)

        connection.exec_driver_sql(
            "INSERT INTO stops (id, name, latitude, longitude, gtfs_id) VALUES "
            "(1, 'Gare Sud', 5.30, -4.00, 'S1'), "
            "(2, 'Aéroport', 5.31, -4.01, 'S2'), "
            "(3, 'Orphelin', 5.32, -4.02, 'S3')"
        )
        connection.exec_driver_sql(
            "INSERT INTO bus_lines (id, gtfs_id, name, code) VALUES "
            "(1, 'r1', 'Ligne 06', '06')"
        )
        connection.exec_driver_sql(
            "INSERT INTO line_stops (id, line_id, stop_id, stop_order, direction) "
            "VALUES (1, 1, 1, 1, 'aller'), (2, 1, 2, 2, 'aller')"
        )


def test_base_neuve_complete(file_engine):
    init_db(file_engine, verbose=False)

    tables = set(inspect(file_engine).get_table_names())

    assert {"stops", "bus_lines", "line_stops", "gtfs_sources", "schema_version"} <= tables
    assert get_schema_version(file_engine) == SCHEMA_VERSION


def test_initialisation_idempotente(file_engine, db):
    init_db(file_engine, verbose=False)

    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=file_engine)()
    session.add(Stop(name="Gare Sud", latitude=5.3, longitude=-4.0))
    session.commit()
    session.close()

    before = _schema_snapshot(file_engine)

    report = init_db(file_engine, verbose=False)

    assert report["rebuilt_tables"] == []
    assert _schema_snapshot(file_engine) == before

    with file_engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM stops").scalar() == 1


def test_migration_preserve_donnees_et_aligne_le_schema(file_engine, tmp_path):
    _build_legacy_database(file_engine)

    # Base neuve de référence, créée séparément.
    from app.database.connection import build_engine

    fresh_engine = build_engine(f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}")
    init_db(fresh_engine, verbose=False)

    report = init_db(file_engine, verbose=False)

    assert set(report["rebuilt_tables"]) == {"stops", "bus_lines", "line_stops"}
    assert _schema_snapshot(file_engine) == _schema_snapshot(fresh_engine)

    fresh_engine.dispose()

    with file_engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM stops").scalar() == 3
        assert connection.exec_driver_sql(
            "SELECT COUNT(*) FROM line_stops"
        ).scalar() == 2
        assert connection.exec_driver_sql(
            "SELECT id, name FROM stops ORDER BY id"
        ).fetchall() == [(1, "Gare Sud"), (2, "Aéroport"), (3, "Orphelin")]

        # Un seul index unique par gtfs_id, plus d'index partiel en double.
        index_names = {
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }

    assert "uq_stops_gtfs_id" not in index_names
    assert "ix_stops_gtfs_id" in index_names
    assert "ix_stops_latitude_longitude" in index_names


def test_migration_rend_les_contraintes_effectives(file_engine):
    _build_legacy_database(file_engine)
    init_db(file_engine, verbose=False)

    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=file_engine)()

    with pytest.raises(IntegrityError):
        session.add(Stop(name="Faux", latitude=999, longitude=-4.0))
        session.flush()

    session.rollback()

    with pytest.raises(IntegrityError):
        session.delete(session.get(Stop, 1))
        session.flush()

    session.rollback()

    assert session.query(LineStop).count() == 2
    session.close()


def test_migrate_sans_table_manquante_ne_reconstruit_rien(file_engine):
    init_db(file_engine, verbose=False)

    assert migrate(file_engine)["rebuilt_tables"] == []


def test_version_enregistree(file_engine):
    init_db(file_engine, verbose=False)

    with file_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT version FROM schema_version")
        ).fetchall()

    assert rows == [(SCHEMA_VERSION,)]
