# Supervision de la simulation, R11-03

## Objet du lot

Rendre utilisable l’onglet de suivi de la simulation existant. Montrer
une ligne par proposition journalisée, les motifs lisibles, des filtres,
le détail complet des transitions et les liens attestés avec les
positions. Utiliser uniquement des chiffres présents dans les projections
de la session locale et distinguer l’historique disponible après relance.
Le suivi se rafraîchit avec la session et reste isolé par compte et
environnement. La préparation, les règles de trading et les accès IG
restent hors du périmètre de ce lot.

## Sources et écart constaté

Le tableau de bord possède déjà une vue R10. Elle expose trois tables
techniques et les cinq dernières transitions de chaque proposition,
tronquées à cinquante au total. Le journal des propositions est alimenté
par les soumissions de simulation confirmées depuis les valeurs suivies.
Le Scanner ne publie pas ses observations comme propositions dans ce
journal. Les anciennes archives n’attestent pas le sens, les niveaux ou
le risque estimé sur toutes les propositions.

## SR 4.1

Routes mutation, interface, mémoire et vérification. Guide
`aurora-ui-visual-qa` et compétence projet `codex-tradingig-paper-execution`.
Les composants Qt existants fournissent l’affichage et les événements de
session. La lecture porte sur une fenêtre bornée du journal existant.

## Preuves attendues

- Scénario local avec détection, refus au plafond, simulation exécutée
  et clôture. Les transitions gardent leur identité et restent visibles
  sans doublon. Une position retrouve sa proposition par identité exacte.
- Deux comptes et des enregistrements intercalés gardent leurs propres
  fenêtres. Les positions et montants IG ne sont pas joints aux preuves
  de simulation. Une absence de données se distingue d’un résultat vide.
- Contrôles en Qt hors ligne, FR/EN, lisibilité Windows à 100 % et 125 %,
  tests de régression et audit SR.
