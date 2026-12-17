# Journal du Scanner du 2 au 16 décembre 2026

La lecture locale porte sur les 14 jours du 2 décembre à 17 h 29 au 16 décembre à 17 h 29, heure de Paris. La première trace date du 8 décembre à 12 h 19. Les 8, 9, 10, 11, 14, 15 et 16 comportent des évaluations. Les autres dates apparaissent comme non observées. Les bornes par date sont fournies par le script et peuvent entourer des interruptions.

**58 236 évaluations, 19 038 signaux directionnels, 790 épisodes et aucune proposition du Scanner journalisée.** Le classement a produit 50 `WATCH` et zéro `CANDIDATE`. Le contexte manquant est le premier arrêt sur 18 988 signaux, devant 18 317 risques non renseignés et 17 043 coûts indisponibles qui peuvent coexister. Sur 3 818 signaux, un veto de qualité ou de risque est également journalisé. La note de classement manque sur 18 988 signaux directionnels, et sur 58 186 évaluations toutes directions comprises.

| Environnement et marché | EPIC | Évaluations | Directionnels | Notes absentes, directionnels | Veto, directionnels | `WATCH` | `CANDIDATE` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DEMO France 40 | `IX.D.CAC.IMF.IP` | 21 516 | 6 279 | 6 229 | 3 741 | 50 | 0 |
| DEMO Germany 40 | `IX.D.DAX.IFMM.IP` | 9 279 | 3 098 | 3 098 | 64 | 0 | 0 |
| DEMO US Tech 100 | `IX.D.NASDAQ.IFD.IP` | 9 378 | 3 325 | 3 325 | 5 | 0 | 0 |
| DEMO Or spot | `CS.D.CFEGOLD.CEF.IP` | 9 000 | 3 181 | 3 181 | 4 | 0 | 0 |
| DEMO Pétrole US | `CC.D.CL.UEF.IP` | 9 009 | 3 155 | 3 155 | 4 | 0 | 0 |
| LIVE US Tech 100 | `IX.D.NASDAQ.OPTCALL2.IP` | 27 | 0 | 0 | 0 | 0 | 0 |
| LIVE US Tech 100 | `IX.D.NASDAQ.OPTPUT2.IP` | 27 | 0 | 0 | 0 | 0 | 0 |

- Les 19 403 lots par sous-jacent reconstitués comportent neuf lots à plusieurs EPIC, tous sur le Nasdaq LIVE. Le tri de la version examinée conserve les 50 `WATCH`. La perte observée de `WATCH` ou `CANDIDATE` à cette étape vaut zéro. Les choix réellement rendus à l’écran et les entrées absentes des lots partiellement journalisés restent indéterminés.
- Aucune observation de proposition, préparation attestée, réservation de soumission ou confirmation portant une origine Scanner. La simulation locale compte également zéro proposition. Quatre opérations DEMO d’origine non marquée ont une réservation, suivie d’une annulation ou des trois confirmations suivantes. Deux ouvertures à l’achat et une clôture sont confirmées. La réservation intervient avant les vérifications d’envoi. Un ticket aussitôt abandonné à l’écran ne laisse pas nécessairement de trace.
- Les deux tables techniques ont chacune 58 236 lignes dans la fenêtre. Un seul profil et la version de stratégie `scanner-preview-v1-unvalidated` sont enregistrés, avec le schéma de journal 2. Le journal ne donne pas le commit du processus à chaque séance. Les références techniques et opérationnelles ont été calculées depuis la configuration locale, puis utilisées uniquement en mémoire pour 58 236 évaluations raccordables. Les 866 erreurs d’analyse, 28 indisponibilités et 39 rétablissements sont des événements de disponibilité distincts des résultats de stratégie.

## Reproduction

```powershell
.\.venv\Scripts\python.exe scripts/audit_scanner_journal.py --end '2026-12-16T16:29:00Z' --summary
```

Retirer `--summary` pour obtenir le détail par date de Paris, environnement, version, sous-jacent, EPIC, stratégie et sens. Pour chaque lot, le tri reproduit la priorité `CANDIDATE`, `WATCH`, `NO_TRADE`, puis la note et les critères de départage. Le premier arrêt suit l’ordre des contrôles du classeur. Les motifs concomitants peuvent se cumuler. Un épisode regroupe des intervalles de validité qui se chevauchent sur la même journée, le même compte, le même EPIC et le même sens. Le détail par stratégie garde aussi son propre compteur. Ce découpage permet de réduire les répétitions d’un signal M1 sans assimiler les épisodes à des trades indépendants.

La lecture utilise une connexion SQLite `mode=ro` et `query_only`, avec un instantané de lecture. Le rapport contient des agrégats, sans les références de compte, de signal, de proposition ou de courtier. Le test ciblé vérifie la confidentialité de la sortie, l’absence de modification de la base, la priorité de sélection, les épisodes et la coexistence des motifs.

## Comparaison des variantes

A, le Scanner observé, donne la mesure ci-dessus. B et C peuvent être étudiés en rejeu à partir des bougies clôturées et des réceptions historiques du calendrier. Le France 40 du 15 décembre comporte des bougies M1 Bid et Ask, sans preuve d’une cotation simultanée exécutable au moment de chaque décision. Un résultat sur ces bougies doit préciser l’approximation et les hypothèses de coût. D et E nécessitent des réponses GPT horodatées et validées sur les mêmes séances, dont la décision au moment de réception. L’audit de ce journal technique ne fournit pas ces réponses pour les plans. Il ne chiffre donc ni taux d’exécution ni P&L des variantes.

## Rejeu hors ligne du prix France 40

```powershell
.\.venv\Scripts\python.exe scripts/replay_market_plans.py
```

Le rejeu utilise l’Ask de 8 232,60, le Bid de 8 230,10 reconstitué en supposant un spread de 2,50 points au même instant, la zone Bid 8 229,61–8 230,19, le stop 8 227,04 et la cible 8 235,62. La bougie de confirmation est une donnée de test. L’achat exécuté à l’Ask donnerait une perte de 5,56 points et un gain de 3,02 points aux sorties prévues, soit 0,54 R. Le plan refuse le prix au seuil illustratif de 1 R, qui correspond à un Ask limite de 8 231,33. Le cas vendeur symétrique, simulé sur une zone Ask et une entrée au Bid, donne aussi 0,54 R. Les calculs supposent des sorties aux niveaux prévus, hors frais et glissement.

Le test témoin du Scanner reproduit 67,65/100 en veille neutre et conserve le statut `WATCH`.
