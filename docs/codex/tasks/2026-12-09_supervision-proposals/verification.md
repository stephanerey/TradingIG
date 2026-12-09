# Vérification du suivi de la simulation

## Parcours local attesté

Un shell V2 et un contrôleur de simulation ont utilisé une base SQLite
temporaire. Le France 40 et l’Allemagne 40 ont produit deux entrées
simulées. La troisième soumission, sur l’US Tech 100, a été refusée avec
le motif enregistré `global_exposure_limit`. Le tableau affiche trois
propositions et deux positions corrélées. La clôture d’une des positions
met à jour le même dossier. Le changement de compte retire les données de
la première portée. Le retour les retrouve dans le journal.

Les tests vérifient également la chronologie à horodatage égal, les
transitions complètes, le filtrage des comptes avant la limite de lecture,
et le rejet d’une association avec une position portant le même identifiant
séquentiel mais une autre intention. Une lecture lente de l’ancien compte
ne remplace pas l’instantané du nouveau compte.

## Interface native Windows

Le shell V2 a été rendu avec le thème réel sur une image de 1 280 × 900
pixels à 100 % et à 125 % avec une base temporaire et trois propositions
fictives. À 125 %, les deux tableaux disposent de 720 pixels logiques et
gardent le motif de plafond et le PnL visibles sans défilement horizontal.
Le défilement vertical et le séparateur donnent accès aux lignes et
transitions supplémentaires. Le changement de langue est testé en Qt.

## Campagne automatisée

- 1 094 tests unitaires hors suites Qt isolées.
- 28 tests d’intégration et de flux de marché Qt.
- 22 tests du panneau IG DEMO manuel.
- Contrôles Ruff, compilation Python, vérification du pack, audit SR 4.1
  et diff Git.

## Portée de la preuve

L’affichage porte sur les propositions enregistrées à la soumission.
Le nombre de places déjà occupées n’est pas attesté par les anciens motifs
de risque. Les chiffres des positions s’appuient sur les preuves de la
session, notamment le journal courant ou une session restaurée. Les tests
du panneau utilisent des tickets et cotations de test hors ligne.
