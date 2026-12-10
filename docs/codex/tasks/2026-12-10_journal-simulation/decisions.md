# Décisions

- Augmenter la provenance du journal SQLite existant. Les formats
  versionnés et bornés conservent les codes de motif, les identifiants
  du signal, les heures UTC et les montants Decimal attestés.
- Transmettre l’instantané lors de la demande d’ouverture manuelle.
  Le journal reçoit ces faits si la demande passe la confirmation et
  entre dans la session de simulation. Le brouillon seul reste volatil.
- Retrouver la sortie finale et le résultat net total de la position,
  y compris après une clôture partielle. La quantité affichée est la
  quantité initiale. La provenance est corrélée par proposition et par
  identifiant exact de position.
- Les anciens dossiers restent lisibles avec les preuves disponibles.
  Leur historique est conservé dans son état d’origine.
