# TradingIG DÉMO · surveillance du 18 décembre 2026

> Archive de la nuit arrêtée à 07 h 58, heure de Paris. Les actions de relance mentionnées ci-dessous ont depuis eu lieu. Voir le [diagnostic après relance](../../../TradingIG_Diagnostic_20261218.md) pour les résultats à partir de 08 h 19.

## Bilan final · 01 h 55 min 14 s – 07 h 58

**Aucune proposition, aucun ticket simulé, aucune tentative d’ordre DÉMO dans le journal local.** La fenêtre a répondu à chacun des contrôles. La collecte a continué sur les quatre contrats. La surveillance programmée a été supprimée à la fin de la nuit. L’application reste ouverte. Aucune opération sur LIVE, aucun ordre envoyé par le diagnostic, aucun réglage ou seuil modifié.

### Du signal à la proposition

| Favori | M1 reçues | Blocs M5 complets | Calculs Scanner | Signaux directionnels | Minutes distinctes avec direction | Résultat |
|---|---:|---:|---:|---:|---:|---|
| Or Spot CEF | 362 | 72 | 1 086 | 410 | 322 | Change refusé sur les 410 |
| Nasdaq IEN | 361 | 71 | 1 023 | 417 | 312 | Change refusé sur les 417 |
| France 40 IMF | 296 | 33 | 171 | 55 | 46 | 49 surveillances, six refus, maximum 72,06 |
| Pétrole FWE3 | 361 | 71 | 1 023 | 343 | 277 | 342 surveillances, un refus, maximum 72,06 |

Les **3 303 calculs** des quatre favoris produisent 1 225 évaluations directionnelles par stratégie. Plusieurs stratégies peuvent réagir à la même minute. Les 827 refus de change empêchent d'estimer les coûts de l'or et du Nasdaq. Le nombre de signaux qui auraient passé les autres contrôles reste inconnu. Sur France 40 et pétrole, aucune note n'atteint le seuil de 75. Au total, 391 surveillances et 834 refus. Les 717 contrôles sautés pour historique insuffisant sont décomptés séparément, dont 597 sur France 40.

Les durées sont établies sur les données reçues avant la borne de fin. Les M1 proviennent des archives BID du courtier pour CEF et IMF et des minutes PRICE propres à IEN et FWE3. Les nombres de M5 correspondent aux groupes complets de cinq minutes alignées disponibles dans toute la fenêtre. La minute initiale partielle est exclue des minutages PRICE. Sur France 40, 65 minutes intermédiaires manquent entre la première et la dernière M1 reçues, avec 41 interruptions signalées sur BID. À la borne de fin, la minute de 07 h 56 manque aussi. La cause de ces lacunes reste incertaine.

### Plans et analyses

Les **555 évaluations de simulation** concernent 35 plans techniques distincts. Aucune n'aboutit à un brouillon. Sur les quatre favoris, 345 évaluations portent sur 15 plans. Le journal donne comme premier motif le change dans 179 cas (120 or, 59 Nasdaq), le sens de la veille indéterminé dans 165 cas sur l'or, et le glissement et le financement non renseignés dans un cas sur FWE3. Les 210 autres évaluations portent sur 20 plans de références non suivies (121 IFD, 74 UEF, 15 Allemagne 40). Aucune substitution aux favoris.

La veille compte 1 228 lectures, dont 893 disponibles, 190 partielles et 145 indisponibles. L'application a journalisé 12 recherches Tavily, 91 résultats acceptés avant dédoublonnage éventuel et 12 crédits. Aucune nouvelle requête OpenAI ni analyse IA enregistrée pendant la session. Le quota local comptait déjà neuf unités sur dix avant la connexion. Un cycle de recherche et synthèse requiert deux unités. Une relance ne remet pas à zéro le quota journalier.

### Après déverrouillage

