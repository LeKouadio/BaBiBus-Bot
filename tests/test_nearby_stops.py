"""Recherche des arrêts proches : distance, validation, rayon, contrat."""

from __future__ import annotations

import math

import pytest

from app.models import Stop
from app.services.nearby_stops import (
    MAX_LIMIT,
    STATUS_EMPTY_DATABASE,
    STATUS_OUT_OF_COVERAGE,
    STATUS_FOUND,
    calculate_distance,
    find_nearby_stops,
    search_nearby_stops,
)
from tests.helpers import link, make_line, make_stop

LAT0 = 5.3484
LON0 = -4.0267


def add_stop(db, name, distance_meters, gtfs_id=None):
    """Arrêt placé approximativement à ``distance_meters`` au nord de LAT0."""

    latitude = LAT0 + (distance_meters / 111_000)

    return make_stop(
        db,
        name=name,
        latitude=latitude,
        longitude=LON0,
        gtfs_id=gtfs_id,
    )


# ---------------------------------------------------------------- Haversine


def test_distance_de_reference_un_degre_a_equateur():
    distance = calculate_distance(0.0, 0.0, 0.0, 1.0)

    assert distance == pytest.approx(111_194.93, abs=1.0)


def test_distance_quart_de_circonference():
    distance = calculate_distance(0.0, 0.0, 0.0, 90.0)

    assert distance == pytest.approx(10_007_543.4, abs=2.0)


def test_distance_pole_a_pole():
    distance = calculate_distance(90.0, 0.0, -90.0, 0.0)

    assert distance == pytest.approx(math.pi * 6_371_000, abs=2.0)


def test_distance_symetrique_et_nulle():
    assert calculate_distance(LAT0, LON0, LAT0, LON0) == 0.0
    assert calculate_distance(LAT0, LON0, 5.3500, -4.0280) == pytest.approx(
        calculate_distance(5.3500, -4.0280, LAT0, LON0),
        abs=1e-9,
    )


def test_distance_coordonnees_invalides():
    with pytest.raises(ValueError):
        calculate_distance(120, 0, 0, 0)

    with pytest.raises(ValueError):
        calculate_distance(0, 0, 0, "1")


# ------------------------------------------------------------------ recherche


def test_recherche_dans_500_metres(db):
    for index, distance in enumerate((100, 200, 300, 400, 450)):
        add_stop(db, f"Arrêt {index}", distance)

    add_stop(db, "Arrêt lointain", 700)

    results = find_nearby_stops(db, LAT0, LON0)

    assert len(results) == 5
    assert all(stop["distance_meters"] <= 500 for stop in results)


def test_repli_a_deux_kilometres(db):
    for distance in (100, 200, 700, 1000, 1500):
        add_stop(db, f"Arrêt {distance}", distance)

    results = find_nearby_stops(db, LAT0, LON0)

    distances = [stop["distance_meters"] for stop in results]

    assert len(results) == 5
    assert distances == sorted(distances)
    assert any(distance > 500 for distance in distances)
    assert all(distance <= 2000 for distance in distances)


def test_pas_de_repli_quand_le_rayon_suffit(db):
    for index, distance in enumerate((100, 200, 300, 400, 450)):
        add_stop(db, f"Arrêt {index}", distance)

    results = search_nearby_stops(db, LAT0, LON0)

    assert results["radius_used"] == 500
    assert results["fallback_used"] is False
    assert len(results["stops"]) == 5


def test_limite_du_nombre_de_resultats(db):
    for index in range(7):
        add_stop(db, f"Arrêt {index}", 50 + index * 30)

    assert len(find_nearby_stops(db, LAT0, LON0)) == 5
    assert len(find_nearby_stops(db, LAT0, LON0, limit=2)) == 2


def test_rayon_personnalise_filtre_les_resultats(db):
    add_stop(db, "Proche", 100)
    add_stop(db, "Loin", 400)

    results = find_nearby_stops(
        db,
        LAT0,
        LON0,
        limit=5,
        radius=250,
        fallback_radius=250,
    )

    assert [stop["name"] for stop in results] == ["Proche"]


