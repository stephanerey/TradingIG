# Audit des identifiants IG

- Le gestionnaire générique résolvait `IG_API_KEY` via le coffre fournisseur puis
  l'environnement. En V2, le contrôleur exigeait un profil complet mais donnait
  priorité à cette clé générique pour DEMO comme pour LIVE.
- La GUI historique enregistrait une copie par environnement et une autre par
  identifiant. Le repli par identifiant de keyring pouvait franchir les
  environnements lorsque les deux profils partageaient le même identifiant.
- OpenAI et Tavily utilisent des entrées au nom de chaque fournisseur dans un
  autre service keyring. Aucun accès aux valeurs réelles pendant l'audit.
