# TradingIG 2.0 · Livraison du 22 décembre 2026

**Version 2.0.0+20261222.1 · Windows · Recette fonctionnelle hors ligne réussie.** Le bureau ouvre en **Observation**. Le scénario France 40 a traversé l'interface, le moteur financier et l'adaptateur IG DÉMO. Un transport de test a reçu une seule demande d'ouverture. Aucune commande de ce développement n'a été adressée à IG. Aucun appel IA payant, changement de compte, arrêt de l'instance connectée, publication GitHub ou activation du trading sur le poste.

| Niveau de preuve | État au 22 décembre |
|---|---|
| Testé hors ligne | Démarrage du bureau, analyse sur cinq favoris, confirmations, simulation locale, saisie manuelle, contrôles financiers, ordre différé simple, sortie et reprise. Données synthétiques et horloge contrôlée. |
| Raccordé aux adaptateurs | OpenAI Responses et IG DÉMO empruntent les adaptateurs du projet. Les essais inspectent les objets sérialisés et injectent des réponses réseau fictives. |
| Vérifié directement chez IG ou OpenAI | Aucune validation distante dans ce mandat. Restent à établir l'acceptation du schéma par le modèle choisi, les droits et règles de chaque contrat, les confirmations, frais et historiques effectivement fournis. |
| Performance de la stratégie | Expérimentale. Les données de démonstration vérifient les calculs. Aucune rentabilité ni supériorité de GPT démontrée. |

## Première utilisation sur le poste

La commande sans `--ui v2` conserve le bureau historique. Ne pas lancer deux sessions connectées sur les mêmes données. Quand la session précédente aura été quittée volontairement, lancer depuis PowerShell.

```powershell
Set-Location 'E:\PLDesign\IG_trading'
.\.venv\Scripts\python.exe -m trading_ig_assistant.main gui --ui v2
```

1. Vérifier la version dans le titre et les diagnostics, le compte masqué, l'environnement et **Observation**. Les permissions enregistrées sont conservées. Elles ne suffisent pas pour autoriser les ouvertures V2. La connexion et l'autorisation des requêtes IA restent distinctes du trading.
2. Dans **Espace de travail → Marchés**, sélectionner le contrat exact. Ouvrir **Plan et ticket** pour lire la condition, le compteur de clôtures, le prochain contrôle, l'invalidation, l'expiration et le détail financier. Le ticket peut être indicatif longtemps avant l'entrée. La saisie locale crée un plan identifiable. Modifier une condition simple crée une révision. Pour une séquence complexe, annuler puis recréer la condition.
3. Dans **Indicateurs**, comparer le climat mondial sourcé, les biais des favoris, leurs changements, les preuves et les scénarios. Plusieurs contrats du même sous-jacent ne multiplient pas les votes. Le dernier avis valable conserve son heure si le suivant est rejeté. Son expiration se fait sans requête. Une analyse du seul graphique reste possible. L'absence de réponse du modèle ne crée aucune autorisation automatique.
4. Dans **Risque**, vérifier les plafonds et renseigner les montants attestés pour le compte et le contrat exact. Sont notamment requis le capital au début du jour et de la semaine, le sommet corrigé des flux, la couverture, les distances minimales, le pas s'il manque, les frais et le glissement. La validité des hypothèses du contrat se termine à minuit à Paris. Ne saisir zéro que si l'absence de coût est établie. Les valeurs de recette ne sont pas un paramétrage IG. L'accès existe aussi via **Paramètres → Profil de risque et protections V2**.
5. Pour les essais sur cours observés, choisir **Simulation locale** puis **Appliquer**. Les ordres simulés restent locaux. L'observation, l'analyse et la simulation peuvent utiliser les flux et services autorisés par les réglages. Pour une recette entièrement isolée, employer uniquement les commandes de test plus bas.
6. **Journal** donne les étapes et motifs de la séance. **Positions** et **Ordres différés** conservent les commandes de gestion et la lecture du compte. **Actualités**, **Historique**, **Simulations** et **Diagnostics** conservent les consultations spécialisées. **Santé** rapproche les positions et compare les portefeuilles virtuels. Une séance sans idée est comptée lorsqu'elle a été observée.
7. Les modes d'ouverture **Manuel** et **Automatique DÉMO** exigent une confirmation de session pour le compte concerné, les permissions correspondantes et le rapprochement du carnet. **Suspendre les entrées** retire l'autorité d'ouverture. L'observation n'annule pas les ordres natifs déjà confiés au courtier. Le suivi et les commandes manuelles de réduction restent disponibles. La gestion automatique des positions propres à l'automate exige une autorisation courante.