def test_base_vide(db):
    assert find_nearby_stops(db, LAT0, LON0) == []

    enriched = search_nearby_stops(db, LAT0, LON0)

    assert enriched["stops"] == []
    assert enriched["status"] == STATUS_EMPTY_DATABASE


def test_position_hors_couverture(db):
    add_stop(db, "Gare Sud", 100)

    result = search_nearby_stops(db, 48.8566, 2.3522)  # Paris

    assert result["stops"] == []
    assert result["status"] == STATUS_OUT_OF_COVERAGE
    assert result["radius_used"] == 2000


def test_position_dans_abidjan_non_couverte(db):
    add_stop(db, "Gare Sud", 100)

    result = search_nearby_stops(db, 5.36, -3.99)  # Cocody

    assert result["stops"] == []
    assert result["status"] == STATUS_OUT_OF_COVERAGE


def test_statut_found(db):
    add_stop(db, "Gare Sud", 100)

    result = search_nearby_stops(db, LAT0, LON0)

    assert result["status"] == STATUS_FOUND
    assert result["database_stop_count"] == 1


def test_lignes_desservantes_exposees(db):
    line = make_line(db, code="06")
    stop = add_stop(db, "Gare Sud", 100, gtfs_id="S1")
    link(db, line, stop, 1, direction="aller")

    result = find_nearby_stops(db, LAT0, LON0)[0]

    assert result["line_codes"] == ["06"]
    assert result["lines"][0]["direction"] == "aller"
    assert result["gtfs_id"] == "S1"


def test_arrets_homonymes_non_fusionnes(db):
    add_stop(db, "Complexe sportif Yopougon", 100, gtfs_id="S1")
    add_stop(db, "Complexe sportif Yopougon", 120, gtfs_id="S2")

    results = find_nearby_stops(db, LAT0, LON0)

    assert len(results) == 2
    assert {stop["gtfs_id"] for stop in results} == {"S1", "S2"}


def test_classement_par_distance(db):
    add_stop(db, "C", 300)
    add_stop(db, "A", 100)
    add_stop(db, "B", 200)

    results = find_nearby_stops(db, LAT0, LON0)

    assert [stop["name"] for stop in results] == ["A", "B", "C"]


# ------------------------------------------------------------------ validation


@pytest.mark.parametrize(
    "latitude,longitude",
    [
        (120, -4.0),
        (-91, -4.0),
        (5.3, 181),
        (5.3, -181),
        (float("nan"), -4.0),
        (float("inf"), -4.0),
    ],
)
def test_coordonnees_hors_bornes(db, latitude, longitude):
    with pytest.raises(ValueError):
        find_nearby_stops(db, latitude, longitude)


@pytest.mark.parametrize("value", [None, "5.34", True, [5.34]])
def test_coordonnees_de_type_invalide(db, value):
    with pytest.raises(ValueError):
        find_nearby_stops(db, value, LON0)


@pytest.mark.parametrize("limit", [0, -1, MAX_LIMIT + 1, 2.5, True, None])
def test_limite_invalide(db, limit):
    with pytest.raises(ValueError):
        find_nearby_stops(db, LAT0, LON0, limit=limit)


def test_rayon_invalide(db):
    with pytest.raises(ValueError):
        find_nearby_stops(db, LAT0, LON0, radius=0)

    with pytest.raises(ValueError):
        find_nearby_stops(db, LAT0, LON0, radius=500, fallback_radius=100)


def test_arret_exactement_au_rayon_inclus(db):
    """Un arrêt à 500 m pile (tolérance flottante) doit être retourné."""

    latitude = LAT0 + (499.0 / 111_194.93)

    make_stop(db, name="Limite", latitude=latitude, longitude=LON0)

    results = find_nearby_stops(
        db,
        LAT0,
        LON0,
        limit=5,
        radius=500,
        fallback_radius=500,
    )

    assert [stop["name"] for stop in results] == ["Limite"]
    assert results[0]["distance_meters"] <= 500


def test_aucun_arret_ne_leve_pas_derreur(db):
    stop = Stop(name="Unique", latitude=10.0, longitude=10.0)
    db.add(stop)
    db.flush()

    assert find_nearby_stops(db, LAT0, LON0) == []
