# Du signal au plan de trade

- Périmètre validé par la demande du 16 décembre et sa spécification jointe. Base de comparaison `436d45b`. Premier lot consultatif sur cinq sous-jacents, diagnostic en lecture seule et recette Windows.
- SR Method 4.1 avec `aurora-lot-runner`, `aurora-architecture-check` et `codex-tradingig-analysis-scanner`.
- L’interface d’analyse consomme les séries et cotations IG existantes, la veille publique et le catalogue. Le rafraîchissement, les alertes et le journal ont un parcours indépendant du Scanner exécutable. Les seuils, droits et réglages par compte, secrets, commandes courtier et publication du dépôt sont hors périmètre.
- La synthèse OpenAI est groupée, utilisable sur demande et automatisable selon les préférences et le budget partagé. Les observations et le résultat sont vérifiés dans la session qui les a produits. Une synthèse tardive est journalisée avec son statut.
- La recette couvre le calcul du prix exécutable, les transitions, la panne IA, les preuves d’événement, la comparaison des contrats, le journal et l’isolation des commandes IG. Vérifier la vue par une capture Windows et regrouper la validation humaine en fin de lot.

## Suite de validation du 16 décembre

- Examiner les décisions sur l’or à 18 h 45 et suivre les échanges OpenAI
  dans Diagnostics. Conserver les horaires et les résultats dans le journal.
- Étendre le parcours d’exécution existant aux CFD suivis qualifiés sur
  DEMO et LIVE, selon le choix validé. Vérifier la réconciliation, le
  plafond de portefeuille, la séparation entre comptes et le ticket.
- Donner un état et un motif en couleur dans le Tableau de bord, les Plans
  de marché et Diagnostics. Exercer les deux environnements sur des
  transports simulés.
