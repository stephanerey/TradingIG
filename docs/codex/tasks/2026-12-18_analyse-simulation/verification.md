# TradingIG · Analyse des cinq marchés et passage à la simulation

**Recette locale du 18 décembre 2026** sur la branche `docs/gui-v2-prd`. Point de départ vérifié `3f8faf93`, avec le [diagnostic précédent](../../../TradingIG_Diagnostic_20261217.md) du code `a875955b`. Il n’y avait pas de commit ultérieur ni de modification locale à l’ouverture du lot. Cette recette précède la [publication du 18 décembre](../../../TradingIG_Diagnostic_20261218.md).

**Le parcours aboutit à un brouillon sur chacun des cinq marchés dans le contrôle positif. Sur les données du 17 décembre, aucun des 56 premiers passages actifs ne permet de démontrer un ticket admissible.** Les deux observations portent sur des jeux de données différents. Les tests ne valident ni la rentabilité d’une stratégie, ni des tarifs réels inconnus, ni le passage d’un ordre à IG.

## Lire une fiche depuis l’espace de travail

Choisir **Favoris**, puis une ligne et **Analyse TradingIG**. Le haut de la fiche présente la structure technique ou l’avis daté, les cours, la zone, la condition de confirmation, la cible et l’invalidation. Si deux conditions sont requises, vérifier le retour dans la zone **et** la clôture M1. La suite indique les coûts du contrat choisi, les informations manquantes, l’état de la simulation et les derniers épisodes. **Marchés analysés** donne aussi accès aux références hors favoris. Les informations complémentaires défilent dans la fiche.

- [Bureau avec cinq simulations sur contrats fictifs](bureau.png) et [extrait de leurs tickets](simulations.json). Le compteur des propositions Scanner reste à zéro dans cette recette isolée. La fenêtre Qt de test reçoit des bougies, des cours et une veille contrôlés, sans session externe. Les libellés de flux, de sources, de compte et de modèle sur les captures viennent des doublures.
- [Favori Nasdaq IEN](favourites-panel.png) dans l’essai séparé à quatre favoris. Chaque fiche texte liée dans le tableau ci-dessous reproduit le contenu du panneau défilant. Le jeu alimente les bougies BID des Plans directement, sans alimenter le graphique MID.
- [Refus au prix après élargissement du spread](plans-refus.png) et [échec de recherche avec technique consultable](echec-ia.png). Un brouillon historique ne constitue pas un ticket actif.

## Avant et après

| Avant | Maintenant | Vérification |
|---|---|---|
| L’absence de candidat au classement masquait l’intérêt d’un scénario. | Une fiche par marché et le détail du contrat exact restent visibles. Le Scanner garde son circuit d’exécution. | Cinq marchés, quatre favoris, zéro demande IA dans le cas technique. |
| Le prix affiché et la date du signal pouvaient être confondus. | Cours, clôture, évaluation, sens des prix et coût à la cible se lisent séparément selon les preuves présentes. | France 40 à 22 h 52 puis 22 h 53. |
| Une erreur de devise masquait une autre étape de qualification. | Les qualifications compte et native sont distinctes. Le diagnostic suit la demande de paire, sa découverte, la réception, la fraîcheur et la compatibilité. | [Scanner CFD et change](scanner-cfd.md) et [extraits du journal](scanner-cfd.json). |
| Le rendu pouvait déterminer quand chiffrer un plan. | Le contrôleur évalue localement chaque activation, y compris sans panneau Qt. Le journal conserve la première décision par épisode. | Achat et vente, redémarrage, cotation manquante, sortie et retour en zone, refus ultérieur. |
| Une réponse tardive pouvait réarmer une zone. | Départ et retour contrôlent le contrat, le sens et la même structure valide. L’avis expiré reste lisible sans alerte. | [Test de l’annexe et chronologie](ia.md). |
| Les classifications pouvaient consommer le budget des comparaisons. | Créneaux UTC optionnels, budget partagé, bilan daté et motif de report. | Quatre cycles de deux requêtes simulées et deux classifications sur un plafond de dix. Aucune préférence utilisateur changée. |

## Quatre favoris et une référence supplémentaire