1. **Relancer TradingIG et reconnecter uniquement IG DÉMO** pour charger le correctif EUR/USD. Le bureau Windows est resté verrouillé et la fenêtre n'a pas pu être activée. La version lancée à 01 h 55 est donc restée en service. Les 347 tests ciblés ont réussi hors ligne. La preuve attendue sur le processus relancé est un taux EUR/USD récent accepté par le Scanner pour CEF et IEN, sans refus de change.
2. Les champs de glissement et de financement des Plans sont toujours à renseigner dans les paramètres pour chiffrer les simulations. Ils n'interviennent pas dans le classement du Scanner.
3. Le budget, les droits et le mode automatique enregistrés restent inchangés. Les conclusions portent sur les journaux locaux. Aucun rapprochement avec l’historique du courtier n'a été effectué.

## Relevés périodiques

Heure de Paris (UTC+1). Les relevés couvrent des intervalles début inclus et fin exclue. Les quatre favoris sont l'or CEF, le Nasdaq IEN, le France 40 IMF et le pétrole FWE3. Les références IFD et UEF sont distinctes. Les chiffres sont tirés du journal local et ne représentent pas un relevé de compte IG.

## 01 h 55 min 14 s – 02 h 02 · état initial

Session DÉMO CFD automatique relancée à 01 h 55 min 14 s. Fenêtre réactive, REST connecté, STREAM actif. 29 relevés de veille. Zéro proposition, zéro début d'ordre IG DÉMO, zéro confirmation dans le journal.

| Contrat | Évaluations calculées | Directions | Dernière série M1 | État observé |
|---|---:|---:|---:|---|
| Or CEF | 18 | 2 | 120 | Change refusé sur les deux signaux. 23 M5 à la dernière révision. |
| Nasdaq IEN | 0 | 0 | 6 | Historique en cours, change refusé. |
| France 40 IMF | 3 | 2 | 6 | Frais résolus, note maximale de 60,29 puis reprise de l’historique continu. |
| Pétrole FWE3 | 0 | 0 | 6 | Historique en cours, frais résolus. |

30 évaluations de simulation portent sur le contrat de référence Nasdaq IFD, avec refus REFERENCE_NOT_FOLLOWED. Aucune transposition au favori IEN.

### Incident du change DÉMO

Le diagnostic en lecture seule du flux EUR/USD a reçu un instantané puis 14 mises à jour de cours avec les deux côtés, devise USD et horloge fraîche, mais DELAY non renseigné. Une seconde lecture a confirmé le statut DEAL complété d’espaces. Le code lancé à 01 h 55 exige DELAY explicite. Le correctif local dans trading_runtime.py accepte cette omission uniquement sur le profil EUR/USD DÉMO vérifié, le compte EUR et le flux USD en état DEAL, avec délai REST nul et tous les contrôles de cotation intacts. 347 tests réussis hors ligne. Aucun ordre déclenché par le diagnostic, aucun réglage changé.

Le bureau Windows s'est verrouillé à 01 h 57. Le contrôle de la fenêtre a échoué deux fois avec « failed to activate captured window ». Aucune fermeture forcée. **Correctif sur disque en attente de relance DÉMO** tant que le processus de 01 h 55 reste actif. Examiner les nouvelles cotations après relance. La sonde de diagnostic est terminée.

## 02 h 02 – 02 h 28 · flux actif, change en attente de relance

Une fenêtre TradingIG réactive, même lancement de 01 h 55, Windows toujours verrouillé. Aucune intervention sur la session. Dernière M1 clôturée reçue avant la borne à 02 h 27, pour la minute de 02 h 26. Chacun des quatre favoris a livré 26 M1 BID, dont quatre blocs M5 complets entièrement dans ce relevé. La série continue atteint 146 M1 sur l'or, 32 sur chacun des trois autres. Les contrôles de préchauffage ont cessé à 02 h 18. Aucun nouvel incident consigné dans le fichier de log.

- Scanner des favoris · 177 calculs, dont 61 directionnels. Les 29 de l'or et 10 du Nasdaq IEN portent le refus de change déjà diagnostiqué. France 40, 9 surveillances sur 9, meilleur score 63,24. Pétrole FWE3, 12 surveillances et un refus sur 13, maximum 72,06. Ces deux derniers contrats ont des frais qualifiés. Zéro candidature, proposition ou tentative d'ordre DÉMO dans le journal.
- Plans · 84 réévaluations de trois plans techniques sur l'or sans conversion admissible. Les 18 autres concernent un seul plan de la référence IFD non suivie. Aucun brouillon, aucun nouvel appel OpenAI journalisé. Veille active, 87 lectures dont 64 disponibles, 14 partielles et 9 indisponibles.
- Le correctif EUR/USD testé reste sur disque. La session active continue de collecter en attendant un bureau accessible. Aucune nouvelle panne établie.


