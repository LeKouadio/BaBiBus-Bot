"""Constructeurs d'objets partagés par les tests."""

from __future__ import annotations

from app.models import BusLine, LineStop, Stop


def make_line(db, code="01", name="Ligne de test", gtfs_id=None):
    line = BusLine(code=code, name=name, gtfs_id=gtfs_id)
    db.add(line)
    db.flush()
    return line


def make_stop(db, name="Arrêt", latitude=5.3484, longitude=-4.0267, gtfs_id=None):
    stop = Stop(
        name=name,
        latitude=latitude,
        longitude=longitude,
        gtfs_id=gtfs_id,
    )
    db.add(stop)
    db.flush()
    return stop


def link(db, line, stop, stop_order, direction="aller"):
    association = LineStop(
        line_id=line.id,
        stop_id=stop.id,
        stop_order=stop_order,
        direction=direction,
    )
    db.add(association)
    db.flush()
    return association
