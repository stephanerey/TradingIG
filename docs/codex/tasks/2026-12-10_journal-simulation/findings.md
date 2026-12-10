# Constats

- La proposition journalisée conservait le signal retenu et le contrôle
  lors de la soumission. Les motifs de l’attente et les premières
  décisions restaient dans le brouillon en mémoire.
- Une clôture persistait l’état et le lien de la position. Le tableau
  pouvait retrouver le PnL dans la session courante mais perdait ce
  chiffre sans session restaurée.
- Les preuves proviennent de l’évaluation du ticket et de la position
  clôturée par le simulateur. La cote utilisée pour simuler l’entrée
  peut être reçue avant le clic de confirmation. Le journal date donc
  la soumission au moment où le moteur reçoit la demande confirmée.
