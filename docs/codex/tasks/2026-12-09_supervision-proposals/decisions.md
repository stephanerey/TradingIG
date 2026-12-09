# Décisions

- Conserver l’onglet du tableau de bord. Une sélection suffit pour lire
  les transitions et une ligne de position retrouve sa proposition par
  corrélation enregistrée. Les filtres s’appliquent aux dossiers chargés.
- Utiliser `simulation` comme environnement d’exécution, avec une clé de
  portée interne issue de l’environnement du flux et de la référence
  de compte déjà opaque. Le schéma SQLite reste identique.
- Conserver les états et motifs tels qu’enregistrés et leur ordre d’ajout
  pour départager les horodatages identiques. Les montants utilisent la
  projection de la session lorsque le lien exact peut être établi.
- Exécuter les lectures existantes en arrière-plan. Un changement de
  compte vide le contenu affiché et écarte les données encore en cours de
  lecture pour l’ancien compte. Un changement enregistré dans le journal
  relit automatiquement le tableau sans attendre le rafraîchissement
  périodique des diagnostics.
