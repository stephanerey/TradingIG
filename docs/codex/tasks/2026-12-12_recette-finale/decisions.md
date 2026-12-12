# Décisions de la passe

- Le lancement normal conserve le mode LIVE en lecture seule. La GUI V2
  accepte l’option `--enable-live-manual` pour ouvrir l’accès au pilote
  CFD France 40 EUR sur le compte LIVE actif. Les ouvertures demandent
  leur armement dans la session et chaque opération demande sa confirmation.
- Le transport manuel LIVE vérifie l’URL, le compte, la connexion et
  l’autorisation du worker juste avant l’appel. L’utilisation ordinaire
  de l’adaptateur IG se fait en lecture seule.
- Les références et les réservations LIVE sont isolées de DEMO, y compris
  pour deux comptes ayant le même identifiant fournisseur.
- Les fenêtres de replay discontinues sont analysées séparément. Chaque
  fenêtre part avec son préchauffage et son capital propres.
- Une surprise économique demande une publication et un consensus
  contemporains, avec période et unité identiques. La collecte
  distingue la réception locale de l’heure de publication.