### Comprendre une absence de ticket

Vérifier successivement l'EPIC et son échéance dans le catalogue, les séries closes H4/H1, M15 et M5, le dernier avis valide, la condition en attente, la première cotation exécutable après confirmation puis les données de risque. Une position externe non rapprochée, un change périmé, une commission inconnue ou une autorisation absente peuvent empêcher l'ouverture. Un dépassement de prix ne déplace ni le stop ni la cible. Un état incertain après transmission nécessite un rapprochement avant toute nouvelle tentative.

## France 40 · preuve sur l'application

Le test `tests/integration/test_v2_desk.py` utilise le contrôleur d'analyse, les données de marché injectées, le parseur, le bureau Qt, le travailleur de séance, la base temporaire, la réservation et l'adaptateur DÉMO. L'autorisation est donnée par un clic simulé uniquement dans la fixture. La recherche et la synthèse sont deux échanges fictifs. L'état prêt n'est pas injecté. Le jeu initial contient 130 H1, 32 H4, 8 M15 et 24 M5.

| Horloge de Paris, données fictives | Ce que le logiciel a fait | Ouvertures cumulées au transport factice |
|---|---|---:|
| 10 h 00 · BID 8 310 | Plan conditionnel. Deux clôtures M5 BID strictement au-dessus de 8 315 attendues. Compteur 0/2. | 0 |
| 10 h 05 · haut 8 318, clôture 8 312 | La mèche ne confirme rien. | 0 |
| 10 h 10 · clôture 8 316, répétée | Une seule clôture validée, 1/2. | 0 |
| 10 h 15 · clôture 8 318 | 2/2. Attente du premier prix ultérieur. | 0 |
| 10 h 15 min 01 s · BID 8 317,50, ASK 8 319 | Ticket recalculé, réservation, ultime contrôle, demande, acceptation, position relue et protections confirmées. | 1 |
| Reconnexion au même compte | Retour en observation. Une position suivie, sans réémission. | 1 |

**Chiffres du ticket fictif.** Sur 3 200,00 € de capitaux propres, le plafond unitaire vaut 16,00 €. La quantité négociable est 0,50. Pour un point à 1,00 € par contrat, le gain brut de référence vaut (8 380 − 8 317,50) × 0,50 = 31,25 €. Le spread déjà inclus vaut 0,75 € et le glissement provisionné 0,50 €. Les frais totaux à la cible valent 1,25 €, soit 4,00 %. Le gain net potentiel vaut 30,00 € et la perte estimée au stop 15,00 €. Le ratio vaut 2 et le taux d'équilibre théorique à deux issues fixes 33,33 %. Ce taux ne prédit pas la réussite. Un stop non garanti peut être dépassé.

La requête sérialisée est un achat `MARKET`, `FILL_OR_KILL`, `size=0.5`, `stopLevel=8290` et `limitLevel=8380`. Le plan admet au plus 8 320 à l'achat. Avec ce spread et ces coûts, le plafond financier est 8 319. La protection est relue après l'acceptation. Le contrôle final avant envoi ne garantit pas le prix effectivement exécuté.

| Variante indépendante | Mesure et seuil | Décision |
|---|---|---|
| ASK 8 319,01 | 29,995 / 15,005 ≈ 1,99900033 < 2 | Refus malgré 2,00 à l'écran avec deux décimales. |
| ASK 8 320 | 29,50 / 15,50 ≈ 1,903 < 2 | Refus économique. Niveaux inchangés. |
| ASK 8 321 | Plafond du plan 8 320 dépassé | Refus. Un simple retour à 8 319 ne remplace pas la reconfirmation prévue. |
| Clôture à 8 315, trou ou clôture à 8 296 | Seuil strict > 8 315 et invalidation < 8 298 | Égalité non admise, série interrompue en cas de trou, idée annulée sous le niveau d'invalidation. |
| Vente miroir à BID 8 319 | ASK 8 320,50, stop 8 348, cible 8 258 | Même brut, coût, gain et risque que l'achat. |
| Vente du 22 décembre | BID 8 262,50 < 8 267,60 | Zéro envoi malgré M1. Une amplitude séparée de 6,545 points ne couvre pas deux minima de 4. |
| Compte de 400,00 € | Risque du minimum 15,00 € > budget 2,00 € | Aucune quantité admise. |
| Gain brut 100,00 €, perte brute 30,00 € | Coût 10,00 € puis 10,01 € | Accepté à 10 % avec ratio 2,25. Refusé au-delà pour le seul coût. |
| Sorties sur 6 400,00 € | 1 contrat, puis deux sorties de 0,50 à 8 349 | +15,00 € par sortie, soit +30,00 € rapprochés sur une seule position après répétition et reprise. |