## 02 h 28 – 02 h 58 · collecte continue

Une fenêtre TradingIG réactive, même session DÉMO, bureau toujours verrouillé. Aucun redémarrage. Chaque favori a fourni 30 M1, dont cinq blocs M5 entièrement compris dans la fenêtre. La dernière M1 reçue avant la borne est celle de 02 h 56. Série continue de 176 M1 pour l'or et 62 pour chacun des autres favoris.

- Scanner · 360 calculs sur les quatre favoris, dont 126 directionnels. Les 34 signaux or et 30 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et le pétrole FWE3. Leurs 33 et 29 signaux restent tous en surveillance, au mieux à 72,06 sur 100 pour chacun. Aucun candidat, aucune proposition ni tentative d'ordre DÉMO journalisée.
- Plans · 11 réévaluations de deux plans or sans change. Les 41 autres concernent uniquement des références non suivies, dont 33 pour un plan sur UEF et huit pour deux plans sur IFD. Aucun ticket simulé.
- Veille · 99 lectures dont 72 disponibles, 15 partielles et 12 indisponibles. L'application a journalisé deux recherches Tavily, 17 résultats acceptés au total et deux crédits. Aucun nouvel appel OpenAI enregistré. Aucun avertissement ou erreur dans les nouvelles lignes du journal.

Le correctif du change attend la relance. Aucun nouvel incident ne justifie une intervention.


## 02 h 58 – 03 h 28 · quatre minutes absentes sur France 40

Une fenêtre réactive, même session DÉMO depuis 01 h 55. Windows reste verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 26 M1 et un bloc M5 complet. Les minutes de 03 h 03, 03 h 05, 03 h 19 et 03 h 21 manquent sur BID, ASK et MID. Les 12 alertes correspondent à quatre lacunes sur trois séries. Leur origine est indéterminée faute de calendrier de séance attesté. La collecte a repris. Aucun comblement ni redémarrage forcé.

- Scanner des favoris · 288 calculs et 99 signaux directionnels. Le change non qualifié bloque toujours les 32 signaux or et 34 Nasdaq IEN. Frais résolus sur France 40 et pétrole, respectivement 5 et 28 signaux en surveillance, au mieux à 72,06 sur 100. Sur France 40, 45 contrôles sautés pour reconstituer la série, quatre M1 consécutives au dernier calcul. Aucune candidature, proposition ou tentative DÉMO.
- Plans · une activation technique d’achat du pétrole FWE3 n’a pas produit de brouillon faute d’estimations du glissement et du financement. Ce réglage vide déjà identifié ne bloque pas son classement Scanner. Les trois autres évaluations portent sur les références UEF et Allemagne 40 non suivies. Zéro ticket simulé.
- Veille · 100 lectures dont 74 disponibles, 15 partielles et 11 indisponibles. Aucun appel OpenAI journalisé ni nouvelle analyse IA enregistrée. Aucune erreur dans le fichier de log.

Le correctif du change reste en attente de relance. Aucun réglage modifié.


## 03 h 28 – 03 h 58 · historique France 40 discontinu, trois autres flux réguliers

La fenêtre reste réactive et la session DÉMO ouverte depuis 01 h 55. Windows est verrouillé. Aucune intervention sur le processus. L'or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 24 M1 et deux blocs M5 complets. Cinq interruptions de série concernent six minutes ouvertes à 03 h 27, 03 h 32–33, 03 h 35, 03 h 42 et 03 h 44. La première lacune se constate à la clôture suivante. Les 15 alertes couvrent les trois bases de prix. La cause de ces absences reste indéterminée. La réception a repris.

