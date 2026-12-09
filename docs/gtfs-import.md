# Importation GTFS

## Source des données

| Élément | Valeur |
| --- | --- |
| Archive | `app/data/raw/abidjan.zip` |
| Éditeur | Jungle Bus |
| Flux | Abidjan Transport 2021 (`https://jungle-bus.github.io/AbidjanTransport2021/`) |
| Version | `202112291340` |
| Période de validité | 2021-09-01 → 2022-06-01 |
| Fichiers utilisés | `routes.txt`, `trips.txt`, `stop_times.txt`, `stops.txt`, `feed_info.txt` |
| Licence | Non déclarée dans le flux ; données dérivées d'OpenStreetMap (attribution OSM requise, ODbL à confirmer) |

Les données sont **historiques** : elles ne contiennent ni horaires temps réel
ni perturbations. `app/services/gtfs_metadata.py` expose
`get_data_warning(db)` pour que le bot puisse prévenir l'utilisateur.

## Lignes sélectionnées

La sélection est explicite dans `SELECTED_LINES` (`app/services/import_gtfs.py`) :
chaque ligne associe un code commercial à un `route_id` et à deux `trip_id`
(aller et retour). Ces identifiants ont été vérifiés sur le flux.

| Ligne | `route_id` | Trip aller | Trip retour | Aller | Retour |
| --- | --- | --- | --- | --- | --- |
| 06 | `r5985016` | `r5985015_Mo-Su` | `r5986717_Mo-Su` | 31 | 31 |
| 15 | `r9589447` | `r9589445_Mo-Su` | `r9589446_Mo-Su` | 35 | 31 |
| 91 | `r10087961` | `r10213485_Mo-Su` | `r10087879_Mo-Su` | 10 | 8 |
| 37 | `r10173635` | `r10173634_Mo-Su` | `r10173633_Mo-Su` | 28 | 27 |
| 04 | `r10187611` | `r10188362_Mo-Su` | `r10186314_Mo-Su` | 32 | 30 |

Total : **5 lignes, 204 arrêts distincts, 263 occurrences**.

## Déroulement

1. lecture des fichiers GTFS (`csv.DictReader` sur `io.StringIO(newline="")`) ;
2. résolution des `route_id` / `trip_id` / `stop_id` vers les fichiers du flux ;
3. validation (voir ci-dessous) ;
4. simulation affichée par défaut, écriture seulement avec `--apply` ;
5. écriture dans une transaction unique : lignes, arrêts, parcours, provenance.

### Validations

- la ligne existe et son `route_short_name` correspond au code attendu ;
- le trip existe et appartient bien au `route_id` de la ligne ;
- `direction_id` du flux (0 = aller, 1 = retour) correspond au sens configuré ;
- chaque trip possède des `stop_times` et ses `stop_sequence` sont uniques ;
- chaque `stop_id` existe dans `stops.txt` ;
- latitude entre -90 et 90, longitude entre -180 et 180, valeurs finies ;
- nom d'arrêt non vide après `strip()` ;
- un même sens n'est pas déclaré deux fois pour une ligne.

Toute anomalie lève une erreur **avant** la moindre écriture.

### Ordre des arrêts et sens

Les `stop_times` sont triés par `stop_sequence`, puis renumérotés de 1 à n.
L'ordre en base ne dépend donc pas du premier numéro de séquence du flux (0 ou
1 selon les producteurs) et reste toujours strictement positif, comme exigé
par `check_positive_stop_order`.

Le sens n'est pas déduit de l'ordre des arrêts : il vient de `direction_id`,
relu dans le flux et confronté à la configuration.

## Commandes

```bash
python -m app.services.import_gtfs                 # simulation, aucune écriture
python -m app.services.import_gtfs --apply         # écriture
python -m app.services.import_gtfs --apply --replace
python -m app.services.import_gtfs --gtfs autre_archive.zip   # autre archive
```

`--replace` sans `--apply` est refusé.

## Comportement de `--apply` et `--replace`

| Situation | Sans `--replace` | Avec `--replace` |
| --- | --- | --- |
| Base vide | import complet | import complet |
| Parcours déjà présents | `ValueError` : réimport refusé | parcours supprimés puis recréés |
| Lignes présentes, aucun parcours | import des parcours | import des parcours |
| Réexécution | — | idempotent (mêmes comptes) |

