# Décisions

- Admettre les premières versions des bougies STREAM clôturées, avec la
  réception réellement enregistrée. L’empreinte du dataset porte sur les
  prix, l’ordre des bougies et les réceptions lorsqu’elles sont fournies.
  Les corrections postérieures ne réécrivent pas cette expérience.
- Évaluer la stratégie technique à la clôture, puis fixer la date de
  décision à la disponibilité de la bougie. Respecter l’expiration de la
  stratégie. La première ouverture exploitable suit strictement la
  décision. Les variantes filtrées relisent le contexte à l’ouverture.
- Utiliser une position de simulation au plus par variante et un capital
  de simulation indépendant. Le RiskEngine applique les mêmes limites
  à chaque variante. L’exposition monétaire par point, le spread, le
  glissement et les frais sont des hypothèses indiquées par l’opérateur.
  Le côté manquant du carnet est reconstitué à partir du spread fixe.
- Les ordres valides conservent les niveaux de la stratégie. Le stop prime
  en cas de double touche dans une bougie. Un gap défavorable peut dégrader
  le prix du stop. Un chemin incomplet et une clôture en fin de fenêtre
  reçoivent des mentions distinctes. Les frais de détention hors modèle,
  la liquidité réelle et l’ordre intrabougie restent inconnus.
- Exposer le lot par une commande locale, avec exemple autonome et
  partition chronologique de test facultative. Ce sous-lot n’ajoute pas
  d’action dans la GUI. Le lancement et les déclenchements du travail
  courant feront l’objet du point ultérieur demandé.