- Scanner · 270 calculs sur les favoris, dont 93 directionnels. Les 26 signaux or et 34 Nasdaq IEN restent sans change qualifié. Les coûts sont disponibles sur le pétrole et France 40. Les 33 signaux du pétrole restent en surveillance avec un maximum de 72,06 sur 100. Sur France 40, 57 contrôles sautés et 11 M1 consécutives au dernier contrôle. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans · 32 réévaluations d'un plan de vente sur le Nasdaq IEN et 25 d'un plan d'achat sur l'or, toutes bloquées par la conversion. Les 38 autres concernent un seul plan de vente sur la référence IFD non suivie. Aucun ticket simulé.
- Veille · 104 lectures, dont 75 disponibles, 17 partielles et 12 indisponibles. L'application a journalisé deux recherches Tavily, 15 résultats acceptés et deux crédits. Aucun nouvel appel OpenAI, aucune nouvelle analyse IA enregistrée et aucune erreur dans le log.

Le correctif du change attend la relance. Les lacunes France 40 ne justifient pas de recréer les bougies ou d'abaisser le nombre requis.


## 03 h 58 – 04 h 28 · flux DÉMO actif, interruptions ponctuelles sur France 40

Une fenêtre TradingIG réactive, même lancement depuis 01 h 55, Windows verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 25 M1 et un bloc M5 complet. Cinq minutes manquent à 03 h 57, 04 h 00, 04 h 06, 04 h 19 et 04 h 21, soit 15 alertes sur les trois séries de prix. La cause reste indéterminée faute de calendrier de séance attesté. La réception a repris.

- Scanner · 270 calculs sur les favoris, dont 107 directionnels. Les 36 signaux or et 39 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et le pétrole FWE3. Les 32 signaux pétrole restent en surveillance avec un maximum de 72,06 sur 100. Sur France 40, 63 contrôles sautés et cinq M1 consécutives au dernier contrôle. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans · 11 réévaluations d'un même plan technique d'achat sur l'or, refusées au contrôle de la veille dont le sens était indéterminé, avec risque événementiel bas. Les 12 autres concernent deux plans de vente sur la référence Allemagne 40 non suivie. Aucun ticket simulé.
- Veille · 100 lectures, dont 74 disponibles, 15 partielles et 11 indisponibles. Aucun appel OpenAI journalisé, aucune nouvelle analyse IA enregistrée et aucune erreur dans le log.

Le correctif du change attend la relance. Aucun changement de session ni de paramètre.


## 04 h 28 – 04 h 58 · reprise partielle du Scanner France 40

Une fenêtre TradingIG réactive, même session DÉMO depuis 01 h 55. Windows reste verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. France 40 livre 27 M1 et quatre blocs M5 complets. Deux interruptions correspondent aux minutes de 04 h 52, 04 h 53 et 04 h 55. Les six alertes couvrent les trois bases de prix. La cause reste indéterminée et la minute de 04 h 56 a bien été reçue.

- Scanner · 297 calculs sur les favoris, dont 122 directionnels. Les 41 signaux or et 40 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et pétrole. Les 35 signaux de FWE3 restent en surveillance, au mieux à 72,06 sur 100. France 40 compte 48 contrôles sautés et 27 calculs, dont six directionnels avec des coûts entre 130,28 % et 147,27 % du gain brut. Deux surveillances à 67,65, trois refus sous le seuil de surveillance et un veto pour discontinuité. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans · 94 réévaluations de deux plans techniques d'achat sur l'or, toutes refusées pour sens de la veille indéterminé. Aucun ticket simulé.
- Veille · 103 lectures, dont 74 disponibles, 17 partielles et 12 indisponibles. L'application a journalisé deux recherches Tavily, 19 résultats acceptés et deux crédits. Aucun nouvel appel OpenAI, aucune nouvelle analyse IA enregistrée et aucune erreur dans le log.

Le correctif du change attend la relance. Aucun réglage modifié.


## 04 h 58 – 05 h 28 · historique France 40 insuffisant

Une fenêtre réactive, même session DÉMO depuis 01 h 55, Windows toujours verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 18 M1 reçues et aucun bloc M5 complet. Huit minutes manquent dans les cinq interruptions déjà journalisées. Quatre autres manquent en fin de fenêtre, de 05 h 23 à 05 h 26. La clôture de la minute de 05 h 27 a été reçue juste après la borne. Aucun élément ne permet d’attribuer les lacunes à une déconnexion générale.

