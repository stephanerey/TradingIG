# Post-mortem des décisions simulées

## Lot validé

Premier volet de supervision R11-02. Rapprocher décision, attente, refus,
entrée et clôture simulées sur les trois variantes déjà livrées. Rendre
visibles le délai d’entrée, les frais, le spread du modèle, l’incertitude
de l’exécution et la disponibilité du contexte. Un refus ne reçoit une
issue que si une variante comparable a réellement simulé ce signal.

Ajouter un scénario de validation de capacité sur trois références
distinctes, en rejouant le portefeuille entier pour les plafonds 1, 2 et
3. Utiliser un capital commun, les mêmes coûts et les mêmes flux fictifs.
Contrôler l’ordre des entrées au même instant, la réception des sorties,
le risque engagé et les motifs du plafond.

## SR 4.1

Passes mutation, architecture, passage de lot, mémoire et vérification.
Guides aurora-lot-runner et aurora-architecture-check, compétence projet
codex-tradingig-paper-execution. Rapport hors ligne sur demande dans la
commande existante, export explicite et borné. Aucun changement de courtier,
de collecte, d’automatisation GUI, de schéma SQLite ou de budget fournisseur.

## Preuves attendues

- Identité exacte du signal, de sa variante et de la position de simulation.
  Les chiffres proviennent des exécutions simulées. Les prix non mesurés,
  les observations absentes et les refus restent reconnaissables.
- Couverture et retards mesurés depuis les réceptions, sans attribuer
  rétroactivement des actualités aux décisions.
- Expérience fictive déterministe avec trois candidats simultanés et
  application des plafonds à un portefeuille commun.
- Contrôler le rapport et l’export locaux, la lecture SQLite, les régressions
  hors ligne et le blocage des opérations courtier.
