# Constats

- Le suivi du tableau de bord était alimenté par les tickets de
  simulation soumis. Le Scanner publiait déjà les états et les scores
  de marché, ainsi que l’identifiant et la validité de chaque signal.
- À réception d’une cotation, la disponibilité globale du Scanner peut
  revenir à l’état de préparation alors qu’une autre analyse du même
  instantané possède encore des preuves valides. Une cotation ne doit pas
  prolonger la validité d’un signal.
- Le Scanner rassemble les stratégies par marché de référence. Une
  analyse issue d’un produit de repli peut utiliser un EPIC différent.
  L’identité du signal sélectionné permet de relier la note et le motif
  à l’analyse exacte sans emprunter des niveaux à un autre instrument.
- Le moteur peut garder le dernier instantané après une interruption
  du flux. La supervision doit tenir compte de la connexion courante
  et de la génération du compte avant de présenter un résultat.
