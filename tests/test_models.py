"""Modèles, relations et contraintes d'intégrité (FK actives)."""

from __future__ import annotations

import pytest
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.models import BusLine, LineStop, Stop
from tests.helpers import link, make_line, make_stop


def test_creation_et_relations(db):
    line = make_line(db, code="06", name="Aéroport ↔ Gare Sud", gtfs_id="r1")
    first = make_stop(db, name="Aéroport", gtfs_id="S1")
    second = make_stop(db, name="Gare Sud", gtfs_id="S2")

    association = link(db, line, first, 1)
    link(db, line, second, 2)
    db.flush()

    assert association.stop is first
    assert association.bus_line is line
    assert association in first.line_stops
    assert line.line_stops[0].stop.name == "Aéroport"
    assert second.line_stops[0].bus_line.code == "06"

    db.expire_all()
    assert db.get(BusLine, line.id).line_stops[0].stop_id == first.id


def test_suppression_ligne_cascade_ses_parcours(db):
    line = make_line(db)
    stop = make_stop(db)
    link(db, line, stop, 1)

    db.delete(line)
    db.flush()

    assert db.query(LineStop).count() == 0
    # L'arrêt n'est pas supprimé avec la ligne.
    assert db.query(Stop).count() == 1


def test_suppression_arret_utilise_refusee(db):
    line = make_line(db)
    stop = make_stop(db)
    link(db, line, stop, 1)
    db.commit()

    with pytest.raises(IntegrityError):
        db.delete(stop)
        db.flush()

    db.rollback()
    assert db.query(LineStop).count() == 1


def test_suppression_arret_inutilise_acceptee(db):
    stop = make_stop(db)
    stop_id = stop.id

    db.delete(stop)
    db.flush()

    assert db.get(Stop, stop_id) is None


def test_direction_invalide_refusee(db):
    line = make_line(db)
    stop = make_stop(db)

    with pytest.raises(IntegrityError):
        link(db, line, stop, 1, direction="detour")


def test_ordre_non_positif_refuse(db):
    line = make_line(db)
    stop = make_stop(db)

    with pytest.raises(IntegrityError):
        link(db, line, stop, 0)


def test_ordre_duplique_dans_un_meme_sens_refuse(db):
    line = make_line(db)
    first = make_stop(db, name="A")
    second = make_stop(db, name="B")

    link(db, line, first, 1)

    with pytest.raises(IntegrityError):
        link(db, line, second, 1)


def test_meme_ordre_dans_des_sens_differents_accepte(db):
    line = make_line(db)
    first = make_stop(db, name="A")
    second = make_stop(db, name="B")

    link(db, line, first, 1, direction="aller")
    link(db, line, second, 1, direction="retour")
    db.flush()

    assert db.query(LineStop).count() == 2


def test_code_ligne_unique(db):
    make_line(db, code="91")

    with pytest.raises(IntegrityError):
        make_line(db, code="91")


def test_gtfs_id_unique(db):
    make_stop(db, gtfs_id="S1")

    with pytest.raises(IntegrityError):
        make_stop(db, gtfs_id="S1")


def test_plusieurs_gtfs_id_nuls_acceptes(db):
    make_stop(db, name="Manuel 1")
    make_stop(db, name="Manuel 2")
    db.flush()

    assert db.query(Stop).count() == 2


def test_coordonnees_hors_bornes_refusees(db):
    with pytest.raises(IntegrityError):
        make_stop(db, latitude=999)

    db.rollback()

    with pytest.raises(IntegrityError):
        make_stop(db, longitude=-200)


def test_nom_vide_ou_blanc_refuse(db):
    with pytest.raises(IntegrityError):
        make_stop(db, name="")

    db.rollback()

    with pytest.raises(IntegrityError):
        make_stop(db, name="   ")

    db.rollback()

    with pytest.raises(IntegrityError):
        make_line(db, name="")

    db.rollback()

    with pytest.raises(IntegrityError):
        make_line(db, code="  ")


def test_suppression_arret_refusee_sans_detruire_les_parcours(db):
    """La FK est vérifiée par la base, pas seulement par l'ORM."""

    line = make_line(db)
    stop = make_stop(db)
    link(db, line, stop, 1)
    db.commit()

    with pytest.raises(IntegrityError):
        db.execute(
            Stop.__table__.delete().where(Stop.__table__.c.id == stop.id)
        )

    db.rollback()

    assert db.query(func.count(LineStop.id)).scalar() == 1
