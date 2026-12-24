# TradingIG 2.0.0+20261222.2 · Correctif de séance

Le 22 décembre 2026, la version de travail Windows a été corrigée hors ligne. L’application déjà ouverte n’a pas été relancée. Le prochain démarrage du bureau V2 se fait en **Observation**. Les autorisations de trading, les clés, les seuils de décision et les bases de l’utilisateur n’ont pas été modifiés par ces essais.

## Contrôle après relance

1. Vérifier la construction `2.0.0+20261222.2` dans le titre. Connecter IG DÉMO et rester en Observation.
2. Ouvrir **Espace de travail → Indicateurs**. Vérifier les quatre marchés, les horodatages et l’état de la synthèse. Une étoile signale les séries partielles. Le détail donne le nombre de clôtures consécutives, le nombre de clôtures observées et les interruptions. H1 et H4 désignent des bougies d’une heure et de quatre heures.
3. Sur le pétrole, vérifier l’échéance. Le menu **Graphique du dossier → M1 indicatif** montre les minutes complètes du flux indicatif si IG en fournit. La première minute partielle est écartée. La réception de prix ne suffit jamais à rendre le marché négociable.
4. Dans **Santé**, surveiller le renouvellement des capitaux lorsque le solde reste inchangé pendant plus de deux minutes. Dans **Risque**, survoler les champs pour identifier leur origine. Vérifier séparément le pas de quantité, le plus haut du compte corrigé des flux et les coûts manquants. Ne pas saisir zéro pour contourner une absence de données. Le bouton d’enregistrement reste indisponible tant que des champs nécessaires sont vides.
5. Les requêtes automatiques autorisées dans les paramètres peuvent consommer des unités IA au lancement. Le cache de recherche d’une session terminée n’est pas récupéré. Les tests ne valident ni la disponibilité réseau réelle ni la génération systématique de plans ou de transactions.

## Délai de l’IA

Dans la session observée, la recherche Web a pris 26,42 s et produit sept références. La synthèse a expiré après 60,125 s malgré 28 unités restantes sur 100. Le délai normal de reprise arrivait à minuit UTC en l’absence de fait matériel.

Pour le partage automatique V2 standard 110/60, la synthèse réutilise le temps disponible après la recherche et la reconstruction du dossier, dans la limite de 150 s pour la synthèse et de 180 s au total. Les réglages personnalisés et les appels manuels sont conservés. Une synthèse automatique expirée peut être reprise une seule fois après au moins cinq minutes, sous réserve d’une recherche encore valable, d’un périmètre inchangé, de cours frais, du calendrier et du budget, réserve incluse. Une reprise consomme une unité et ne refait pas la recherche Web. Si la reprise échoue, elle ne boucle pas.

Sous horloge de test, une recherche de 26 s laisse 149 s à la synthèse et une réponse après 70 s aboutit. Dans le scénario de panne, les unités disponibles passent de 30 à 28, puis à 27 après reprise. Les journaux d’erreur distinguent le délai dépassé du rejet d’une partie de la réponse.

## Rejeu de la session sur l’archive locale

Lecture SQLite en mode lecture seule, sans export du compte, des prix, des messages privés ni des identifiants de requête. Rejeu aux coupures du cycle de **19 h 47, heure de Paris**, à 18 h 47 min 04 s UTC pour les trois séries avec historique et à 18 h 47 min 27 s pour le pétrole. Les séries ci-dessous sont celles de la session déjà enregistrée, sans complément réseau.

| Marché | H1 continues | H1 observées avec historique antérieur | H4 continues | H4 observées avec historique antérieur | Tendance partielle calculable |
|---|---:|---:|---:|---:|---|
| France 40 | 11 | 101 | 2 | 14 | H1 |
| Or Spot | 17 | 135 | 3 | 22 | H1 et H4 |
| US Tech 100 | 17 | 57 | 3 | 8 | H1 |
| Pétrole US avril 2027 | 0 | 0 | 0 | 0 | Aucune avec les seules archives |

Le calcul des moyennes exponentielles sur 9 et 21 clôtures observées reste distinct des séries continues. Les interruptions sont signalées, aucune bougie fictive n’est ajoutée. Ni ces tendances partielles ni les bougies REST de rattrapage ne peuvent valider une clôture d’entrée ou lever à elles seules une protection événementielle.

La reconstruction locale du dossier a passé le contrôle de format pour les quatre marchés. Taille de la requête de test avec modèle fictif et sans paire de prix exécutable de séance, **76 013 octets**. Les hôtes de sources conservés par le journal ont été utilisés sans requête réseau. L’identifiant de compte est absent. Les nombres de clôtures H1/H4 dans le dossier transmis au validateur sont respectivement 88/11, 122/19, 57/8 et 0/0. Ils diffèrent des nombres observés pour le calcul, car celui-ci peut employer un historique antérieur aux séances détaillées.

