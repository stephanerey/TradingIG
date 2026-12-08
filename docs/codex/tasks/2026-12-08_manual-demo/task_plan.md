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
