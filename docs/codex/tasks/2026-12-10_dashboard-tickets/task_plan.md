# Suivre les tickets de simulation depuis le tableau de bord

## Objet

Afficher dans **Tableau de bord → Suivi simulation** les tickets préparés
explicitement à partir du Scanner. Montrer le produit, le sens, le motif,
l’échéance d’attente lorsqu’elle est connue et l’état réellement évalué
par le ticket. Un accès ouvre le brouillon correspondant dans les Valeurs
suivies. La confirmation d’ouverture demeure dans le ticket.

## Périmètre

Conserver en mémoire un brouillon par contrat exact durant la session
courante. Suivre plusieurs contrats et les réévaluer avec les règles et
sources existantes. Un changement de compte, d’environnement ou de
génération réinitialise les brouillons. Aucune persistance supplémentaire
et aucun chemin de soumission depuis le tableau de bord.

## SR Method 4.1

Routes mutation, interface, mémoire et vérification. Compétences
`codex-tradingig-analysis-scanner` et `codex-tradingig-paper-execution`.
Vérifier hors ligne plusieurs contrats, l’attente calendrier, le refus par
le risque, l’expiration de la cotation, la navigation et la confirmation
manuelle. Vérifier la vue Qt Windows et les régressions d’ordres.
