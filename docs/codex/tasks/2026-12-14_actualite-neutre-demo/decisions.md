# Décisions

- Stéphane autorise un signal technique en l’absence d’actualité
  directionnelle. La règle s’applique au pilote CFD France 40 EUR DEMO.
  Une preuve neutre exige les flux Insee et Eurostat à jour, des lectures
  utiles au marché, aucune actualité pertinente en suspens et un risque
  calendrier qualifié. Une preuve directionnelle reste prioritaire.
- Le contexte neutre n’entre pas dans le classement pondéré. Les autres
  composantes et le seuil du compte continuent de s’appliquer. La voie
  neutre est refusée si aucun autre critère n’a de poids configuré.
- La preuve est portée par le ticket jusqu’à l’envoi et journalisée
  avec la proposition. L’origine DEMO dédiée est exclue de la
  qualification de l’ouverture LIVE.
- Le code utilise la sélection du Scanner pour initialiser les listes
  CFD DEMO neuves. Une liste vidée est mémorisée comme une sélection
  explicite. Une ancienne clé déjà effacée ne peut plus être distinguée
  d’une liste jamais créée.