| Marché | Constat et limite | Vérification indépendante |
|---|---|---|
| [France 40 IMF](card-france.txt) | Le 17 à 22 h 52 min 03 s à Paris, la vente classée **72,06** a un gain brut prudent de **1,901630 point**. Un spread de **4,00** suffit à rendre la cible déficitaire. | [Rejeu chiffré](cases.json) et test d’affichage avec prix actualisé. Le jeu de la fiche texte est fictif et distinct de ce rejeu. |
| [US Tech 100 IEN](card-ien.txt) | Dans l’archive, premier champ non attesté du produit, `instrument_type`. La fiche IG originale manque. Les 262 signaux ont un coût incomplet. Les 102 classements candidats de la fixture antérieure supposent un contrat et un change fictifs. | [Panneau Scanner](scanner-ien.png). Sur une fiche fictive avec défaut USD explicitement faux, `instrument.currencies[].isDefault` échoue même si EUR/USD est reçu. Ce scénario ne prouve pas la valeur renvoyée par IG. Aucun niveau IFD importé. |
| [Or Spot CEF](card-gold.txt) | Le type observé est `CURRENCIES`. Un barème matières premières ne justifie pas le tarif de ce contrat. | Type conservé dans la recette, frais incomplets, aucun coût nul présumé. |
| [Pétrole FWE3](card-fwe3.txt) | L’échéance `JAN-27` requiert une échelle et un tarif adaptés. | Structure FWE3 indépendante d’UEF. Un facteur d’échelle incorrect est détecté. Même à l’échelle correcte, le tarif du comptant ne suffit pas. |
| Allemagne 40 IFMM | Cinquième référence, hors des quatre favoris observés. | Manque de couverture BCE étudié séparément du tarif et du suivi du contrat. |

### France 40 et Nasdaq avant généralisation

Sur le France 40, la clôture BID de **8 067,60** à 22 h 52 donne un ATR 14 M1 de **1,000857921909844290650837399**. Entrée prudente BID 8 067,499914. Cible technique BID 8 065,598284, soit rachat ASK 8 069,598284 à spread constant. Stop technique BID 8 068,600858, soit ASK 8 072,600858. La commission aller-retour tracée est nulle. Le solde à la cible vaut **−2,098370 points avant glissement**. La nouvelle évaluation à 22 h 53 min 04 s, BID 8 068,50, n’a plus de direction. L’heure de réception de chaque bougie est connue, celle du tick d’origine manque.

Le test de fiche IEN place le BID à 1 004,00 pour une zone 1 000,00–1 002,25. Il reste 1,75 point jusqu’à la zone. La clôture de confirmation manque également. L’invalidation vaut 991,00 et la cible 1 009,00. Ces niveaux proviennent uniquement des bougies fictives IEN. Une absence de prix exploitable ou de tarif bloque le chiffrage monétaire sans effacer cette lecture.

## Démonstration fonctionnelle des Plans

1. Le [scénario Qt à cinq marchés](../../../../tests/integration/test_market_plans_five.py) charge des historiques synthétiques, des contrats EUR de contrôle, le calendrier, le flux et deux réponses locales jouant la recherche et la synthèse. Le modèle et les sources sont simulés. Aucune candidature Scanner n’est injectée.
2. Chaque hypothèse attend une cotation postérieure à la réponse. Le retour en zone confirmé à 07 h 41 UTC donne un brouillon IA vérifié pour chaque marché. Le journal distingue l’origine technique et l’origine IA, qui peuvent coexister. La fiche ne présente qu’un scénario principal.
3. Exemple France 40 fictif, vente de 1 à 8 009,30, stop 8 020,39 et limite 7 968,50. Perte estimée 11,44 EUR, gain net estimé 40,45 EUR. Sont inclus 1,00 EUR de spread par les prix d’exécution, 0,00 EUR de commission justifiée dans le jeu, 0,20 EUR de glissement et 0,25 EUR de financement. Couverture inconnue, aucun knock-out sur ce CFD. L’achat se fait à l’ASK et la vente au BID. Les sorties suivent le côté opposé.
4. Sans couverture du calendrier pétrole, la simulation refuse ce marché. Quand le spread passe à 20 points, les cinq scénarios sont écartés au prix. Les brouillons antérieurs restent historiques. À l’expiration, disparition de la priorité, du déclencheur et du ticket courant.
5. Le [contrôle sans panneau](../../../../tests/unit/test_plan_activations.py) exerce le même calcul pur. La première évaluation est conservée à travers les rafraîchissements et la réouverture de la base. L’identité combine la portée pseudonymisée du compte, le jour UTC de création de la structure, le contrat, le plan, son origine, le sens et le numéro d’activation. Les prix peuvent réévaluer la fiche pendant le même épisode. Une sortie et un nouveau retour peuvent produire un deuxième épisode avec son propre motif de rejet.

**Portée du ticket.** Les Plans utilisent le portefeuille local isolé et un CFD exact vérifié dans la même devise que ce portefeuille. Une paire EUR/USD utilisable pour le Scanner ne lève pas cette condition. Un produit à échéance, une barrière ou une devise non prise en charge restent documentés sans ticket CFD de substitution. Une marge absente reste inconnue. Les brouillons ne créent ni position, ni réservation de capital, ni droit d’exécution. Aucune fonction LIVE ajoutée ou activée.

## Données enregistrées et résultats de simulation expérimentale

Le [rapport de rejeu](replay.md) donne les règles fixées avant calcul, le détail par contrat, les non-entrées par cause, les sorties, les moyennes par opération et par séance, les pertes cumulées depuis un sommet et la couverture.

