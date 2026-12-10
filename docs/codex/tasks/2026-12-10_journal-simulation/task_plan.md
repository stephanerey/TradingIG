# Relier les décisions et les résultats dans le journal de simulation

## 1. Retrouver la réévaluation après soumission

Rattacher au ticket Scanner soumis son signal initial, le signal confirmé
et les dernières étapes observées de son brouillon. Relire les heures,
motifs, échéances et chiffres disponibles dans le détail de la proposition
du tableau de bord, y compris après relance. La chronologie reste un relevé
d’évaluations et l’ouverture reste soumise à confirmation manuelle.

## 2. Retrouver la clôture réellement simulée

Relire dans la position corrélée les prix d’entrée et de sortie finale,
la taille, le motif et le résultat net simulé attestés par le moteur de
simulation. Couvrir les clôtures manuelles et les déclenchements par stop
ou objectif existants. Un journal ancien sans ces preuves garde ses
informations disponibles.

## Méthode et vérifications groupées

Routes mutation, architecture, interface, mémoire, passe et vérification
de la SR Method 4.1. Compétences `codex-tradingig-storage-audit` et
`codex-tradingig-paper-execution`. Réutiliser la provenance versionnée du
journal SQLite existant. Préserver les données en ajout seul, les comptes
isolés, les montants Decimal et les heures UTC. Le périmètre couvre la
simulation locale et les vérifications hors ligne avec une base temporaire.

Tester la séquence Fed, le refus de confirmation, la réouverture de la
base, les clôtures, la tolérance aux anciens enregistrements et la
présentation Qt. Regrouper les essais en séance avec l’utilisateur après
livraison des lots.
