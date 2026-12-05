"""Importation GTFS : validation, écriture, réimport et atomicité."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.models import BusLine, GtfsSource, LineStop, Stop
from app.services.import_gtfs import (
    import_into_database,
    prepare_import,
)
from app.services.gtfs_metadata import get_data_warning, get_gtfs_source
from tests.gtfs_factory import MINI_SELECTION, mini_gtfs_rows, write_gtfs_zip

REAL_GTFS = Path(__file__).resolve().parents[1] / "app" / "data" / "raw" / "abidjan.zip"


@pytest.fixture
def gtfs_path(tmp_path) -> Path:
    return write_gtfs_zip(tmp_path / "mini.zip")


@pytest.fixture
def prepared(gtfs_path):
    return prepare_import(gtfs_path, selected_lines=MINI_SELECTION)


def test_preparation_sans_ecriture(prepared, db):
    assert len(prepared.lines) == 2
    assert prepared.stop_ids == {"S1", "S2", "S3", "S4"}
    assert prepared.occurrences == 10
    assert db.query(Stop).count() == 0
    assert db.query(BusLine).count() == 0


def test_ordre_des_arrets_recalcule_depuis_la_sequence(prepared):
    line_02 = next(line for line in prepared.lines if line["code"] == "02")
    aller = next(
        direction
        for direction in line_02["directions"]
        if direction["direction"] == "aller"
    )

    assert [stop["stop_order"] for stop in aller["stops"]] == [1, 2]
    assert [stop["gtfs_sequence"] for stop in aller["stops"]] == [1, 2]


def test_directions_conservees(prepared):
    directions = {
        (line["code"], direction["direction"])
        for line in prepared.lines
        for direction in line["directions"]
    }

    assert directions == {
        ("01", "aller"),
        ("01", "retour"),
        ("02", "aller"),
        ("02", "retour"),
    }


def test_application_puis_reimport_refuse_sans_replace(prepared, db):
    summary = import_into_database(
        prepared.lines,
        db=db,
        metadata=prepared.metadata,
    )

    assert summary == {
        "lines": 2,
        "stops": 4,
        "occurrences": 10,
        "orphans_removed": 0,
    }
    assert db.query(BusLine).count() == 2
    assert db.query(Stop).count() == 4
    assert db.query(LineStop).count() == 10

    with pytest.raises(ValueError, match="--replace"):
        import_into_database(prepared.lines, db=db, metadata=prepared.metadata)

    assert db.query(LineStop).count() == 10


def test_deux_replace_sont_idempotents(prepared, db):
    import_into_database(prepared.lines, db=db, metadata=prepared.metadata)

    first = import_into_database(
        prepared.lines,
        replace=True,
        db=db,
        metadata=prepared.metadata,
    )
    second = import_into_database(
        prepared.lines,
        replace=True,
        db=db,
        metadata=prepared.metadata,
    )

    assert first == second
    assert db.query(BusLine).count() == 2
    assert db.query(Stop).count() == 4
    assert db.query(LineStop).count() == 10

    # Aucun arrêt orphelin et aucun doublon de parcours.
    orphans = (
        db.query(Stop)
        .outerjoin(LineStop, LineStop.stop_id == Stop.id)
        .filter(LineStop.id.is_(None))
        .count()
    )
    assert orphans == 0

    duplicates = (
        db.query(LineStop.line_id, LineStop.direction, LineStop.stop_order)
        .group_by(LineStop.line_id, LineStop.direction, LineStop.stop_order)
        .having(func.count() > 1)
        .all()
    )
    assert duplicates == []


def test_replace_nettoie_les_arrets_orphelins_gtfs(prepared, db):
    import_into_database(prepared.lines, db=db, metadata=prepared.metadata)

    # Arrêt venu d'un ancien flux GTFS : il devient orphelin.
    db.add(Stop(name="Arrêt obsolète", latitude=5.5, longitude=-4.5, gtfs_id="S99"))
    # Arrêt créé manuellement : il ne doit jamais être supprimé.
    db.add(Stop(name="Arrêt manuel", latitude=5.5, longitude=-4.6))
    db.flush()

    summary = import_into_database(
        prepared.lines,
        replace=True,
        db=db,
        metadata=prepared.metadata,
    )

    assert summary["orphans_removed"] == 1
    assert db.query(Stop).filter(Stop.gtfs_id == "S99").count() == 0
    assert db.query(Stop).filter(Stop.name == "Arrêt manuel").count() == 1


def test_rollback_total_en_cas_derreur(prepared, db):
    broken = copy.deepcopy(prepared.lines)
    # Deux arrêts à la même position dans le même sens : violation d'unicité.
    broken[0]["directions"][0]["stops"][1]["stop_order"] = 1

    with pytest.raises(IntegrityError):
        import_into_database(broken, db=db, metadata=prepared.metadata)

    assert db.query(BusLine).count() == 0
    assert db.query(Stop).count() == 0
    assert db.query(LineStop).count() == 0


def test_metadonnees_de_source_enregistrees(prepared, db):
    import_into_database(prepared.lines, db=db, metadata=prepared.metadata)

    source = get_gtfs_source(db)

    assert source is not None
    assert source.feed_publisher_name == "Jeu de test"
    assert source.feed_version == "v-test"
    assert source.period == "2021-09-01 → 2022-06-01"
    assert source.is_historical is True
    assert "OpenStreetMap" in source.license_note

    assert get_data_warning(db) is not None


def test_source_mise_a_jour_sans_doublon(prepared, db):
    import_into_database(prepared.lines, db=db, metadata=prepared.metadata)
    import_into_database(
        prepared.lines,
        replace=True,
        db=db,
        metadata=prepared.metadata,
    )

    assert db.query(GtfsSource).count() == 1


def test_direction_id_incoherent_refuse(tmp_path):
    rows = mini_gtfs_rows()
    for trip in rows["trips"]:
        if trip["trip_id"] == "t2":
            trip["direction_id"] = "0"

    path = write_gtfs_zip(tmp_path / "bad_direction.zip", rows)

    with pytest.raises(ValueError, match="aller"):
        prepare_import(path, selected_lines=MINI_SELECTION)


def test_code_gtfs_incoherent_refuse(tmp_path):
    rows = mini_gtfs_rows()
    rows["routes"][0]["route_short_name"] = "99"

    path = write_gtfs_zip(tmp_path / "bad_code.zip", rows)

    with pytest.raises(ValueError, match="ne correspond pas"):
        prepare_import(path, selected_lines=MINI_SELECTION)


def test_coordonnees_invalides_refusees(tmp_path):
    rows = mini_gtfs_rows()
    rows["stops"][0]["stop_lat"] = "999"

    path = write_gtfs_zip(tmp_path / "bad_lat.zip", rows)

    with pytest.raises(ValueError, match="Latitude invalide"):
        prepare_import(path, selected_lines=MINI_SELECTION)


def test_arret_gtfs_manquant_refuse(tmp_path):
    rows = mini_gtfs_rows()
    rows["stops"] = [stop for stop in rows["stops"] if stop["stop_id"] != "S4"]

    path = write_gtfs_zip(tmp_path / "missing_stop.zip", rows)

    with pytest.raises(ValueError, match="Arrêt GTFS introuvable"):
        prepare_import(path, selected_lines=MINI_SELECTION)


def test_archive_absente(tmp_path):
    with pytest.raises(FileNotFoundError):
        prepare_import(tmp_path / "inexistant.zip")


def test_archive_illisible(tmp_path):
    path = tmp_path / "corrompu.zip"
    path.write_text("ceci n'est pas un zip")

    with pytest.raises(ValueError, match="illisible"):
        prepare_import(path)


def test_fichier_gtfs_manquant(tmp_path):
    path = tmp_path / "sans_routes.zip"
    rows = mini_gtfs_rows()
    rows.pop("routes")
    write_gtfs_zip(path, rows)

    with pytest.raises(ValueError, match="routes.txt"):
        prepare_import(path)


@pytest.mark.skipif(not REAL_GTFS.exists(), reason="archive GTFS réelle absente")
def test_flux_reel_cinq_lignes_204_arrets_263_occurrences():
    prepared = prepare_import(REAL_GTFS)

    assert len(prepared.lines) == 5
    assert len(prepared.stop_ids) == 204
    assert prepared.occurrences == 263

    for line in prepared.lines:
        for direction in line["directions"]:
            orders = [stop["stop_order"] for stop in direction["stops"]]
            assert orders == list(range(1, len(orders) + 1))


@pytest.mark.skipif(not REAL_GTFS.exists(), reason="archive GTFS réelle absente")
def test_flux_reel_simulation_sans_ecriture(file_engine):
    prepared = prepare_import(REAL_GTFS)

    from sqlalchemy.orm import sessionmaker

    from app.database.init_db import init_db

    init_db(file_engine, verbose=False)

    session = sessionmaker(bind=file_engine)()

    summary = import_into_database(
        prepared.lines,
        db=session,
        metadata=prepared.metadata,
    )

    assert summary["lines"] == 5
    assert summary["stops"] == 204
    assert summary["occurrences"] == 263
    assert session.query(GtfsSource).count() == 1

    session.close()
