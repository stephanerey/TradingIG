# Constats de la veille mondiale

## Vérification des sources publiques du 8 décembre 2026

| Source | Résultat observé sur le poste |
| --- | --- |
| Fed, communiqués monétaires | Flux accessible, 15 titres. [Flux RSS](https://www.federalreserve.gov/feeds/press_monetary.xml) |
| BCE, communiqués | La validation du certificat TLS a échoué lors de l’essai. [Flux RSS](https://www.ecb.europa.eu/rss/press.html) |
| Banque d’Angleterre | Flux accessible, 50 titres normalisés avec heure de publication. [Catalogue RSS](https://www.bankofengland.co.uk/rss), [flux d’actualités](https://www.bankofengland.co.uk/rss/news) |
| Banque du Japon | Flux accessible, 42 titres. Certains liens de publication utilisent HTTP dans le flux. Leurs équivalents HTTPS conservent le même hôte officiel. [Flux RSS](https://www.boj.or.jp/en/rss/whatsnew.xml) |
| Conseil de l’UE | Flux accessible, 20 titres. L’horodatage reçu indique la dernière mise à jour. [Flux RSS](https://www.consilium.europa.eu/en/rss/pressreleases.ashx) |
| EIA | Flux *Today in Energy* accessible, 17 titres. [Flux RSS](https://www.eia.gov/rss/todayinenergy.xml) |
| Calendrier FOMC | Trois horaires vérifiés, le 9 décembre à 19 h UTC pour la décision et 19 h 30 UTC pour la conférence, puis le 30 décembre à 19 h UTC pour le compte rendu. La page de janvier 2027 renvoyait HTTP 404. La couverture était partielle à l’horizon de collecte. [Calendrier de décembre](https://www.federalreserve.gov/newsevents/2026-december.htm) |
| BLS | Le flux iCalendar a renvoyé HTTP 403 lors de l’essai. [Documentation](https://www.bls.gov/help/hlpiCAL.htm), [flux iCalendar](https://www.bls.gov/schedule/news_release/bls.ics) |
| BEA | Calendrier accessible, six échéances dans la fenêtre. [Documentation](https://www.bea.gov/news/schedule/icalendar), [flux iCalendar](https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics) |
| Eurostat | Calendrier accessible, 11 échéances dans la fenêtre. Deux collectes ont produit les mêmes observations. L’iCalendar porte des dates civiles et régénère ses identifiants entre deux appels. [Calendrier de diffusion](https://ec.europa.eu/eurostat/web/main/news/release-calendar), [flux iCalendar](https://ec.europa.eu/eurostat/o/calendars/eventsIcal?theme=0&category=2) |
| Maison-Blanche | Le flux officiel des actions présidentielles est accessible, avec 30 titres datés et des liens sur son hôte HTTPS. L’essai du RSS à la racine a renvoyé HTTP 404 et celui de l’API WordPress HTTP 403. La couverture retenue porte sur les actes présidentiels. [Actions présidentielles](https://www.whitehouse.gov/presidential-actions/), [flux RSS](https://www.whitehouse.gov/presidential-actions/feed/) |

## Découverte de publications et de reprises

- Tavily exécute deux recherches thématiques, l’une ciblant
  `realDonaldTrump` sur X et Truth Social et l’autre `elonmusk` sur X. Un lien
  de publication attribuable au compte est signalé comme « Lien original
  repéré ». Les articles nommant la personne restent des reprises non
  confirmées. La vérification du lot utilise des réponses simulées.
  [Documentation Tavily Search](https://docs.tavily.com/documentation/api-reference/endpoint/search)
- GDELT DOC sert à découvrir des articles mondiaux, y compris de la presse
  régionale et multilingue. La requête couvre sanctions, droits de douane,
  perturbations du transport maritime, approvisionnement pétrolier et
  restrictions à l’exportation. L’heure de son indexation ne renseigne pas
  l’heure de publication. Deux essais publics depuis le poste ont expiré
  pendant l’établissement de la connexion TLS.
  [Documentation GDELT DOC](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/)
