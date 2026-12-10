# Décisions

- Conserver un brouillon par contrat exact en mémoire pour la session
  courante. Un changement de compte, d’environnement ou de génération
  réinitialise ces brouillons. Retirer un produit suivi retire son ticket.
- Réutiliser l’évaluation du ticket pour alimenter la ligne en lecture
  seule. La cotation périmée ou la fin de fenêtre peuvent modifier l’état
  même en l’absence d’une nouvelle publication.
- Depuis le tableau, ouvrir le brouillon exact. L’action manuelle du
  ticket reste le seul chemin de confirmation et de soumission locale.