- [56 premières activations distinctes](activations.json) le 17 décembre. Parmi les 39 refus documentés, 22 ont une veille sans direction qualifiée, 7 un marché en modification seule, 7 un risque événementiel non qualifié et 3 une structure M5 insuffisante. Pour les 17 autres, l’archive ne suffit pas à vérifier le contrat suivi, ses conditions et le portefeuille à cet instant. Aucun remplacement par les données actuelles. Les 639 retours sont comptés séparément.
- [Étude des sorties](timeframes.json) du 8 au 17 décembre sur 47 202 paires M1 retenues. Sur 1 388 instants communs, 16 sorties M1, 92 M5 et 197 M15. Résultat moyen par sortie en unités de risque initial respectivement **−0,4461**, **−0,2498**, **−0,1544**. Onze entrées sans sortie observable et aucun double contact sur cette comparaison. Les coûts expérimentaux et les tailles normalisées restent hypothétiques. La période est courte et le résultat n’établit aucune supériorité. Aucun changement de résolution du Scanner.
- [Archive PRICE distincte](price.json). Aucune paire historique exacte pour IEN ou FWE3 permettant de leur attribuer ces résultats. Le contrôle synthétique de 390 minutes IEN vérifie l’agrégation et les indicateurs, sans entrée. Le prochain chargement normal DÉMO peut enregistrer les champs publics sur liste blanche et les paires déjà reçues de ces deux favoris. Aucune requête et aucun abonnement supplémentaires pour cette collecte. Les bougies PRICE restent séparées de CHART.

## Validité et IA

J’ai reproduit le défaut de l’annexe avant correction. Pour un départ à 14 h 14 min 50 s UTC et un retour à 14 h 15 min 26 s, une zone échue à 14 h 15 était prolongée jusqu’à 14 h 30 min 26 s. Elle est désormais refusée à réception et absente du dossier après échéance. Un résultat arrivé à temps reste plafonné à 14 h 15. L’invalidation en cours de recherche est définitive pour la structure, y compris après un retour du cours dans la zone.

La [recette IA](ia.md) précise les essais de concurrence, la restitution des phases non envoyées, le passage à minuit UTC, la réutilisation des faits et les erreurs de délai ou de volume. Les taux et l’indice dollar demeurent signalés comme indisponibles faute de source qualifiée. Une absence d’information ne produit pas de direction. La comparaison et l’effet réellement autorisé dans le Scanner restent séparés. L’assistance directionnelle du Scanner reste limitée à son périmètre antérieur France 40 DÉMO. Le contexte brut et le contexte effectif, dont `NEWS_NEUTRAL`, sont conservés.

## Vérification et limites

Depuis la racine du dépôt, ces commandes reproduisent la passe finale. Le script de validation isole Qt et intercepte les tentatives réseau Python. Le [résumé par processus](tests.txt) conserve les durées, le nombre de tests et le compteur réseau. Les commandes de rejeu sur SQLite en lecture seule et les commandes ciblées se trouvent dans [Rejeu](replay.md), [Scanner](scanner-cfd.md) et [IA](ia.md).

```powershell
$env:PYTHONPATH = "$PWD\src"
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe -u scripts/verify_daily_workspace.py --all --out .codex_artifacts/verification18b
.\.venv\Scripts\python.exe -m ruff check src tests scripts/replay_analysis_cases.py scripts/replay_plan_activations.py scripts/replay_price_minutes.py scripts/replay_timeframes.py scripts/diagnose_scanner_session.py
git diff --check
```

**Bilan final** — 2 181 tests réussis, répartis sur 11 processus, dont 41 tests d’intégration. Zéro tentative réseau Python interceptée. Le test écarté de la passe hors écran est exécuté sous Qt Windows. Les décomptes de tests ciblés dans les annexes recouvrent cette suite. Ruff et le contrôle du diff ont réussi.

Des premiers essais ont montré la fragilité des dialogues Windows avec le pilote Qt hors écran. Le lanceur du projet les isole sous Windows. Une divergence temporaire sur le nombre de pistes a été corrigée en conservant huit pistes bornées. Un ancien contrôle attendait une alerte sur un autre contrat du même marché. Il vérifie désormais son absence sur cet autre contrat puis sa présence sur la référence exacte. La passe intégrale a été relancée après ces ajustements.

[Inventaire des modifications](fichiers.md). Les bases réelles ont été lues pour les rejeux, les écritures d’essai utilisent des dossiers temporaires. Aucun changement de compte, de préférence utilisateur, de seuil de trading ou d’autorisation. Aucun envoi à IG ni appel payant. L’application utilisateur n’a pas été relancée et rien n’a été publié. Pour compléter la preuve sur le courtier, examiner les fiches et les séries exactes à la prochaine session normale DÉMO. Un essai connecté reste distinct de la recette locale.
