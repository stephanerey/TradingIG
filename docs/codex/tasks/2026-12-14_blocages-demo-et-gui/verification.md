# Vérification

- 1 516 tests réussis sous Windows. Le lot hors écran couvre 1 484 tests.
  La géométrie de la fenêtre, les 30 tests du panneau d’ordres et le test
  d’intégration des ordres en attente passent sous Qt Windows natif. La
  passe groupée hors écran a rencontré le même plantage natif du dialogue
  déjà documenté le 12 décembre.
- La chaîne Scanner M1, qualification de la note d’actualité, ticket,
  journal et confirmation a ouvert une position chez un courtier fictif.
  Avec les mêmes données techniques et sans la preuve de la note, le
  signal reste en attente. L’ordre assisté du scénario ne qualifie pas
  LIVE. Le coût standard est borné au contrat exact en DEMO et exige sa
  cotation fraîche. Un tarif explicitement saisi garde la priorité.
- Sur 500 bougies et 100 mises à jour du catalogue, le scénario reproduit
  400 retracés et environ 5 secondes de blocage. Après correction, les
  mêmes mises à jour prennent environ 10 ms. Les bougies arrivées sur un
  autre onglet s’affichent au retour. Pour 60 mises à jour de la même
  minute, le contrôle d’indicateurs passe de 60 à une reconstruction.
- Le test de journal bloque volontairement une boucle Qt isolée. Il
  vérifie un relevé de pile unique et la trace de reprise. Le journal
  technique réessaie l’initialisation après un échec transitoire et la
  réutilise après réussite.
- Ruff sur `src` et `tests`, compilation Python, vérification du diff,
  régénération de la carte et audits SR Method 4.1 réussis. Le lint
  global signale des écarts déjà présents dans les scripts SR.

La session IG ouverte a été observée en lecture seule. La reprise en
séance et la confirmation par IG DEMO se vérifient après relance.
