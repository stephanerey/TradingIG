# Données de référence au démarrage

L’utilisateur demande de réduire les cases vides de l’US Tech 100 et du
Pétrole US. Le chargement de fiches doit tolérer une réponse IG partielle.
Une note de consultation peut être recalculée sur les bougies M1 clôturées
du compte actif. Un cours du marché de référence doit indiquer sa provenance
lorsque le cours exact du contrat est absent.

- Vérifier le chargement partiel et les diagnostics du catalogue.
- Réutiliser le calcul technique sur les archives contiguës, avec l’heure
  des bougies servant au calcul et une durée de validité d’affichage.
- Aligner la santé de la veille sur l’instantané réellement affiché.
- Vérifier l’interface et les garde-fous du passage d’ordres avec des
  fournisseurs fictifs. L’archive reste hors du parcours d’exécution.

SR Method 4.1 et skill local `codex-tradingig-analysis-scanner`.
La preuve sur les bougies réelles utilise SQLite en lecture seule.
