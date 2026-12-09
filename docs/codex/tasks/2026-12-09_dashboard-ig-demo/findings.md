# Constats

- La capture de l’ordre indique une confirmation IG DEMO et une position
  ouverte avec son stop et sa limite. Le tableau de bord affichait la
  projection de la simulation locale dans l’onglet « Suivi simulation ».
- Le contrôleur IG DEMO disposait déjà de la lecture des positions et de
  leur heure de contrôle. Il publie une nouvelle liste après chaque
  opération et invalide son cache au changement de compte, de session
  ou d’environnement. Le tableau de bord ne consommait pas cette projection.
- La confirmation de l’opération et le résultat financier de la
  simulation sont des preuves provenant de circuits différents.
