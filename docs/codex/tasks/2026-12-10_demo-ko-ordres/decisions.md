# Décisions

- Réutiliser le pilote France 40 CFD EUR, quantité 0,5, pour les ordres
  STOP et LIMIT. Les créations et modifications exigent l’armement des
  ouvertures. Chaque action demande une confirmation distincte.
- L’ordre natif est géré chez IG après confirmation. Le risque, la
  géométrie du seuil, l’échéance et l’état du compte sont revérifiés avant
  envoi. Le resserrement protège le stop et la modification conserve le
  type d’ordre, l’échéance et la limite lorsqu’elle est laissée vide.
- La réservation SQLite couvre les effets à confirmer. En cas de retour
  ambigu il faut relire IG. Une activité non liée reste une observation.
- La Barrière est un parcours de qualification en lecture seule. La
  prime et les montants utilisent une cotation fraîche de l’EPIC exact,
  son KO et la valeur du point attestée.
