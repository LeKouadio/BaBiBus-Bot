"""Couche de lecture du catalogue et suppression sécurisée d'un arrêt."""

from __future__ import annotations

import pytest

from app.services.catalog import (
    StopInUseError,
    delete_stop,
    get_line_by_code,
    get_line_route,
    get_lines_for_stop,
    list_lines,
    search_stops_by_name,
)
from tests.helpers import link, make_line, make_stop


@pytest.fixture
def sample(db):
    line = make_line(db, code="06", name="Aéroport ↔ Gare Sud")
    other = make_line(db, code="15", name="Gare Sud ↔ Gare Abobo")

    airport = make_stop(db, name="Aéroport", latitude=5.30, longitude=-4.00)
    gare_sud = make_stop(db, name="Gare Sud", latitude=5.31, longitude=-4.01)
    abobo = make_stop(db, name="Gare Abobo", latitude=5.42, longitude=-4.02)

    link(db, line, airport, 1, "aller")
    link(db, line, gare_sud, 2, "aller")
    link(db, line, gare_sud, 2, "retour")
    link(db, line, airport, 1, "retour")
    link(db, other, gare_sud, 1, "aller")
    link(db, other, abobo, 2, "aller")

    return {
        "line": line,
        "other": other,
        "airport": airport,
        "gare_sud": gare_sud,
        "abobo": abobo,
    }


def test_get_line_by_code(db, sample):
    assert get_line_by_code(db, "06").id == sample["line"].id
    assert get_line_by_code(db, "999") is None


def test_list_lines(db, sample):
    assert [line.code for line in list_lines(db)] == ["06", "15"]


def test_get_line_route_ordonnee(db, sample):
    route = get_line_route(db, "06", "aller")

    assert [stop["name"] for stop in route] == ["Aéroport", "Gare Sud"]
    assert [stop["stop_order"] for stop in route] == [1, 2]


def test_get_line_route_sens_invalide(db, sample):
    with pytest.raises(ValueError):
        get_line_route(db, "06", "detour")


def test_get_line_route_ligne_inconnue(db, sample):
    with pytest.raises(LookupError):
        get_line_route(db, "999")


def test_get_lines_for_stop(db, sample):
    lines = get_lines_for_stop(db, sample["gare_sud"].id)

    assert {(line["code"], line["direction"]) for line in lines} == {
        ("06", "aller"),
        ("06", "retour"),
        ("15", "aller"),
    }


def test_recherche_par_nom_insensible_a_la_casse(db, sample):
    results = search_stops_by_name(db, "gare")

    assert {stop.name for stop in results} == {"Gare Sud", "Gare Abobo"}


def test_recherche_par_nom_limite_et_requete_vide(db, sample):
    assert len(search_stops_by_name(db, "gare", limit=1)) == 1
    assert search_stops_by_name(db, "   ") == []

    with pytest.raises(ValueError):
        search_stops_by_name(db, "gare", limit=0)


def test_suppression_arret_inutilise(db, sample):
    lonely = make_stop(db, name="Arrêt isolé")

    delete_stop(db, lonely.id)

    assert db.get(type(lonely), lonely.id) is None


def test_suppression_arret_utilise_refusee(db, sample):
    with pytest.raises(StopInUseError) as error:
        delete_stop(db, sample["gare_sud"].id)

    assert "06" in error.value.line_codes
    assert "15" in error.value.line_codes


def test_suppression_arret_inconnu(db, sample):
    with pytest.raises(LookupError):
        delete_stop(db, 999_999)
