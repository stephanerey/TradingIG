# Vérification

## Collecte publique sur Windows le 8 décembre 2026

Le service de production a interrogé les sources publiques, enregistré les
observations dans une base SQLite temporaire et retrouvé les mêmes événements
et états de collecte après réouverture de la base.

- Fed RSS, Banque d’Angleterre, Banque du Japon, Conseil de l’UE, EIA,
  Maison-Blanche (actes présidentiels), BEA et Eurostat ont répondu. La veille
  a affiché 17 échéances à venir, dont neuf dates civiles Eurostat.
  L’agenda FOMC a livré trois horaires, dont le 9 décembre à 19 h UTC pour la
  décision et à 19 h 30 UTC pour la conférence. Le mois suivant était
  indisponible sur le site au moment du test et la couverture s’affichait
  comme partielle.
  [Agenda officiel de décembre](https://www.federalreserve.gov/newsevents/2026-december.htm)
- Les échéances Eurostat se rechargent avec la date civile publiée, par
  exemple l’inflation IPCH du 17 décembre. Aucune heure n’est ajoutée.
  [Calendrier de diffusion Eurostat](https://ec.europa.eu/eurostat/web/main/news/release-calendar)
- La BCE a échoué à la validation du certificat TLS. Le BLS a répondu HTTP
  403. GDELT a dépassé le délai lors de la négociation TLS, y compris au
  nouvel essai. Les trois sources apparaissent comme indisponibles.
- Les deux recherches Tavily sont restées désactivées lors de l’essai sur
  Internet. Les scénarios simulés couvrent la réservation et la réconciliation
  des crédits, le quota atteint, les résultats inconnus et l’attribution des
  liens publics. Le test n’a débité aucun crédit.

## Interface Windows

Un contrôle natif de la GUI V2 avec une source simulée a vérifié l’ouverture
depuis le menu, le démarrage de la collecte, la fermeture puis le rechargement
des lignes à la relance. La fermeture en cours de collecte a attendu la réponse
de la source active avant de quitter. La revue visuelle à 1 000 × 800 a vérifié
ensemble les échéances horaire et journalière, les contrôles et les états de
couverture.

## Campagne de régression hors ligne

- 949 tests unitaires dans la campagne principale, 28 tests Windows GUI,
  Lightstreamer et intégration dans le groupe isolé, et 22 tests dédiés au
  volet d’ordres manuels DEMO.
- Ruff, compilation Python, cohérence du pack SR Method 4.1, audit projet et
  contrôle du diff.
