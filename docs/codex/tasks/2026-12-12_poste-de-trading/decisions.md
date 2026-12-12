# Décisions d’implémentation

- Réutiliser la configuration JSON et le journal SQLite, sans migration
  de schéma. Les préférences du compte et les événements utilisent un
  périmètre pseudonymisé distinct entre DEMO et LIVE.
- Valoriser le montant engagé en notionnel brut, en EUR sur le pilote.
  Avant envoi, le contrôle compte aussi les ordres en attente et refuse
  d’ouvrir si une réponse précédente doit être réconciliée.
- Réutiliser le contrat France 40 CFD EUR à 0,50 contrat. Les réglages
  n’infèrent ni taille ni valeur du point pour les autres produits.
- Persister la suspension automatique en revenant à Lecture seule sur
  le compte. Le travail de réconciliation reprend avec le compte exact.
- Laisser OpenAI en consultation. Le moteur des ordres dépend des
  preuves déterministes du Scanner, du calendrier, du risque et d’IG.
  La limite par jour UTC compte les tentatives et s’applique à tous les
  comptes de la même installation.
