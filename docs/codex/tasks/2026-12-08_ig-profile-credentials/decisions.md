# Décisions

- Le coffre IG enregistre chaque profil comme une seule entrée keyring contenant
  la paire de secrets et l'identifiant qui les lie. Les anciens enregistrements
  portant l'environnement restent lisibles. Les alias non qualifiés et la clé
  générique sont conservés sans attribution automatique.
- Le test emploie un adaptateur REST temporaire, limité à l'authentification, la
  lecture des comptes et la fermeture de session. Le test et la connexion de
  suivi sont exclusifs pour prévenir les effets de deux sessions concurrentes.
- Modifier un identifiant exige les deux secrets. Avec l'identifiant existant,
  modifier un champ secret conserve l'autre. Le dernier test est réinitialisé
  lors d'un remplacement et reste associé à la configuration testée.
- Le minuteur Qt de la page gouverne ensemble les secrets des profils et ceux
  des fournisseurs. Une valeur enregistrée révélée est en lecture seule et
  retirée du champ lorsqu'elle est masquée.
