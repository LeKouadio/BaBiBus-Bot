"""CRUD de base et relations, sur la base de test isolée."""

from __future__ import annotations

from app.models import BusLine, LineStop, Stop
from tests.helpers import link, make_line, make_stop


def test_cycle_crud_et_relations(db):
    line = make_line(db, code="TEST-01", name="Ligne de test")
    first = make_stop(db, name="Arrêt Test 1", latitude=5.3484, longitude=-4.0267)
    second = make_stop(db, name="Arrêt Test 2", latitude=5.3500, longitude=-4.0280)
    third = make_stop(db, name="Arrêt Test 3", latitude=5.3520, longitude=-4.0300)

    association1 = link(db, line, first, 1)
    link(db, line, second, 2)
    association3 = link(db, line, third, 3)

    # READ
    assert db.get(BusLine, line.id).name == "Ligne de test"
    assert db.get(Stop, first.id).name == "Arrêt Test 1"

    # UPDATE
    line.name = "Ligne de test modifiée"
    db.flush()
    assert line.name == "Ligne de test modifiée"

    # RELATIONS
    ordered = sorted(line.line_stops, key=lambda item: item.stop_order)
    assert [item.stop.name for item in ordered] == [
        "Arrêt Test 1",
        "Arrêt Test 2",
        "Arrêt Test 3",
    ]
    assert association1.stop is first
    assert association1 in first.line_stops
    assert association1.bus_line.id == line.id

    # DELETE
    association_id = association3.id
    db.delete(association3)
    db.flush()
    assert db.get(LineStop, association_id) is None

    # ROLLBACK
    db.rollback()

    assert db.get(BusLine, line.id) is None
    assert db.query(Stop).count() == 0
