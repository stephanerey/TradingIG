# Constats

- Le tableau de bord V2 recevait déjà un modèle R10, sous l’onglet
  de suivi. Trois tableaux bruts répétaient les identifiants. Le détail
  ne conservait que cinq transitions par proposition et cinquante au total.
- Le chemin normal de simulation utilisait l’environnement de cotation
  du ticket comme environnement d’exécution dans `trade_proposals`.
  L’insertion était rejetée par le schéma SQLite qui exige `simulation`.
- La requête appliquait le plafond de résultats avant de filtrer par
  compte. D’autres comptes pouvaient retirer des résultats de la fenêtre.
  La lecture du tableau, des diagnostics et de Strategy Lab partageait
  le thread de l’interface et pouvait retarder ses interactions.
- Une position locale porte un identifiant séquentiel pouvant réapparaître
  dans une autre session. L’intention exacte et le produit attestent le
  lien avec la position et son résultat dans le journal courant.
- Le Scanner calcule des signaux. Le chemin V2 actuel crée les propositions
  journalisées à partir de tickets de simulation confirmés et soumis au
  contrôleur. Les filtres appliqués avant ce point n’ont pas d’inscription
  dans ce journal. Le motif d’un refus de risque journalisé peut être exact
  même si le compteur d’exposition de la décision n’a pas été persisté.
