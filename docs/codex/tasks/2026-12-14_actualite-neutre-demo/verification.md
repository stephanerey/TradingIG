# Vérification

- 1 543 tests réussis sous Windows. Le lot hors écran couvre 1 500
  tests. Les 43 tests du rendu et des tickets sensibles au moteur Qt
  passent en natif. Une tentative groupée hors écran a rencontré une
  erreur native PyQtGraph au chargement du tableau de bord de simulation.
  Les 11 cas de ce fichier passent séparément en Qt Windows.
- Le Scanner M1 et le workflow IG ouvrent un achat et une vente avec
  une preuve neutre et un courtier fictif. La note vaut zéro et son poids
  est retiré du classement. Un arrêt de la veille avant soumission bloque
  le ticket déjà préparé. Le journal DEMO ne qualifie pas LIVE.
- La régression Qt vérifie la note neutre, le candidat attaché au contrat
  France 40, l’arrêt de la veille, le retrait du consentement et le
  passage à LIVE. Le rejeu en lecture seule du 14 décembre valide la
  preuve neutre en journée et le veto sur l’échéance sans heure le soir.
- Les fiches enrichies corrigent une catégorie Barrière erronée sur un
  CFD. Les Barrières attestées gardent leur classification. Le scénario
  Qt d’initialisation charge les fiches exactes des quatre produits DEMO
  et conserve les listes personnalisées et les listes vidées au rechargement.
- Ruff sur `src` et `tests`, compilation Python, vérification du diff,
  carte générée et audits SR Method 4.1 réussis.

La recette en séance reste à faire lors de la prochaine relance de
TradingIG avec le compte IG DEMO.
