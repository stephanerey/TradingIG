# Ordres manuels CFD en DEMO

## Portée

Première livraison du plan `DEMO_manuel_et_veille_mondiale.md`. Le ticket manuel couvre l’ouverture BUY/SELL, le resserrement du stop et la clôture intégrale sur l’instrument pilote France 40. LIVE reste verrouillé. Les flux d’actualité, la notation et le replay correspondent aux lots suivants.

## SR Method 4.1

Routes `EXECUTE_LOT`, `DIAGNOSE`, `VERIFY` et `CLOSEOUT`. Guides `aurora-lot-runner`, `aurora-architecture-check`, `aurora-ui-visual-qa` et `codex-tradingig-supervised-demo-gate`. Lire les autorités produit, isoler le transport, coordonner risque et interface, tester avec courtier simulé, mettre à jour l’état de reprise et publier sur la branche de suivi.

## Passes

- [x] Transport IG DEMO vérifiant compte, instrument et session.
- [x] Ticket, garde de risque, journalisation durable et réconciliation.
- [x] Parcours GUI V2, confirmation et verrouillage des ouvertures.
- [x] Vérifications hors réseau et mise à jour des références SR.
- [ ] Validation humaine BUY et SELL sur le compte IG DEMO.

Les clés locales et la validation opérateur sur le compte DEMO sont hors des manipulations de développement. La validation humaine reste en attente avant de considérer le parcours courtier comme vérifié.

## Complément du ticket CFD — limite de prise de bénéfice

Correction demandée après lecture du ticket dans la GUI V2. Réutiliser les
règles de distance IG et ajouter une limite facultative en points au ticket,
à la confirmation, à l’ordre et à la relecture. Le KO appartient au produit
Barrière et exige sa propre qualification, comme prévu au plan validé.

- [x] Relier la limite facultative de la saisie au transport DEMO et à la relecture.
- [x] Afficher en cours de saisie la perte au stop et le gain à la limite en EUR. Réutiliser la valeur du point qualifiée et afficher séparément le risque retenu à la confirmation.
- [x] Vérifier BUY, SELL, limite absente, limite invalide, stop modifié et reprise.
- [x] Contrôler le rendu Qt et enregistrer les résultats.

## Correction du faux blocage multi-compte

Routes `diagnosis`, `mutation`, `architecture`, `ui`, `memory` et `verification`.
Guides `codex-tradingig-supervised-demo-gate` et `aurora-ui-visual-qa`.
Le compte DEMO sélectionné est plat. IG expose deux comptes CFD EUR activés.
Le contrôle de coexistence masquait la cause sous un message d’exposition.

- [x] Autoriser le compte sélectionné à préparer le pilote. Réserver atomiquement
  un seul compte pour les ouvertures dans le journal existant.
- [x] Montrer les positions hors pilote en lecture seule et distinguer position,
  ordre en attente, périmètre du compte et lecture insuffisante.
- [x] Vérifier les gardes avec transport simulé et reproduire en lecture seule
  la préparation sur le compte DEMO observé, sans soumettre d’ordre.

## Annulation avant l’envoi après confirmation

Routes `diagnosis`, `mutation`, `ui`, `memory` et `verification`. Guides
`codex-tradingig-supervised-demo-gate` et `aurora-ui-visual-qa`. Le journal
montre une tentative annulée avant l’envoi. L’absence de motif enregistré
empêche d’attribuer avec certitude l’annulation historique.

- [x] Distinguer une variation du cours indicatif d’une hausse du risque
  d’un ordre au marché avec distances relatives. Conserver les vérifications
  de compte, de fraîcheur, de risque maximal confirmé et de géométrie.
- [x] Journaliser le motif assaini d’une annulation et afficher clairement
  l’issue du dernier envoi, y compris après un rafraîchissement des positions.
- [x] Rejouer les cas BUY et SELL avec transport simulé, puis vérifier les
  contrôles IG DEMO en lecture seule avec interception des écritures.

## Positions ouvertes et rapprochement IG

Routes `diagnosis`, `mutation`, `ui`, `memory` et `verification`. Guides
`codex-tradingig-supervised-demo-gate` et `aurora-ui-visual-qa`. La position
confirmée est visible dans le ticket manuel. La vue principale de GUI V2
présente encore une seconde copie des positions de simulation.

- [x] Rapprocher en lecture seule la position du journal, de l’API IG DEMO et
  du compte présenté dans My IG.
- [x] Alimenter **Positions ouvertes** avec l’unique état lu chez le courtier.
  Garder Simulation comme vue de simulation et le ticket manuel comme vue
  de saisie et de gestion DEMO.
- [x] Vérifier actualisation, changement de compte, ouverture confirmée et
  clôture simulée. Contrôler le rendu.

## Historique des ordres et clôture opérateur

Routes `diagnosis`, `mutation`, `ui`, `memory` et `verification`. Guides
`codex-tradingig-supervised-demo-gate` et `aurora-ui-visual-qa`. La clôture est
confirmée dans le journal et l’activité IG. L’onglet Historique des ordres était
un emplacement vide. Raccorder la lecture IG DEMO du compte sélectionné.

- [x] Lire les 30 derniers jours d’activité de positions IG DEMO dans une
  requête bornée et distinguer un historique tronqué ou indisponible.
- [x] Afficher ouverture, modification et clôture avec l’heure, le marché,
  le sens, la quantité, le cours exécuté lorsqu’il est disponible et le statut.
- [x] Reconnaître le format localisé du relevé de clôture pour que le risque
  journalier puisse être vérifié avant une nouvelle ouverture.
- [x] Vérifier la clôture existante en lecture seule et tester le changement
  de compte, la reconnexion, l’indisponibilité, l’affichage et la régression.
