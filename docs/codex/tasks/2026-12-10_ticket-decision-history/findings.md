# Constats

- Le suivi affichait le dernier état du brouillon. Une nouvelle cotation
  pouvait faire disparaître le motif affiché auparavant.
- Le moteur de risque calcule déjà la perte estimée, le budget et les
  compteurs d’exposition. Le journal encode les mêmes faits lorsque le
  ticket est soumis. Le brouillon peut les afficher à partir de la
  décision existante et laisse vides les faits indisponibles.
- La chronologie suit l’ordre des observations et conserve leurs heures
  UTC. Elle relève les changements significatifs malgré la cadence de
  la cotation et des mises à jour de la veille.
