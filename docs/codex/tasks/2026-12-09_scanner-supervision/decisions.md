# Décisions

- Afficher une ligne par marché du Scanner dans l’onglet existant et
  mettre l’état et le motif en premier. Les données détaillées d’un
  signal restent consultables à partir de la ligne.
- Afficher une surveillance ou un candidat selon la décision déjà rendue
  par le Scanner. Les stratégies contradictoires, le veto, l’expiration
  et les causes de données insuffisantes sont explicites.
- Accepter les instantanés correspondant à la génération active. La mise
  à jour de la ligne à l’heure d’expiration utilise un minuteur local à
  échéance unique lorsque l’onglet est visible.
- Le suivi du Scanner présente l’état de la session. Le journal de
  simulation conserve l’identité et les transitions des tickets soumis.
