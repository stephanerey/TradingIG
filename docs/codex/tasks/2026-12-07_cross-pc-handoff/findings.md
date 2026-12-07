# Constatations

- Dépôt local propre sur `docs/gui-v2-prd`, HEAD initial
  `9abbd8ed80bec39868964ce913d4a0172932757a`, aligné avec la référence distante.
- Aucun changement de code non committé n'a été trouvé.
- Le runtime hors Git contenait une base SQLite de 991 166 464 octets, des caches
  marché/historique, une configuration sans secrets mais avec identités locales,
  et environ 1,46 Go de logs.
- Les secrets sont stockés par conception dans le keyring Windows et ne peuvent ni
  ne doivent être transportés via GitHub.
- La base contient notamment 134 088 événements de journal, 37 884 évaluations de
  stratégie et 10 953 bougies. Les tables d'expériences R11 sont encore vides.
- Le prompt R11 existait dans les fichiers sauvegardés ChatGPT mais pas dans Git.
- R10 reste implémentée et testée hors ligne, avec onze validations humaines
  groupées non exécutées.
