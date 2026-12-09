# Constats

- La comparaison économique existante conserve le signal technique,
  le contexte à sa réception, les refus et les exécutions. Le rapport
  de console les agrège par variante. Le rapprochement détaillé doit
  utiliser l’identifiant du signal puis celui de la position de simulation.
- Un refus peut correspondre à un signal exécuté par une autre variante.
  Cette trace concerne cette variante et son propre portefeuille au moment
  du signal. En l’absence d’exécution correspondante, aucun PnL individuel
  ne peut être déduit du refus.
- La comparaison historique de la capacité doit utiliser le capital d’un
  même portefeuille, les positions déjà occupées et les réceptions des
  sorties. Additionner les simulations indépendantes masquerait ces effets.
- Le cas fictif utilise des instruments distincts et une seule devise
  de simulation. Il permet de contrôler les plafonds sans inférer de
  corrélation de marché, de conversion de devises ou de marge IG.
