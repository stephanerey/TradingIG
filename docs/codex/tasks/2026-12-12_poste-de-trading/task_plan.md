# Poste de trading V2

L’objectif validé est de réunir veille, valeurs suivies, propositions et carnet
sur le Tableau de bord. Les autorisations et limites appartiennent aux
Paramètres. La validation utilisateur en séance arrive après le lot groupé.

1. Paramètres atomiques par compte et politique d’exposition déterministe.
2. Veille automatique, synthèse sourcée et analyse IA bornée par préférence.
3. Cycle journalisé du signal qualifié à la confirmation et au carnet IG.
4. Tableau de bord unique, accès aux détails et aux paramètres, preuve Qt.

Périmètre du développement dans `E:\PLDesign\IG_trading`. Réutiliser le
pilote CFD exact et le journal append-only. Le montant engagé est un
notionnel brut dans la devise du compte, affiché avec sa définition.
L’activation sur un compte, les appels payants et l’envoi authentifié
relèvent de la recette de Stéphane. Aucun appel de ce type pendant ce lot.

Règles projet appliquées sur l’isolation des comptes, le risque,
la persistance et la provenance Scanner. Skills locaux
`codex-tradingig-accounts-risk`, `codex-tradingig-storage-audit` et
`codex-tradingig-analysis-scanner` sur les lots correspondants.
Preuves locales par tests de transport fictif, SQLite temporaire,
réconciliation, séparation des comptes et parcours Qt natif.