## Pétrole et compléments IG

Le même EPIC `EN.D.CL.FWE3.IP` apparaît pour janvier et avril 2027. La première preuve locale retrouvée pour avril est datée du 21 décembre à 20 h 41 min 21 s UTC. Les archives de janvier et le contrat distinct `CC.D.CL.UEF.IP` ne sont pas repris pour avril. L’identité de l’unité d’avril a été ajoutée au seul profil DÉMO. Un statut OFFLINE ou UNIVERSE reste non négociable.

La nouvelle lecture des prix historiques DÉMO s’effectue en arrière-plan, sur contrat vérifié et lorsque nécessaire. Limites en mémoire par instance et par jour UTC de 1 200 points, jusqu’à 96 M5 et 192 H1 par marché, selon l’ancienneté prouvée du contrat et les disponibilités IG. Sur transport simulé, le scénario pétrole hors ligne donne 3 M5, 1 M15, 1 H1 et 0 H4, sans cotation exécutable. Les minutes indicatives restent exclusivement en mémoire dans le graphique. Ces nombres de test ne préjugent pas de ce qu’IG renverra.

## Compte et risque

Après une minute sans nouvelle valorisation, le bureau vérifie le compte DÉMO au moyen du service de lecture existant. Une réponse ancienne ne remplace pas une valeur plus récente. Une impossibilité de vérifier la valorisation suspend les entrées. Aucun retour automatique à un mode autorisant des ordres. En 244 secondes simulées à solde constant, cinq relevés de capitaux ont été conservés dans Santé.

Les références journalière et hebdomadaire peuvent être proposées à partir du compte EUR à plat, stable et rapproché, en Observation, si les transactions IG sont vérifiables. Au plus une lecture par cycle et sept par journée parisienne pour la session. Une opération de nuit, un transfert, une pagination incomplète ou une incohérence empêchent la reconstitution. Pour un solde fictif de 3 200,00 €, un résultat du mardi de +12,50 € et du lundi de −20,75 €, le formulaire propose 3 187,50 € pour la journée et 3 208,25 € pour la semaine. Aucun plus haut historique n’est déduit du solde courant.

Le formulaire peut reprendre les minima du stop et de la limite exprimés en points, le pas explicitement publié, une estimation de couverture si le taux et le cours sont disponibles, le change nul pour EUR vers EUR et certaines préférences compatibles. Un pas IG absent ne se déduit jamais de la taille minimale. Les quatre contrats observés ne publiaient pas ce pas. Une commission inconnue reste à renseigner. Les règles plus prudentes déjà confirmées restent en vigueur. Les hypothèses des contrats à échéance sont liées au jour et à l’échéance vérifiée.

## Recette hors réseau

- Suite générale démarrée pendant les derniers ajouts de tests, **2 790 tests réussis** en 237,45 s.
- Nouvelle exécution de toute la suite V2 sur le correctif final, **245 tests réussis** en 18,58 s, dont les tests ajoutés après le début du passage général. Les deux ensembles se recouvrent.
- Ruff hors scripts SR historiques et contrôle Git des espaces réussis.
- Les [indicateurs](captures/indicateurs-5-sur-5.png), le [formulaire de risque](captures/espace-risque.png), le [ticket après confirmation](captures/espace-confirmation.png) et la [trace du bureau](captures/trace-france40.json) proviennent exclusivement du simulateur de test avec réponses synthétiques. Le scénario vérifie aussi la séparation entre les deux clôtures requises et l’unique écriture du faux courtier, puis le retour en Observation après reconnexion. Aucun appel IA payant et aucun ordre réellement envoyé.

Depuis la racine du dépôt, ces commandes reproduisent les tests sur des dossiers temporaires avec le réseau externe interdit.

```powershell
.\.venv\Scripts\python.exe -B scripts\validate_v2.py
.\.venv\Scripts\python.exe -B scripts\validate_v2.py --all
```

## Points de contrôle dans le code

- IA dans `app/qt_market_plans_controller.py` et `adapters/openai_market_plans.py`.
- Historique dans `app/session_backfill.py`, `app/qt_session_feed.py`, `app/projections/session_archive.py`, `services/session_history.py` et `v2/analysis_packet.py`.
- Pétrole dans `adapters/ig_manual_demo.py`, `app/qt_market_stream_controller.py` et `ui/pages/indicators_v2.py`.
- Valorisation et hypothèses dans `app/runtime/trading_runtime.py`, `app/projections/catalogue.py`, `v2/runtime.py`, `v2/funding.py`, `v2/references.py` et `ui/shell/decision_v2.py`.