### Pièces de recette

- [Avis admis sur cinq favoris](captures/indicateurs-5-sur-5.png) · [Graphique annoté](captures/indicateurs-graphique.png) · [Rejet partiel](captures/indicateurs-rejet.png) · [Expiration à 4/5](captures/indicateurs-expiration.png)
- [Attente à 0/2](captures/espace-attente.png) · [Confirmation à 2/2](captures/espace-confirmation.png) · [Position protégée](captures/espace-position.png) · [Profil et hypothèses](captures/espace-risque.png) · [Santé](sante.png)
- [Trace du bureau et corps de la requête fictive](captures/trace-france40.json) · [Trace de la variante jusqu'au solde](captures/trace-clotures.json). Chaque trace contient 18 étapes. Ce sont deux scénarios distincts. Les heures JSON sont en UTC, une heure avant Paris le 22 décembre. Les références et opérations sont synthétiques.

## Protection du capital et mesure

Le profil initial du kit fixe le risque unitaire à 0,5 %, le risque engagé à 1,5 %, les pertes journalière et hebdomadaire à 1,5 % et 3 %, le recul maximal à 8 %, les ouvertures à 4 par jour et 2 par sous-jacent, la suspension à 3 pertes, le ratio minimal à 2 et les coûts maximaux à 10 % du brut. Les autres limites plus strictes restent applicables. Aucune optimisation sur les transactions de décembre. Le profil de test DÉMO ne s'applique pas au LIVE.

Le contrôle concurrent de la dernière place n'a admis qu'une réservation. Un dépôt puis un retrait ont conservé la valeur de part à 95 et le recul à 5 %. Une perte constatée de 100 €, un risque additionnel de 30 € et une réservation de 10 € laissent 10 € sur 150 €. La revue des pertes persistantes est explicite. Voir [conventions, hypothèses et protections](risque.md).

**Exemple entièrement synthétique de 25 séances**, dont deux sans idée. Le portefeuille avec avis simulés a réalisé +163,00 € sur 19 positions et le témoin technique +195,00 € sur 23. L'écart vaut −32,00 € avant API et −32,23 € avec 0,23 € d'API fictive. Trois veto expliquent 58,00 € de gains manqués et 13,00 € de pertes évitées. Une perte de 13,00 € du témoin pendant une panne n'est pas attribuée à GPT. Ces montants explicatifs ne sont pas ajoutés une seconde fois. L'intervalle descriptif de l'écart moyen par séance va de −4,64 € à +2,08 €. Avec coûts et glissement multipliés par 1,5, l'écart avant API vaut −30,00 €. Le statut reste **échantillon insuffisant**.

Les séances futures alimentent les avis, leur couverture et leur évolution, le registre des idées, les refus et les résultats nets rapprochables. Les deux portefeuilles virtuels utilisent des budgets séparés. Un tarif API absent reste inconnu. Les contrôles chronologiques, le protocole statistique et sa revue sont disponibles en Python. Aucun protocole de performance sur données réelles n'est présumé approuvé. [Détails de l'analyse](analyse.md) · [Santé, témoin et limites d'interprétation](sante.md)

## Reproduction hors ligne

Depuis la racine du projet, la première commande Python suffit pour rejouer le bureau, les variantes et la restauration. Le lanceur redirige les dossiers applicatifs de test, retire les variables d'accès des services et bloque les connexions Python non locales. L'option `--captures` régénère les images et les traces de recette dans le dossier documentaire. Les tests utilisent des répertoires temporaires. La dernière commande produit uniquement l'exemple synthétique de Santé.

```powershell
Set-Location 'E:\PLDesign\IG_trading'
.\.venv\Scripts\python.exe -B scripts\validate_v2.py --captures --details
.\.venv\Scripts\python.exe -B scripts\validate_v2.py --all
.\.venv\Scripts\python.exe -B scripts\replay_v2_health.py
```

| Contrôle sur la copie livrée | Résultat effectif |
|---|---|
| Recette V2 ciblée | 163 réussites en 10,65 s. |
| Suite complète, démarrage Qt inclus | 2 718 réussites en 226,15 s. Le ciblé est inclus dans la suite. |
| Navigation hors écran | 15 changements sur les cinq onglets, 1,4 à 26,9 ms. Maximum observé sur le cycle complet à cinq favoris de ce banc, 459,3 ms. Cette mesure ne garantit pas la latence en séance. |
| `.\.venv\Scripts\ruff.exe check . --exclude scripts/codex` et `git diff --check` | Réussis. 37 fichiers de la sélection V2 déjà conformes au format Ruff. |
| Contrôle global incluant les scripts hérités | `ruff check .` signale 484 écarts dans `scripts/codex`. `ruff format --check .` propose de reformater 337 fichiers. Aucun reformatage général de la copie de travail. |

[Sorties des commandes](preuves.txt) · [Matrice de non-régression et fichiers de tests](matrice.md). Sous Windows avec le module hors écran de Qt 5.15.2, le banc charge Segoe UI en l'absence de polices et délègue l'affichage initial des boîtes de message à QDialog pour éviter un plantage natif reproduit sur une boîte vide. Ce traitement reste dans `tests/conftest.py`. Les résultats hors écran ne certifient pas la fluidité du bureau Windows connecté.

## Intégration, conservation et retour arrière

Départ sur la branche locale `docs/gui-v2-prd` à `02c411dca543`, avec le travail antérieur non commité, dont le plan de séance. Le SHA désigne la base Git, pas la livraison complète. Aucun retour forcé à cette version. Le bilan `git diff --shortstat` comprend **57 fichiers suivis modifiés, 3 861 ajouts et 359 suppressions**, y compris les changements déjà présents. Il exclut les fichiers non suivis, dont les 18 modules Python de `src/trading_ig_assistant/v2`, les nouveaux contrôles Qt, les scripts, les tests et les preuves. Ce lot reste intégré sur le poste.

- **Retraits de la voie opérationnelle V2.** Le Scanner M1 ne peut plus autoriser une ouverture. Ses notes sur 100, ses superpositions de signal et sa liste de propositions concurrente ne déterminent plus le ticket. Les anciens formats d'avis V4/V5 et les alertes concurrentes ne pilotent plus le nouveau plan. Les lecteurs, les variantes historiques A à D et les outils nécessaires aux journaux et aux rejeux restent disponibles. Aucun module historique partagé n'a été supprimé physiquement.
- **Raccordement.** `ui/shell/main_window_v2.py` installe `DecisionBinding`. Le contrôleur d'analyse publie le résultat vérifié. `v2/runtime.py` et `v2/dealing.py` pilotent la séance. `trigger.py`, `capital.py`, `risk.py` et `native.py` vérifient les événements et les engagements. L'adaptateur DÉMO effectue le dernier contrôle avant mutation. [Décision d'architecture](../../../adr/ADR-20261222-autorite-seance-v2.md)
- **Données.** Le schéma historique reste lisible. Les trois registres `cycles.sqlite`, `protection.sqlite` et `sante.sqlite` occupent le sous-dossier `tradingig-v2` près de la base historique. Les anciennes conditions incompatibles restent en consultation. L'essai de sauvegarde avec WAL, double indexation et restauration porte sur une copie de structure V1 contenant des données synthétiques. Aucun écrasement ou déplacement de la base, des réglages, des accès ou des journaux de l'utilisateur. [Procédure de sauvegarde et de retour arrière](restauration.md)

### Limites opérationnelles

Le parcours automatique de plan est limité aux CFD linéaires vérifiables sur un compte DÉMO CFD en euros, avec un taux de change récent si le contrat exige une conversion. Les autres produits restent consultables selon les capacités héritées. Les barrières et options sans valorisation adéquate ne sont jamais exécutées en les assimilant à un CFD. Les hypothèses financières ne sont pas toutes déductibles du flux et demandent une saisie vérifiée. Aucune matrice de corrélation n'est inventée. L'ancien service manuel LIVE reste distinct, désactivé par défaut et non testé en ligne.

Une référence d'annonce sans correspondance fiable reste en attente. Un historique tronqué, une exécution hors borne, une protection non confirmée ou une divergence entre registres peuvent imposer un rapprochement manuel. La surveillance locale nécessite une application en fonctionnement et des prix frais. Les contrôles hors ligne n'autorisent aucune déduction sur les fonds réels ni sur l'activité d'une instance antérieure restée connectée.