Points importants :

- les arrêts sont retrouvés par `gtfs_id` : un arrêt existant est mis à jour
  (nom, coordonnées), jamais dupliqué ;
- les arrêts GTFS devenus orphelins après un `--replace` sont supprimés ; les
  arrêts sans `gtfs_id` (créés manuellement) ne le sont jamais ;
- `description` d'une ligne suit `review_note` : la note est posée ou retirée ;
- la provenance du flux est enregistrée dans `gtfs_sources` (une ligne par
  éditeur + version, mise à jour si réimportée) ;
- en cas d'erreur, la transaction est annulée : compteurs et données inchangés
  (testé dans `tests/test_import_gtfs.py`).

## Anomalies connues du flux

Ces constats portent sur les données, pas sur le code. Elles ont été
confirmées le 2026-12-05 par le contrôle géographique ci-dessous.

- **Ligne 04, retour** : le dernier arrêt s'appelle « Terminus 04 »
  (`n6904171063`, 5.343797, -4.034584) alors que la destination annoncée est
  « Terminus Attecoube ». Il se trouve à **61 m** de « Terminus Attécoubé »
  (`n6905719625`, 5.3443374, -4.0344681), terminus de l'aller : c'est le même
  lieu décrit par deux arrêts GTFS distincts.
- **Ligne 15** : 35 arrêts à l'aller contre 31 au retour. L'aller se termine à
  « Cité Universitaire Abobo » (`n6474137921`, 5.4351428, -4.0144508) alors que
  la destination annoncée est « Gare Abobo » ; ce point est à **115 m** de
  « Gare Sotra Abobo » (`n6474139033`, 5.4354931, -4.0154262), d'où part le
  retour.
- **Ligne 37** : plus aucune anomalie. Le parcours a été vérifié
  géographiquement le 2026-12-05 ; la note de revue a été retirée de
  `SELECTED_LINES` et `bus_lines.description` est vide.

Ces deux incohérences (04 et 15) viennent du flux : les libellés d'arrêt et les
`trip_headsign` ne peuvent pas être corrigés par l'import sans diverger des
identifiants GTFS. Les arrêts concernés ont des `stop_id` différents et ne sont
donc pas fusionnés. La correction attendue est côté producteur (renommer
« Terminus 04 » et « Cité Universitaire Abobo », ou aligner les headsigns).
Aucune note de revue n'est posée dans `SELECTED_LINES` : la géométrie est
saine, l'écart est un problème de nommage.

## Vérification géographique des cinq lignes

Contrôle réalisé le 2026-12-05 à partir de `shapes.txt`, pour les deux sens de
chaque ligne : projection de chaque arrêt sur la polyligne du trajet, mesure de
l'écart et de l'abscisse curviligne, contrôle de la monotonie des projections et
de la cohérence entre `trip_headsign` et terminus réels.

| Ligne | Sens | Arrêts | Écart max arrêt↔tracé | Projections croissantes | Headsign ↔ terminus |
| --- | --- | --- | --- | --- | --- |
| 06 | aller | 31 | 12,6 m | oui | oui (« Gare Sud ») |
| 06 | retour | 31 | 10,6 m | oui | oui (« Aéroport ») |
| 15 | aller | 35 | 18,7 m | oui | **non** (« Gare Abobo » vs « Cité Universitaire Abobo ») |
| 15 | retour | 31 | 11,4 m | oui | oui (« Gare Sud ») |
| 91 | aller | 10 | 10,7 m | oui | oui (« Gare Sud ») |
| 91 | retour | 8 | 12,4 m | oui | oui (« Adjamé Liberté ») |
| 37 | aller | 28 | 13 m | oui | oui (« Gare Sud ») |
| 37 | retour | 27 | 10 m | oui | oui (« Yopougon Camp Militaire ») |
| 04 | aller | 32 | 15,2 m | oui | oui (« Gare Marcory ») |
| 04 | retour | 30 | 12,6 m | oui | **non** (« Terminus Attecoube » vs « Terminus 04 ») |

Aucun arrêt n'est éloigné du tracé de plus de **19 m**, et aucune projection
n'est inversée : l'ordre des `stop_sequence` suit la voirie dans les dix sens.
Les deux seuls écarts de headsign sont ceux documentés plus haut ; ils portent
sur le nom du terminus, pas sur le parcours.

