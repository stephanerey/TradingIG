# Vérification

- 1 606 tests réussis sous Windows. La campagne hors écran couvre 1 559
  cas unitaires et l’intégration de simulation locale. Quarante-six cas
  Qt Windows ont été exécutés séparément pour la vue, la navigation,
  l’historique, les tickets et les commandes manuelles protégées. Un cas
  Historique a échoué de manière intermittente dans une première campagne
  complète hors écran et a réussi en campagne complète instrumentée et
  dans le groupe Windows natif. Le test d’intégration de l’ordre DEMO
  utilise un transport simulé et complète ces résultats.
- Le contrôleur consultatif et le fournisseur sont exercés sur SQLite
  temporaire et transports simulés. La recette couvre la veille calme,
  la panne IA, le budget partagé, la révision tardive, la reprise de
  session, la publication importante suivie d’un démenti, et les plans
  en formation. Les espions sur les circuits de mutation constatent zéro
  appel par le parcours consultatif en mode automatique.
- `python scripts/replay_market_plans.py` retrouve le refus France 40 à
  8 h 27 et le cas vendeur symétrique à 0,54 R. Le test du Scanner garde
  67,65/100. Le ticket et le remplissage simulés retrouvent 3,20 de perte
  avec le Bid à 100, l’Ask à 101 et le stop au Bid à 98.
- Les comparaisons couvrent deux contrats puis l’absence de contrat. La
  Barrière à KO fixe distingue la perte projetée au stop et la prime au KO
  lorsque les deux cotations sont fraîches et rapprochées. Le sous-jacent
  seul ne chiffre pas la prime future d’une Option.
- La capture de la vraie fenêtre Qt Windows est produite dans
  `.codex_artifacts/market-plans-0827-windows.png`. La courbe de fond
  et l’annonce Fed affichées dans cette recette sont synthétiques.
- Ruff, compilation Python, vérification du diff, carte du dépôt et
  audits SR Method 4.1 réussis.

La validation en séance avec les autorisations et le modèle OpenAI du
poste reste à faire. Pour mesurer la valeur prédictive, le moteur doit
observer des décisions datées sur des séances communes.

## Contrats vérifiés et suivi des requêtes

- 1 590 tests unitaires hors écran, 51 cas Qt Windows en processus
  natifs séparés et 2 tests d’intégration réussis. Une campagne
  hors écran avait rencontré une exception native PyQtGraph au test
  de supervision de la simulation. Les quatre cas de ce fichier
  passent en Windows natif.
- Les transports simulés vérifient les permissions et la confirmation
  DEMO et LIVE, deux contrats du même sous-jacent avec leurs propres
  bougies, la réconciliation sans réémission, le refus après changement
  des niveaux d’un signal, et la lecture du carnet dans la devise du
  compte. Les tests OpenAI vérifient l’affichage pendant un appel,
  le retour, le masquage et l’annulation de la seconde requête.
- La capture Windows du journal IA utilise des données de test.
  `.codex_artifacts/openai-requests-windows.png`.
- Ruff, compilation, diff et contrôles SR Method 4.1 réussis.
