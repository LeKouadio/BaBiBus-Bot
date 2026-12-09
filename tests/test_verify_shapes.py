"""Contrôle géographique GTFS : intégration au parcours pytest.

Les tests marqués ``requires_gtfs`` exécutent le script sur le flux réel, en
mode strict puis avec ``--allow-known``. Les tests unitaires (registre des
écarts connus, comparaison des headsigns, options) tournent même sans archive.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from scripts import verify_shapes
from scripts.verify_shapes import KNOWN_HEADSIGN_ISSUES, _headsign_matches

REAL_GTFS = Path(__file__).resolve().parents[1] / "app" / "data" / "raw" / "abidjan.zip"

requires_gtfs = pytest.mark.skipif(
    not REAL_GTFS.exists(),
    reason="archive GTFS réelle absente",
)


def run(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(
        sys,
        "argv",
        ["verify_shapes.py", "--gtfs", str(REAL_GTFS), *args],
    )
    return verify_shapes.main()


def test_les_deux_ecarts_connus_sont_les_seuls_declares():
    assert set(KNOWN_HEADSIGN_ISSUES) == {("15", "aller"), ("04", "retour")}
    assert KNOWN_HEADSIGN_ISSUES[("15", "aller")] == (
        "Gare Abobo",
        "Cité Universitaire Abobo",
    )
    assert KNOWN_HEADSIGN_ISSUES[("04", "retour")] == (
        "Terminus Attecoube",
        "Terminus 04",
    )


def test_headsign_tolere_les_variantes_de_terminus():
    # Même lieu, libellé différent : ne doit pas être signalé.
    assert _headsign_matches(
        "Yopougon Camp Militaire",
        ["Gare Sud", "Terminus 37 Camp Militaire"],
    )
    assert _headsign_matches("Aéroport", ["Gare Sud", "Terminus Aéroport"])

    # Terminus réellement différents : doivent rester signalés.
    assert not _headsign_matches("Gare Abobo", ["Gare Sud", "Cité Universitaire Abobo"])
    assert not _headsign_matches("Terminus Attecoube", ["Gare Marcory", "Terminus 04"])


def test_headsign_vide_ou_generique_refuse():
    assert not _headsign_matches("", ["Gare Sud", "Terminus Aéroport"])
    assert not _headsign_matches("Terminus", ["Gare Sud", "Terminus Aéroport"])


def test_archive_absente_retourne_1(monkeypatch, capsys, tmp_path):
    missing = tmp_path / "absent.zip"
    monkeypatch.setattr(
        sys,
        "argv",
        ["verify_shapes.py", "--gtfs", str(missing)],
    )

    assert verify_shapes.main() == 1
    assert "Archive GTFS introuvable" in capsys.readouterr().out


def test_ligne_inconnue_retourne_1(monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        ["verify_shapes.py", "--gtfs", "inutile.zip", "--line", "99"],
    )

    assert verify_shapes.main() == 1
    output = capsys.readouterr().out
    assert "Ligne(s) inconnue(s)" in output
    assert "Lignes disponibles" in output


@pytest.mark.parametrize(
    "options",
    [
        ("--max-distance", "0"),
        ("--max-distance", "-5"),
        ("--tolerance", "-1"),
    ],
)
def test_options_invalides_refusees(monkeypatch, options):
    monkeypatch.setattr(
        sys,
        "argv",
        ["verify_shapes.py", "--gtfs", "inutile.zip", *options],
    )

    with pytest.raises(SystemExit) as error:
        verify_shapes.main()

    assert error.value.code == 2


@requires_gtfs
def test_mode_strict_signale_uniquement_les_deux_ecarts_connus(monkeypatch, capsys):
    code = run(monkeypatch)

    output = capsys.readouterr().out
    failures = [line for line in output.splitlines() if "ÉCHEC" in line]

    assert code == 1
    assert len(failures) == 2
    assert "Ligne 15 aller" in failures[0] and "headsign" in failures[0]
    assert "Ligne 04 retour" in failures[1] and "headsign" in failures[1]
    assert "problème(s) détecté(s)" in output


@requires_gtfs
def test_mode_allow_known_est_exploitable_en_automatisation(monkeypatch, capsys):
    code = run(monkeypatch, "--allow-known")

    output = capsys.readouterr().out

    assert code == 0
    assert "ÉCHEC" not in output
    assert "écart de nommage connu accepté" in output
    assert "Ligne 15 aller" in output and "Ligne 04 retour" in output
    assert "Aucune anomalie inattendue détectée." in output


@requires_gtfs
def test_code_de_ligne_espace_ou_duplique_est_normalise(monkeypatch, capsys):
    code = run(monkeypatch, "--line", " 06 ", "--line", "06")

    output = capsys.readouterr().out

    assert code == 0
    assert "Lignes contrôlées : 06" in output
    assert output.count("Ligne 06 aller") == 3
