# Décisions

- Garder l’analyse qualifiée visible jusqu’à sa péremption, y compris
  pendant les réceptions de graphiques et la mise à jour d’un autre marché.
  Distinguer une réception récente de graphique et une cotation exacte
  dont l’heure est attestée.
- Sur HTTP 500 groupé, traiter les références en priorité, avec un
  maximum de huit lectures unitaires dans le lot. Tolérer un HTTP 500
  unitaire isolé. Un deuxième HTTP 500 unitaire, un refus d’accès, un
  quota ou une panne de transport arrête le repli.
- Laisser l’utilisateur redimensionner Cours, Technique et Actualité.
  Le rafraîchissement du texte conserve la largeur choisie.
- Enregistrer les frais estimés dans leur configuration existante.
  Un champ vide signifie inconnu. Une valeur explicite garde toute sa
  précision et affiche au moins deux décimales.
- N’utiliser pour le classement que des preuves de veille intrajournalières
  encore valides et rattachées au marché. Une preuve absente ne fournit
  aucun score favorable. Les autorisations et contrôles d’ordre
  restent appliqués au compte et au contrat.
