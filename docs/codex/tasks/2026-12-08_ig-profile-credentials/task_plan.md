# Correctif des profils IG dans la GUI V2

Périmètre autorisé : édition des profils IG DEMO et LIVE, test REST en
lecture seule sur action explicite et retrait de la clé IG générique du
parcours. Lancement local et publication sur la branche de continuité.

Compétences SR 4.1 : `aurora-diagnose`, `aurora-architecture-check`,
`aurora-ui-visual-qa`. Le vérificateur SR navigateur est désactivé pour ce
projet desktop. Le parcours sera vérifié dans Qt avec un coffre simulé.

1. Vérifier les lecteurs, écrivains, fallbacks et consommateurs IG.
2. Partager le coffre par environnement entre l'édition, le test et la connexion.
3. Vérifier le masquage, les modifications partielles, la compatibilité des
   entrées historiques qualifiées et la préservation des autres fournisseurs.
4. Exécuter la régression Windows, documenter, publier et lancer la GUI V2.

Les tests utilisent exclusivement des valeurs fictives et des adaptateurs
simulés. La validation authentifiée est réservée à l'utilisateur.
