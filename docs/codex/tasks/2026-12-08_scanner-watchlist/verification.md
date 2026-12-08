# Vérification

## Parcours Scanner et Catalogue

23 tests ciblés réussis. Les quatre vues de marchés transmettent le produit
exact, l'ajout est dédupliqué et l'utilisateur peut choisir un contrat associé.
Un changement de compte pendant le choix et l'absence de correspondance
annulent le transfert. Le parcours du Catalogue et le retrait restent couverts.

## Régression et contrôle du diff

- Campagne unitaire principale : 801 réussis en 52,55 s.
- Suite Windows GUI et Lightstreamer isolée : 25 réussis en 1,17 s.
- Replay et intégration : 1 réussi en 0,04 s.
- Ruff, compilation de src, contrôle du diff et cohérence SR 4.1 réussis.

Les interactions Qt ont été vérifiées avec des snapshots simulés. Le plan
DEMO documente le périmètre autorisé et les critères de validation du
développement à venir.