- Scanner · 270 calculs sur les favoris, dont 108 directionnels. Les 39 signaux or et 38 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et pétrole. Les 31 signaux FWE3 restent en surveillance, au mieux à 72,06 sur 100. Sur France 40, 39 contrôles sautés pour historique insuffisant. La dernière évaluation à 05 h 27 min 45 s a un spread de 3 points et trois M1 consécutives. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans et veille · 41 révisions de plans, aucune simulation ni aucun ticket. 95 lectures de veille, dont 70 disponibles, 14 partielles et 11 indisponibles. Aucun appel OpenAI journalisé, aucune nouvelle analyse IA enregistrée ni erreur dans le log.

Le correctif du change attend la relance. Aucun changement de session ou de réglage.


## 05 h 28 – 05 h 58 · cotations régulières hors France 40

Une fenêtre TradingIG réactive, même session DÉMO depuis 01 h 55, Windows verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 19 M1 reçues et aucun bloc M5 complet. Les 11 nouvelles minutes manquantes se répartissent sur cinq interruptions. Les 18 alertes couvrent les trois bases de prix et incluent aussi la lacune de 05 h 23 à 05 h 26 déjà signalée au relevé précédent. Les cours ont repris, sans preuve de déconnexion générale.

- Scanner · 270 calculs sur les favoris, dont 101 directionnels. Les 34 signaux or et 42 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et pétrole. Les 25 signaux FWE3 restent en surveillance avec un maximum de 72,06 sur 100. Sur France 40, 39 contrôles sautés et quatre M1 consécutives au dernier contrôle. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans · 60 réévaluations de deux plans techniques sur l’or, dont 40 à l’achat et 20 à la vente, refusées pour sens de la veille indéterminé. Les 21 autres concernent quatre plans sur la référence pétrole UEF non suivie. Aucun ticket simulé.
- Veille · 105 lectures dont 76 disponibles, 16 partielles et 13 indisponibles. L'application a journalisé deux recherches Tavily, 14 résultats acceptés et deux crédits. Aucun nouvel appel OpenAI, aucune nouvelle analyse IA enregistrée et aucune erreur dans le log.

Le correctif du change attend la relance. Aucun changement de session ou de réglage.


## 05 h 58 – 06 h 28 · flux DÉMO actif, France 40 toujours discontinu

Une seule fenêtre TradingIG réactive, même lancement depuis 01 h 55, Windows verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 19 M1 reçues et un seul bloc M5 complet. Quatre interruptions couvrent 11 minutes manquantes, dont six de suite entre 06 h 13 et 06 h 18. Les 12 alertes couvrent les trois bases de prix. La réception a repris. Aucun élément ne prouve une déconnexion générale.

- Scanner · 270 calculs sur les favoris, dont 100 directionnels. Les 34 signaux or et 36 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et pétrole. Les 30 signaux FWE3 restent en surveillance avec un maximum de 72,06 sur 100. Sur France 40, 45 contrôles sautés pour historique insuffisant et trois M1 consécutives au dernier contrôle. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans · 16 réévaluations d'un seul plan technique d’achat Nasdaq IEN refusées faute de conversion admissible. Les 35 autres concernent les références non suivies, dont 16 pour un plan Nasdaq IFD et 19 pour deux plans pétrole UEF. Aucun ticket simulé.
- Veille · 95 lectures dont 70 disponibles, 15 partielles et 10 indisponibles. Aucun appel OpenAI journalisé, aucune nouvelle analyse IA enregistrée et aucune erreur dans le log.

Le correctif du change attend la relance. Aucun changement de session ou de réglage.


## 06 h 28 – 06 h 58 · amélioration du flux France 40, budget IA vérifié

Une fenêtre TradingIG réactive, même session DÉMO depuis 01 h 55, Windows verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 28 M1 reçues, trois blocs M5 complets et deux interruptions, à 06 h 37 et 06 h 41. Les six alertes couvrent les trois bases de prix. La réception a repris.

