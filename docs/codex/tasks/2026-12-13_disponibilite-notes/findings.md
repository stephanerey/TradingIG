# Constats

- Les captures sont datées de 00 h 54 à Paris le dimanche 13 décembre.
  Le compte et la veille répondent. La connexion du flux compte ne
  renseigne pas à elle seule l’existence de nouvelles bougies par marché.
- Les trois contrats suivis sont `IX.D.CAC.OPTCALL.IP`,
  `IX.D.NASDAQ.IEN.IP` et `CC.D.CL.UME.IP`. La configuration avait
  notamment documenté la Barrière France 40 `IX.D.CAC.OPTCALL2.IP`.
  Les correspondances des trois variantes servent à l’affichage.
- Une lecture locale en mode SQLite lecture seule retrouve un score de
  **75/100** pour le France 40 en DEMO, évalué le vendredi 11 décembre à
  **21 h 42 à Paris**. L’échantillon des sept jours contient des
  évaluations d’une seule des cinq références. Le seuil de couverture
  globale explique l’ancien libellé indisponible.
- La lecture groupée publie les fiches exactes d’IG même lorsque des
  produits suivis manquent au catalogue. Elle vérifie les identités
  renvoyées. Une fermeture vient d’un état `CLOSED` de l’EPIC exact,
  avec source et heure de réception. [Fiches IG groupées](https://labs.ig.com/reference/markets.html)
