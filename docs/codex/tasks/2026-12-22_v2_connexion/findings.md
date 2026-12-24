# TradingIG 2.0.0+20261222.3 · Connexion du 22 décembre 2026

## Incident constaté

La fenêtre de la construction 20261222.2 s’est figée lors de la connexion IG. Le journal de surveillance Qt a relevé à **21 h 23 min 14,638 s**, heure de Paris, une absence de réponse depuis cinq secondes. La réponse a été rétablie à **21 h 23 min 39,980 s**. Ces repères situent le gel autour de 30 secondes. Le lancement du processus à 21 h 21 min 06 s ne mesure pas le délai de connexion.

La pile relevée par la sonde passe par `_on_chart`, `ingest_chart_update`, `apply_session_m1_update`, `_hydrate_session_key` puis `MarketCandleRepository.load_latest` dans le fil graphique. La première réception charge jusqu’à 10 000 bougies par base BID, MID et ASK et par marché. La sonde établit le blocage de l’affichage pendant cette lecture, sans permettre d’attribuer toute la durée à une seule requête.

## Correctif

- Le scanner du bureau charge les séries et enregistre les clôtures M1 dans une file de travail séquentielle. Qt récupère les séries BID immuables pour l’analyse. Les flux du marché de référence et du contrat suivi sont traités séparément. La profondeur de 10 000 bougies et la sélection de la dernière correction sont conservées.
- Les retours tardifs sont contrôlés par session, génération, environnement et compte. Une clôture reçue avant le changement de compte demeure rattachée à l’ancien compte. Une fermeture normale vide les travaux en attente avant de terminer le scanner et son journal.
- La V2 évite de relire les anciens plans techniques V1 dont elle ignore les résultats. Les relevés historiques, les simulations et les avis sont conservés.
- Un second blocage possible a été reproduit pendant la restauration des protections. Les mises à jour d’affichage de la V2 ne prennent plus le verrou utilisé par cette lecture. Les décisions continuent à utiliser les protections existantes. La durée de cette contention pendant la session réelle est inconnue.

Aucune modification de la stratégie, des seuils, du schéma de données ou des autorisations de trading. Aucun ordre réel, aucune requête IA déclenchée par la recette. La session en cours a été laissée ouverte.

## Contrôle de réactivité

Sur ce PC, le contrôleur du scanner a reçu cinq premiers ticks de test. L’accès à l’archive locale a été limité au mode SQLite lecture seule. La première lecture a été retardée volontairement de 30 secondes. Un bouton Qt hors écran et un minuteur de 40 ms ont permis de vérifier que la boucle d’événements continuait à traiter les interactions.

| Mesure | Résultat |
|---|---:|
| Remise des cinq ticks à la file depuis Qt | 0,48 ms |
| Lectures de l’archive | 15 |
| Bougies récupérées | 150 000 |
| Durée du rejeu, délai imposé compris | 31,15 s |
| Instants des cinq clics traités | 0,12 s · 5,01 s · 14,99 s · 24,99 s · 28,99 s |
| Déclenchements du minuteur | 660 |
| Plus grand intervalle observé | 76,08 ms |
| Marchés traités | 5 |
| Erreurs reçues | 0 |

Ce contrôle porte sur le chemin du scanner et la réactivité de Qt. Il ne chronomètre pas l’authentification réseau IG ni le rendu de toute la fenêtre. La disponibilité des cours sur le contrat pétrole reste indépendante de ce correctif.

## Session observée avant relance

La construction précédente était à nouveau réactive. L’analyse automatique s’est achevée à **21 h 25 min 43 s** en 109,468 s avec deux requêtes enregistrées. Les décisions du France 40, de l’or et de l’US Tech 100 étaient en attente. Aucun plan n’a été retenu. Le pétrole n’avait aucune clôture M5 ou H1 recevable pour l’échéance demandée. Le journal Santé contenait dix relevés des capitaux à 21 h 31 min 43 s, en Observation.

## Vérification après relance

Vérifier le numéro de construction **20261222.3**. Se connecter en DÉMO, laisser le mode Observation et naviguer entre les onglets dès les premiers cours. La lecture initiale peut continuer en arrière-plan. Les traitements M1 dépassant 500 ms sont désormais chronométrés dans le journal sans identifiant de compte.

## Tests automatisés hors réseau

La suite générale a réussi ses 2 806 tests en 229,28 s. Elle avait démarré avant les derniers ajouts de tests. Sur le code final, les 99 tests ciblés incluant les nouvelles régressions ont réussi en 51,40 s. Les deux ensembles se recouvrent et leurs résultats ne s’additionnent pas. Ruff (hors scripts historiques de scripts/codex) et git diff --check n’ont signalé aucune erreur.