- Scanner · 270 calculs sur les favoris, dont 96 directionnels. Les 34 signaux or et 38 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et pétrole. Les 24 signaux FWE3 restent en surveillance avec un maximum de 72,06 sur 100. Sur France 40, 75 contrôles sautés pour historique insuffisant et 14 M1 consécutives au dernier contrôle. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans · 11 réévaluations de trois plans techniques Nasdaq IEN refusées faute de conversion admissible. Les 11 autres concernent trois plans sur la référence IFD non suivie. Aucun ticket simulé.
- Veille · 109 lectures dont 79 disponibles, 17 partielles et 13 indisponibles. L'application a journalisé deux recherches Tavily, 13 résultats acceptés et deux crédits. Aucun nouvel appel OpenAI, aucune nouvelle analyse IA enregistrée et aucune erreur dans le log.

Le registre de quota explique pourquoi un nouveau cycle complet OpenAI ne peut pas démarrer. Sur la journée UTC du 18, 12 réservations dont trois libérées laissent 9 unités comptées sur 10. La dernière réservation date de 01 h 46 min 48 s à Paris, avant le démarrage de cette session. Une nouvelle recherche avec synthèse requiert deux unités. Une synthèse avec cache valide ne demanderait qu'une unité. Ce décompte local ne prouve pas une facturation. Le correctif du change attend la relance. Aucun réglage modifié.


## 06 h 58 – 07 h 28 · session DÉMO réactive

Même fenêtre depuis 01 h 55, Windows toujours verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 23 M1 reçues et trois blocs M5 complets. Quatre interruptions couvrent sept minutes manquantes à 06 h 57–58, 07 h 05–06, 07 h 08–09 et 07 h 16. Les douze alertes couvrent les trois bases de prix. La collecte a repris.

- Scanner · 270 calculs sur les favoris, dont 100 directionnels. Les 37 signaux or et 35 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et pétrole. Les 28 signaux FWE3 restent en surveillance avec un maximum de 72,06 sur 100. Sur France 40, 60 contrôles sautés pour historique insuffisant et dix M1 consécutives au dernier contrôle. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans · 49 révisions et une seule évaluation de simulation, sur la référence Allemagne 40 non suivie. Aucun ticket simulé.
- Veille · 94 lectures dont 67 disponibles, 14 partielles et 13 indisponibles. Aucun appel OpenAI journalisé, aucune nouvelle analyse IA enregistrée et aucune erreur dans le log. Le budget restant reste d’une unité sur dix, insuffisant pour une recherche avec synthèse.

Le correctif du change attend la relance. Aucun changement de session ou de réglage.


## 07 h 28 – 07 h 58 · dernier contrôle

Une seule fenêtre TradingIG réactive, même session DÉMO depuis 01 h 55. Windows reste verrouillé. L’or, le Nasdaq IEN et le pétrole FWE3 livrent chacun 30 M1 dont cinq blocs M5 complets entièrement dans ce relevé. Sur France 40, 25 M1 et deux blocs M5 complets. Quatre minutes manquent dans les interruptions de 07 h 31, 07 h 40 et 07 h 51–52. La minute de 07 h 56 était aussi absente à la borne. La minute de 07 h 57 a été reçue juste après.

- Scanner · 270 calculs sur les favoris, dont 108 directionnels. Les 32 signaux or et 41 Nasdaq IEN restent sans change qualifié. Les coûts sont calculés sur France 40 et pétrole. Les 35 signaux FWE3 restent en surveillance avec un maximum de 72,06 sur 100. Sur France 40, 66 contrôles sautés et trois M1 consécutives au dernier contrôle. Aucun candidat, aucune proposition ni tentative DÉMO.
- Plans et veille · 26 révisions, aucune simulation. 108 lectures dont 79 disponibles, 16 partielles et 13 indisponibles. L'application a journalisé deux recherches Tavily, 13 résultats acceptés et deux crédits. Aucun nouvel appel OpenAI, aucune nouvelle analyse IA enregistrée et aucune erreur dans le log.

Fin de la surveillance à 07 h 58. Suppression de la programmation confirmée. L'application continue de fonctionner.
