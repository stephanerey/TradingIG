# Matrice de couverture R11-00

État établi sur `b536149015cd57ec078d9e0d8f3e7909020001f8`, avant
modification applicative R11. `Présent` signifie code et tests hors ligne, pas
validation financière ou Windows/IG en marché ouvert.

| Exigence R11 | État avant R11 | Preuve et lacune principale |
| --- | --- | --- |
| Dataset SQLite/version/empreinte | incomplet | `MarketCandleRepository.load_latest`, `describe_market_dataset` et `fingerprint_replay_dataset` existent, mais pas de sélection UTC paginée et bornée ni qualification de continuité pour une expérience. |
| Environnement, compte, EPIC source, base de prix, timeframe | présent | `MarketCandleScope` isole ces dimensions ; le compte est pseudonymisé. |
| Stratégies BREAKOUT/PULLBACK/TREND_FOLLOW versionnées | présent | moteurs et profils déclaratifs existants, profil preview explicitement non validé pour AUTO. |
| Modes EX_POST / POINT_IN_TIME | présent | `ReplayMode` et gouvernance des statuts existent. |
| Flux chronologique future-blind | présent | `ReplayDataset`, `ReplayFrame`, `run_strategy_replay` et tests bloquent les données futures. |
| Lecture par plages bornées, trous, préchauffage | incomplet | la recharge est limitée aux dernières bougies mais ne sélectionne pas une période UTC par pages ; les gaps sont détectables séparément sans gate de dataset. |
| Cycle signal → proposition → risque → fill → suivi → sortie | incomplet | contrats/services de chaque étape existent, sans orchestrateur Strategy Lab de bout en bout. |
| Coûts, spread, slippage, gaps, devises, ambiguïté intrabougie | incomplet | les hypothèses Paper/fill et les métriques existent, mais ne sont pas encore raccordées à une exécution d'expérience R11. |
| Balayage de paramètres borné, progression, annulation | absent | aucun runner de grille R11 ni budget CPU/mémoire. |
| Identité déterministe et déduplication d'expérience | présent | `ResearchExperimentService` canonise paramètres/hypothèses et réutilise les identités persistées. |
| Métriques signaux/propositions/refus/fills/trades/coûts | incomplet | PnL, R, win rate, PF, drawdown, MFE/MAE et incertitude existent ; compteurs de cycle, durée et coûts détaillés manquent. |
| Partitions IS/OOS et walk-forward | incomplet | plans chronologiques, empreinte et classification conservatrice existent ; verrouillage du plan, sensibilité et multiplicité des essais restent à intégrer. |
| Strategy Lab GUI opérationnel | absent | la GUI V2 affiche seulement les résultats persistés en lecture seule dans History/Diagnostics ; aucun sélecteur, lancement, arrêt ou export d'expérience. |
| Post-mortem des refus et corrélations | incomplet | propositions, transitions, motifs et corrélations Paper sont append-only ; rapports et outcomes contrefactuels manquent. |
| Replay portefeuille X positions simultanées | absent | aucune comparaison chronologique X=1/2/3 avec capital/réservations. |
| Dashboard propositions / positions corrélées | incomplet | read model et tables de supervision existent ; filtres, états complets et modèles Qt incrémentaux R11 restent à livrer. |
| Comparaison TECHNICAL_ONLY / MACRO_GUARDED point-in-time | incomplet | contexte historique as-of et modes sont présents, sans parcours d'expérience opérationnel. |
| Qualité, FR/EN, DPI, long-run et handoff | incomplet | baseline automatisée verte ; validations humaines R10 et QA R11 restent ouvertes. |

## Premier lot sélectionné — R11-01A

Créer la frontière de qualification d'un dataset SQLite local : sélection UTC
exacte, lecture paginée et bornée, corrections canoniques, empreinte déterministe,
détection des trous et du warm-up, refus explicite d'une série dégradée lorsqu'une
continuité est exigée, puis conversion vers le contrat `ReplayDataset` existant.

Ce lot est la dépendance minimale des runners de stratégie, grilles et écrans R11 ;
il n'ajoute ni schéma, ni dépendance, ni règle de stratégie, ni chemin broker.
