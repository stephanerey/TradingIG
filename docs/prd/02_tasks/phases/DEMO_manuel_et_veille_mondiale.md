# Ordres manuels IG DEMO et veille mondiale

## Décision du 8 décembre 2026

Le développement des ordres manuels est autorisé en IG DEMO. IG LIVE est en
lecture seule. L'exécution automatique, les ordres natifs en attente, les
Barrières et les Options restent hors du premier lot. Les tests de développement
emploient un transport simulé. La preuve authentifiée se fait dans un scénario
DEMO borné que l'utilisateur déclenche depuis l'interface.

Le test R07 a prouvé une ouverture BUY CFD, un resserrement du stop et une
clôture sur une seule position DEMO. Il sert de référence pour la réconciliation,
les données du compte et les réponses IG. SELL doit être prouvé séparément.

## Données d'entrée

| Source proposée | Données retenues | Cadence initiale à mesurer |
| --- | --- | --- |
| Fed, BCE, BoE, BoJ, statistiques chinoises officielles, BLS, BEA et Eurostat | Calendrier, taux, communiqués, inflation, emploi, croissance. Heure annoncée, valeur publiée, précédente et révisions. Consensus séparé, lorsqu’une source autorise sa collecte avant publication. | Calendrier au démarrage puis toutes les heures. Surveillance ciblée autour de chaque échéance selon les limites du fournisseur. |
| X et Truth Social | Publications originales de Donald Trump et Elon Musk. Ajouter progressivement banques centrales, gouvernements, régulateurs et autres comptes à impact documenté. Utiliser les identités de compte stables lorsqu'elles sont disponibles. | Flux filtré X avec accès autorisé. Truth Social via une source qui permet cet usage, ou via les dépêches attribuées et reliées à l’original. Mesurer le retard par source. |
| Gouvernements, régulateurs, banques centrales, dépêches sous licence | Maison-Blanche, Conseil de l'UE, autorités commerciales et sanctions, annonces de marché. Déclarations officielles, droits de douane, sanctions, conflits, transport et ruptures d'approvisionnement. | Flux direct dès réception, sinon interrogation sélective toutes les 2 à 5 minutes pour les sources qui l'autorisent. Un flux Reuters/LSEG est une option à évaluer selon l’accès et le budget. |
| Tavily et GDELT | Découverte multilingue et régions moins couvertes, recherche ciblée de source primaire, corroboration et contexte. | Tavily à budget borné avec une réserve pour les événements urgents. GDELT en revue différée, selon la fraîcheur mesurée. |
| SEC EDGAR, relations investisseurs et calendriers de résultats | Résultats, prévisions, fusions, événements déclarés pour les sociétés qui pèsent sur les marchés suivis. | Selon le flux autorisé et les heures de publication, en ciblant les sociétés et secteurs pertinents. |
| EIA, OPEP, FRED/ALFRED, CFTC | Stocks, production, courbes de taux, dollar, inflation, crédit et positions sur futures. Contexte d'offre et de demande, tendances sur plusieurs jours. | À chaque publication avec actualisation quotidienne du contexte. Rejeu avec les versions disponibles à la date. |
| IG et références de marché autorisées | Prix, bid/ask, spread, volatilité et réaction de l'actif, taux, dollar ou indice sectoriel lorsque le flux et les droits sont qualifiés. | Cotations reçues et bougies closes. Les prix servent à la confirmation et les conditions d’exécution au contrôle du risque. |

Couverture de départ : États-Unis, Europe, Asie, géopolitique mondiale et énergie,
avec rattachement explicite aux cinq références actuelles du Scanner. On étend
la collecte géographique avant d'étendre le nombre de cas où elle intervient
dans la décision. Le catalogue peut intégrer d'autres marchés sans héritage
automatique d'un biais régional.