### Longs intervalles entre arrêts

Les intervalles de plus de 2 km ont été contrôlés pour écarter une rupture de
séquence ou un tracé aberrant :

- **ligne 06, aller**, « 33e Arrondissement » → « Lycée Moderne de Port-Bouët » :
  2,05 km de tracé (58 segments) contre 1,82 km à vol d'oiseau. Intervalle
  normal sur un boulevard à arrêts espacés, sans auto-recouvrement du tracé.
- **ligne 91, retour**, « Commandement Supérieur » → « Adjamé Liberté » :
  3,38 km de tracé (122 segments) contre 1,97 km à vol d'oiseau. Le détour
  correspond à la voirie à sens unique du Plateau vers Adjamé, sans passage
  deux fois au même endroit (aucun auto-recouvrement à moins de 40 m).
- **ligne 37** : le saut de 4,2 km entre « 3 Caféiers » (Yopougon) et « Gare
  Nord » (Adjamé) correspond à 5,2 km (aller) et 6,0 km (retour) de voirie
  réelle décrits par 109 à 139 points de tracé, via Attécoubé, au nord de la
  baie du Banco. Recoupement externe : la ligne 37 SOTRA « Yopougon Camp
  Militaire ↔ Gare Sud » est confirmée par les répertoires de lignes, et son
  corridor est celui de la ligne 39.

### Script de contrôle

Le contrôle est rejouable avec `scripts/verify_shapes.py` (lecture seule :
il lit l'archive GTFS et ne touche ni à la base ni au disque) :

```bash
python scripts/verify_shapes.py                      # les cinq lignes
python scripts/verify_shapes.py --line 06 --line 37  # une ou plusieurs lignes
python scripts/verify_shapes.py --gtfs autre_archive.zip
python scripts/verify_shapes.py --max-distance 20 --tolerance 1
python scripts/verify_shapes.py --allow-known    # tolère les deux écarts documentés
```

| Option | Défaut | Rôle |
| --- | --- | --- |
| `--gtfs` | archive de l'import | archive GTFS à contrôler |
| `--line` | toutes | limite à un code de `SELECTED_LINES` (répétable) |
| `--max-distance` | `30` | écart maximal admis arrêt↔tracé, en mètres |
| `--tolerance` | `0.5` | recul admis des projections, en mètres |
| `--allow-known` | désactivé | tolère uniquement les deux écarts de headsign documentés |

Pour chaque sens, le script affiche l'écart maximal et l'arrêt concerné, l'état
des projections et la conformité du `trip_headsign`, avec `OK` ou `ÉCHEC`. Il
retourne **1** dès qu'une incohérence est détectée (utilisable en CI), **0**
si tout est conforme.

Les deux anomalies de nommage des lignes 15 (aller) et 04 (retour) sont
signalées par défaut. `--allow-known` les accepte explicitement, et uniquement
si le headsign **et** le terminus correspondent encore aux valeurs documentées
(`KNOWN_HEADSIGN_ISSUES`) : une correction du flux ou toute autre anomalie
reste signalée. Le mode strict et le mode `--allow-known` sont tous deux
couverts par `tests/test_verify_shapes.py`, donc exécutés par `pytest` :

```bash
python scripts/verify_shapes.py --allow-known   # code 0 sur le flux actuel
pytest -q                                      # inclut les tests du script
```

### Conclusion

Les cinq parcours sont géométriquement cohérents. Aucune note de revue n'est
nécessaire dans `SELECTED_LINES` ; `bus_lines.description` reste vide. Seules
les données de nommage de la ligne 04 (retour) et de la ligne 15 (aller)
écarts signalés ci-dessus restent à corriger côté flux.

## Ajouter une ligne

1. identifier `route_id` et les deux `trip_id` (un par sens) dans le flux ;
2. vérifier `direction_id` (0 = aller, 1 = retour) ;
3. ajouter l'entrée dans `SELECTED_LINES` ;
4. contrôler les arrêts contre `shapes.txt` avec
   `python scripts/verify_shapes.py --line CODE` ;
5. `python -m app.services.import_gtfs --apply --replace` ;
6. `python scripts/verify_database.py` puis `pytest`.
