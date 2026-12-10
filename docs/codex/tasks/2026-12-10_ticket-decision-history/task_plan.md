# Suivre les décisions d’un ticket de simulation

## Objet

Poursuivre R11-03 dans **Tableau de bord → Suivi simulation**. La ligne
sélectionnée doit expliquer comment un ticket préparé est passé de
l’attente au refus ou à l’état prêt à confirmer. Montrer les dates UTC,
les motifs successifs et les chiffres calculés par l’évaluation du ticket.

## Périmètre

Maintenir une chronologie courte par brouillon et contrat exact, limitée
à la session. Enregistrer un changement d’état, de motif, de fenêtre ou
de signal. Réutiliser les faits de risque de la décision existante et
montrer les plafonds lorsqu’ils sont disponibles. Une simple actualisation
inchangée ne crée pas une nouvelle ligne. Après soumission, le journal
de simulation continue à présenter la décision et la position associées.

Routes mutation, interface, mémoire et vérification de la SR Method 4.1.
Compétences `codex-tradingig-analysis-scanner` et
`codex-tradingig-paper-execution`. Le périmètre couvre uniquement la
présentation et le suivi en mémoire. La confirmation reste dans le ticket.

Vérifier le scénario Fed et la perte de fraîcheur, les refus chiffrés,
l’isolation entre contrats et la déduplication lors des mises à jour.
Contrôler la vue Windows et les régressions d’ordres.
