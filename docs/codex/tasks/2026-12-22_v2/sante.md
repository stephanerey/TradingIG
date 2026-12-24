# Santé et expérimentation · 22 décembre 2026

Les guides locaux `codex-tradingig-storage-audit` et `codex-tradingig-paper-execution`
s'appliquent aux mesures, aux corrections et aux deux simulations. Le mandat couvre le
schéma additif V2 et la persistance des observations anonymisées. Aucun transport,
aucun ordre et aucune activation. Recette sur fichiers temporaires et Qt hors écran.
L'objectif est de relire une seule fois les événements de chaque position et de
comparer des parcours indépendants sans sélection des seuls gains ni accès au futur.

## Vérification reproductible

Depuis la racine du dépôt, ces commandes utilisent uniquement des prix et des
comptes de test. L’option `--capture` de la dernière commande accepte un nouveau
fichier PNG. La [capture vérifiée](sante.png) représente les cinq marchés simulés.

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "$env:WINDIR\Fonts"
.\.venv\Scripts\python.exe -m pytest -q tests\test_v2_health.py tests\test_v2_benchmark.py tests\test_v2_recovery.py
.\.venv\Scripts\python.exe scripts\replay_v2_health.py
```

Le 22 décembre 2026, 35 tests réussis, dont quatre consacrés à la
[restauration](restauration.md). Ruff vérifié sur les modules, scripts et tests de ce lot.
Qt 1360 × 855 inspecté visuellement, contrôles et changement de périmètre à 1280 × 800
exercés hors écran. Le rapport d’essai suivant ne contient aucun résultat IG.

### Exemple entièrement synthétique

Du 5 janvier au 6 février 2026, 25 jours ouvrés artificiels, dont deux journées sans
idée, cinq sous-jacents tournants et aucun appel GPT. Capital initial de 3 200 € par
portefeuille. Une unité au plus, point de 1 €, spread nul à l’entrée dans ce scénario,
provision de 0,5 point de glissement, 0,25 € de commission par côté et par unité,
latence minimale de 150 ms, première cotation à une seconde. Sortie à deux heures au
plus sur les ticks fournis, hors interruption. Les deux parcours ont les mêmes
hypothèses. Un coût IA fictif estimé de 0,01 € par requête donne 0,23 € au total.
Le scénario majoré multiplie les commissions et le glissement par 1,5.

| Résultat synthétique | Coûts de base | Coûts majorés |
|---|---:|---:|
| Positions avec GPT / séances observées | 19 / 25 | 19 / 25 |
| Résultat avec GPT, après frais de négociation | 163,00 € | 153,50 € |
| Résultat avec GPT, après coût IA | 162,77 € | 153,27 € |
| Technique seule | 195,00 € | 183,50 € |
| Écart apparié avant IA | −32,00 € | −30,00 € |
| Écart après IA | −32,23 € | −30,23 € |
| Gains manqués estimés sur veto explicites | 58,00 € | 57,00 € |
| Pertes évitées estimées sur veto explicites | 13,00 € | 13,50 € |

Trois refus explicites et une panne expliquent les quatre écarts d’intervention. Au
coût de base, l'opération technique pendant la panne a perdu 13 €. Le comparatif
inclut ce jour, mais cette perte n’est pas attribuée à un veto. Les deux dernières
lignes n’augmentent ni le résultat ni l’écart. Dans le test isolé demandé, un gain de
30 € et une perte de 15 € reçoivent chacun un veto. L’écart mesuré est bien de −15 €
avant IA et la journée à zéro reste appariée. Le niveau de preuve reste expérimental.

## Lecture des résultats

- Dans **Santé**, le sélecteur isole environnement, empreinte du compte et mode.
  **Filtres** propose stratégie, version, marché, sens, configuration, horizon et
  dates civiles de Paris. Les fenêtres utilisent les dernières positions closes,
  y compris les résultats incomplets. Avec plusieurs versions et sans version
  choisie, une fenêtre bornée sélectionne explicitement la version la plus récente
  dans le sélecteur. La vue depuis l’origine est consolidée. Les protections
  concernent le compte entier. La courbe et le rendement ne sont jamais imputés
  en totalité à un marché. L'intervalle de l’espérance est descriptif.
- **Positions et coûts** indique les nombres d’idées, positions, exécutions,
  dossiers incomplets et risques inconnus, les séries de pertes, les frais, le R,
  les excursions et les volumes. Le notionnel d’un remplissage est la valeur
  absolue de prix × quantité × valeur du point × change daté. Les rotations
  utilisent les capitaux propres moyens pondérés par la durée entre mesures.
  Seuls les CFD comparables entrent dans le témoin. Une mesure absente reste
  indisponible. Le spread réalisé est déjà incorporé aux prix d’exécution.
- **Idées et refus** distingue les étapes et le premier refus par idée, séance et
  EPIC. Sélectionner la ligne d’un refus pour afficher le ticket et les motifs
  secondaires au prix d’origine. Un taux élevé est un constat, jamais une
  modification automatique des seuils. Les scénarios majorés sont exclusivement
  des rejeux.
- **Expérimentation** compare les capitalisations virtuelles sur les dates de la
  fenêtre. Les journées observées sans opération comptent pour zéro. Les jours
  sans mesure sont signalés au lieu d’être ajoutés artificiellement. Les taux,
  délais, coûts IA et résultats de direction sont distincts des issues à la cible
  et au stop. Une différence de disponibilité, d’exposition ou de limites propres
  peut modifier le résultat même à avis inchangé.

## Contrats de mesure

`v2/health.py` conserve un journal SQLite V2 dédié en ajout seul, horodaté UTC.
La clé de dédoublonnage associe environnement, empreinte du compte, mode, type
d’événement et identifiant. Un contenu contradictoire est refusé. Une correction
de remplissage, frais, cotation, capital ou coût IA fournit un nouvel identifiant
et un motif à `HealthJournal.correct`. Les projections antérieures à la correction
restent reproductibles avec `events(until=...)`. Les anciennes bases restent séparées.

Un identifiant de position représente une exposition de la première exécution au
retour à zéro. Un retournement exige deux identifiants. Le prix moyen est pondéré
par les quantités. Le risque en euros se fige au prorata des remplissages d’entrée.
Si toutes les sorties ont un net attesté et que le détail des frais manque, le
poste « Solde déduit du net attesté » réconcilie le brut au net. Un changement de
devise sans change daté, une divergence de montant, un frais provisoire ou une
exécution orpheline reste signalé. Les prix de liquidation sont le BID pour une
position acheteuse et l’ASK pour une vendeuse. Les excursions incluent les sorties
partielles et les frais alors connus. Elles dépendent de la couverture des prix.

L’espérance divise le net rapproché par le nombre de résultats rapprochés, zéros
compris. Aucune perte observée ne donne pas un profit factor infini. La courbe de
valeur de part provient de la mesure de compte, sans nouvelle neutralisation des flux.
Le rapprochement de compte attend des montants `realized`, `latent_delta` et
`other_costs` couvrant la même période. Leur absence laisse l’écart non attribué
inconnu. Les coûts API ne sont pris en compte que s’ils figurent dans des
événements `api` identifiables, en euros, réels ou marqués comme estimés.

## Règles des portefeuilles virtuels

`v2/benchmark.py` n’importe aucun adaptateur d’ordres. Une expérience reste liée
à la même configuration, au même capital initial et au même délai. Le journal des
entrées horodatées permet de reconstruire les états après redémarrage. Le verrou de
l’expérience couvre les deux évaluations et les remplissages. Pour chaque branche,
le ticket du moteur commun évalue le budget propre, le coût, la taille et la
géométrie. La capacité fournie à la cotation permet de simuler un remplissage
partiel et une annulation immédiate du reliquat. Les frais sont ventilés par poste.
Une limite atteinte conserve les sorties et la collecte dans les deux branches.

Le témoin `cassure-1` compare les deux dernières clôtures BID H4 et H1 disponibles
avant la clôture M5. Les deux variations doivent avoir le même signe. La zone
utilise le maximum des hauts et le minimum des bas des quatre M15 antérieures.
Deux clôtures M5 consécutives sont nécessaires, la première du côté intérieur du
niveau franchi et la seconde strictement au-delà, vers le haut ou vers le bas.
Le stop est l’autre bord, la cible à trois distances de stop depuis la clôture.
L’entrée attend la première cotation admissible après décision et délai, dans les
cinq minutes. La sortie suit stop, cible ou deux heures. Un gap de stop est simulé
au prix de liquidation disponible et la cible au niveau prévu. Le témoin ignore
tous les niveaux GPT. L’avis n’intervient dans ses écritures que comme annotation
d’un veto reçu à temps.

L’autre branche reçoit le plan confirmé par la V2, ses niveaux et son horizon.
Seule une abstention explicite en vigueur au franchissement peut étiqueter un
candidat témoin. Un problème de format, une panne ou un avis absent sont des
cas distincts. La direction est mesurée au premier prix disponible à l’horizon,
avec au plus une minute de retard, si une référence et un sens ont été archivés.
Les changements de capital, tailles, délais, frais ou ordres non remplis empêchent
d’attribuer causalement tout écart au seul modèle.

## Validation et limites des preuves

`v2/health_validation.py` fournit les fonctions hors ligne `known`, `walk_forward`,
`trials`, `resolve`, `stressed` et `execution_differences`. Les dates de début,
apprentissage, validation, pas, période finale et fin sont explicites. Une issue
franchissant une frontière est purgée. La période finale est retournée séparément
et reste hors des essais. Un niveau non confirmé, une publication révisée plus tard
et un avis non archivé à temps sont absents à la décision. Une bougie touchant les
deux bornes est résolue sur un préfixe plus fin continu, sinon marquée ambiguë avec
stop prudent et cible en sensibilité. Le comparateur d’exécutions exige une décision,
un sens, un contrat et une phase communs. Il ne rapproche pas au hasard de deux dates.

`v2/health_review.py` gèle avant échantillon un protocole par stratégie et version,
avec référence d’espérance, tolérance, dates, minima, graine, longueur de bloc,
nombre de tirages et nombre de comparaisons. Les intervalles descriptifs par défaut
utilisent 2 000 tirages de blocs circulaires de trois séances, graine 102 et risque
bilatéral de 5 %. Les marchés d’une même séance sont rééchantillonnés ensemble.
Le protocole de surveillance ajuste le nombre de comparaisons par le nombre de
revues prévues. Sans assez de tirages, de séances, de résultats ou sans validation
indépendante référencée, aucune décision statistique favorable ou suspension
statistique n’est prise. Une espérance négative sur les vingt dernières positions
déclenche une alerte seule. Une borne supérieure ajustée de l’écart inférieure à la
tolérance négative peut verrouiller l’automate de la stratégie lors d’une revue
prévue. Le verrou reste journalisé jusqu’à une revue humaine explicite. Les
protections financières indépendantes restent prioritaires.

Aucun protocole validé, historique de témoins prospectifs, tarif API réel ni
rapprochement de DÉMO chez IG n’a été supposé. Les fonctions de validation sont
testées sur des données synthétiques. Le contrôle des paramètres de protocole et
la revue statistique sont des interfaces Python. Aucun résultat de ce lot ne
justifie une activation DÉMO ou LIVE.