Références : [Fed](https://www.federalreserve.gov/newsevents/calendar.htm),
[BCE](https://www.ecb.europa.eu/press/govcdec/mopo/html/index.en.html),
[BoJ](https://www.boj.or.jp/en/about/calendar),
[Eurostat](https://ec.europa.eu/eurostat/news/euro-indicators/release-calendar),
[flux X](https://docs.x.com/x-api/posts/filtered-stream/introduction),
[Maison-Blanche](https://www.whitehouse.gov/presidential-actions/),
[Conseil de l'UE](https://www.consilium.europa.eu/en/press/press-releases/),
[Tavily](https://docs.tavily.com/documentation/api-reference/endpoint/search),
[GDELT](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/),
[SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces),
[Reuters/LSEG](https://www.lseg.com/en/data-catalogue/news/reuters-news/reuters),
[EIA](https://www.eia.gov/petroleum/supply/weekly/schedule.php),
[ALFRED](https://alfred.stlouisfed.org/),
[CFTC](https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm).

## Notation et fraîcheur

- Regrouper les dépêches, traductions, reprises et publications sociales sur le
  même fait. Conserver source originale, identifiant, auteur, statut de
  vérification, horodatage de publication, première réception UTC, disponibilité
  pour la décision, corrections et durée de validité.
- Classer le fait par type (publié, annoncé, prévu, déclaration ou rumeur), thème,
  région, actifs exposés et horizon. Pour une statistique, conserver l'unité, le
  consensus attesté avant publication, le chiffre publié et la version de la
  valeur précédente. Une révision ultérieure est une observation distincte.
- Enrichir les faits nouveaux ou ambigus par OpenAI avec sortie structurée,
  preuves référencées, modèle et version de consigne. Le flux reçoit et déduplique
  sans attendre l'IA. Les mises à jour sont liées aux nouvelles preuves et aux
  expirations, avec cadence maximale, quotas et état des sources visibles.
- Produire par marché et horizon un biais signé, un impact, un niveau de
  confiance et un risque événementiel distinct. L'agrégation déterministe combine
  direction, pertinence, importance, qualité de preuve et décroissance temporelle.
  Elle plafonne les reprises d'un même événement et signale les contradictions.
  Une couverture insuffisante produit l'état « inconnu ».
- Afficher la note technique, la note d'actualité et la raison de la décision.
  Une échéance majeure ouvre une fenêtre d'attente. Une annonce surprise relance
  l'évaluation. Les conditions de cotation et le RiskEngine peuvent opposer un veto.
- Journaliser localement les preuves autorisées et les états de la décision.
  Mesurer délais, doublons, couverture et erreurs d'attribution avant de modifier
  les seuils. Réutiliser la persistance horodatée R10 et le replay R11.

## Lots et critères de sortie

1. **Ordres manuels DEMO.** Créer un parcours CFD explicite avec compte et
   instrument qualifiés, ticket immuable, confirmation par action et contrôle
   de risque au moment de la soumission. Porter les écritures sur une frontière
   DEMO dédiée, avec point d'accès DEMO fixé et vérification du compte courant.
   Réutiliser la construction du ticket, le RiskEngine et la réconciliation
   prouvée en R07. Ajouter dans la GUI V2 un ticket et une vue de positions
   DEMO identifiables, avec arrêt des nouvelles ouvertures à la demande.
   Couvrir BUY, SELL, modification du stop
   protecteur puis clôture, avec accusé, confirmation et relecture broker. Tester
   refus, bascule de compte, session périmée, doublon, délai dépassé, reprise après
   panne, stop refusé et protection LIVE. Démontrer les deux sens sur un produit
   et un compte DEMO précis avant extension.
2. **Veille en observation.** Brancher le calendrier et les sources publiques,
   puis les publications ciblées pour Trump et Musk selon l'accès autorisé.
   Montrer événements, couverture, heures originales et de réception, retard,
   état du fournisseur et coût. Sélectionner un flux professionnel seulement si
   la mesure montre que la couverture ou le délai le justifie. Les cadences
   s'appliquent pendant le fonctionnement du collecteur. Mesurer les trous
   de couverture lors des arrêts et des coupures.
3. **Sentiment avec preuves et comparaison.** Relier le runner R11-01B et le
   contexte historique R10 à trois variantes, technique seule, filtre calendrier,
   puis calendrier et actualité. Valider une temporisation Fed et une annonce
   urgente dédupliquée. Comparer les résultats Paper sur les mêmes périodes et
   les mêmes coûts, avec un échantillon hors période de réglage.
4. **Supervision et post-mortem.** Ajouter cohérence des publications, effets des
   vetos, retards d'entrée, spread et faux signaux dans R11-02/03/04. Rejouer les
   décisions et conserver la capacité de suspendre toute nouvelle collecte ou
   tout test DEMO. Le passage à l'automatisation relève d'une validation R08
   séparée.

## Lot 2 livré · Sources et cadences

La collecte s’active dans **Macro / IA → Veille mondiale** et s’exécute tant que
TradingIG est ouvert et que la veille est active. Une actualisation manuelle
respecte les échéances de lecture et les quotas.

| Source | Données collectées | Cadence |
| --- | --- | --- |
| [Fed](https://www.federalreserve.gov/feeds/press_monetary.xml), [BCE](https://www.ecb.europa.eu/rss/press.html), [Banque d’Angleterre](https://www.bankofengland.co.uk/rss/news), [Banque du Japon](https://www.boj.or.jp/en/rss/whatsnew.xml) | Titres de communiqués officiels, lien et heure de publication | 5 min |
| [Conseil de l’UE](https://www.consilium.europa.eu/en/rss/pressreleases.ashx) | Communiqués européens, notamment sanctions, diplomatie et commerce, avec heure de mise à jour | 5 min |
| [Maison-Blanche](https://www.whitehouse.gov/presidential-actions/feed/) | Actes présidentiels officiels, notamment décrets, mémorandums et proclamations, avec heure de publication | 5 min |
| [EIA](https://www.eia.gov/rss/todayinenergy.xml) | Publications *Today in Energy* sur l’offre, la demande et les marchés de l’énergie | 5 min |
| [FOMC](https://www.federalreserve.gov/newsevents/calendar.htm) | Décisions, conférences de presse et comptes rendus avec horaire publié | 1 h |
| [BLS](https://www.bls.gov/help/hlpiCAL.htm), [BEA](https://www.bea.gov/news/schedule/icalendar) | Échéances américaines officielles sur l’emploi, les prix et l’activité | 1 h |
| [Eurostat](https://ec.europa.eu/eurostat/web/main/news/release-calendar) | Dates officielles des indicateurs européens, selon le calendrier Europe/Luxembourg | 1 h |
| [GDELT DOC](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/) | Découverte mondiale et multilingue sur les sanctions, les tarifs douaniers, le transport maritime, le pétrole et les restrictions à l’exportation. Recherche sur les 6 dernières heures si GDELT est activé dans la configuration. | 30 min |
| [Tavily Search](https://docs.tavily.com/documentation/api-reference/endpoint/search) | Recherche ciblée sur Donald Trump via X et Truth Social, et sur Elon Musk via X. Les articles de presse qui nomment la personne peuvent compléter les liens originaux repérés. | 1 h par personne, avec activation dédiée |

Le calendrier collecte les échéances de la veille à 30 jours et affiche celles
à venir. Chaque événement indique l’heure d’origine disponible, l’heure de
réception en UTC et le statut d’attribution. L’heure manquante d’une échéance
Eurostat reste inconnue. La vue distingue la publication, la mise à jour et
l’échéance. Elle affiche un retard quand les horodatages le permettent.

Le tableau des sources indique l’état, la dernière réussite, la prochaine
lecture et l’interruption constatée au-delà de la cadence. Seules les
recherches Tavily consomment des crédits Tavily. Le budget programmé partagé
est de 704 crédits mensuels, sur un plafond total de 900. Le tableau affiche
les crédits comptabilisés pour la dernière tentative. Les métadonnées et les
états de couverture sont récupérés à la relance. La notation et l’utilisation
des informations dans la décision de trading relèvent du lot 3.

## Lot 3 · Note par marché et comparaison de décisions

**Macro / IA → Note par marché** présente les cinq références du Scanner.
La note technique existante y côtoie un biais d’actualité expérimental, les
contributions signées et leurs sources, la confiance et le risque calendrier.
Le menu permet de comparer les horizons de 6 h et de 24 h. Le bouton
**Exemple expliqué** détaille le calcul sur un cas fictif.

Les premières règles directionnelles couvrent l’offre de pétrole brut attestée
par l’EIA et l’effet hypothétique d’une variation explicite des taux de la Fed
sur l’or. Les métadonnées sociales et les titres sans fait qualifié restent
consultables. Une décision ou conférence FOMC datée ouvre une fenêtre de
temporisation pour US Tech 100 et l’or. Une date seule appelle à la vigilance.

Le moteur R11 compare déjà les décisions de trois variantes sur les mêmes
bougies et avec les seules observations connues au moment de chaque décision.
Le scénario FOMC et ses résultats sont décrits dans la
[vérification du lot](../../../codex/tasks/2026-12-08_market-sentiment/verification.md).
La comparaison des résultats financiers à coûts identiques et la validation
hors échantillon restent à établir sur des données locales suffisantes.

La passe du 10 décembre a porté à trois minutes la cadence de lecture des
communiqués prioritaires et ajouté un démarrage mémorisable de la veille
publique. La note exploite les décisions officielles de la Fed à partir
du moment où leur preuve qualifiée a été reçue. Le suivi facultatif via
Tavily de Donald Trump et Elon Musk conserve sa cadence et son budget.
[Vérification groupée](../../../codex/tasks/2026-12-10_bloc-r11/verification.md)

La suite ajoute les publications BEA (PIB, PCE et commerce) et
U.S. Census (ventes au détail, biens durables, industrie et services) à
trois minutes. Une valeur de PIB réel est retenue lorsque le titre et le
chiffre décrivent le même trimestre. Les statistiques sans consensus
attesté enrichissent le contexte sans prise de position directionnelle.
[Vérification](../../../codex/tasks/2026-12-10_suite-r11/verification.md)

Le France 40 affiche également un **contexte de fond France**, alimenté par
le PIB réel trimestriel d’Eurostat. La valeur est multipliée par 50, arrondie
et plafonnée à ±20 points. Le caractère trimestriel et la date de mise à jour
sont visibles dans la vue. [Source du PIB](https://ec.europa.eu/eurostat/databrowser/view/namq_10_gdp/default/table?lang=fr)

**Analyser l’actualité** propose un aperçu des titres récents et une
interprétation OpenAI confirmée pour le marché sélectionné. Les horizons
disponibles sont 6 h, 24 h et le recul de 7 jours. Pour les indices français
et allemand, les flux conjoncturels Insee et Eurostat apportent des annonces
publiques horodatées. Les agrégats régionaux restent contextuels lorsqu’ils
ne fournissent pas de donnée pour le marché visé.

Le moteur de simulation comparative est accessible hors ligne depuis
`replay-economics --example`. Il applique les mêmes coûts aux trois variantes
et utilise la première réception horodatée pour les bougies locales. Le
[rapport de vérification](../../../codex/tasks/2026-12-09_simulation-comparative/verification.md)
contient une fixture et un contrôle sur les archives réelles. Un échantillon
plus long est requis pour comparer les résultats financiers hors réglage.

La passe du 12 décembre ajoute un indicateur de couverture et un
retard médian par source officielle, des publications NBS Chine et
une comparaison entre la première estimation du PIB américain et
une médiane de prévisions reçue avant cette publication. Le suivi
direct optionnel des publications X de Donald Trump et Elon Musk
utilise un accès autorisé et conserve leurs liens d’origine. Les
éléments recueillis sur X sont des signaux de découverte.
[Vérification de la veille](../../../codex/tasks/2026-12-12_recette-finale/market-watch-verification.md)
