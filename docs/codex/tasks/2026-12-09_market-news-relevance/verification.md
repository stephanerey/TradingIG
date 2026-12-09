# Vérification

## Collecte publique et sélection

Le 9 décembre, le parcours de production de TradingIG a interrogé les RSS
Insee et Atom Eurostat depuis Windows avec un journal temporaire. Pour le
France 40, les deux fenêtres de 6 h et 24 h ne contenaient pas de titre
qualifié lors du contrôle. La fenêtre de 7 jours a présenté le titre sur
la production manufacturière française et deux titres Eurostat sur le PIB,
l’emploi et la production de services. Les titres administratifs du Conseil
de l’UE ont été exclus de l’onglet des notes. Le crédit de collecte est nul.

## Interface Windows

Vérification native à 1 000 × 800 et contrôle du parcours de production à
125 %. Les vrais titres qualifiés ont été présentés avant consentement.
L’annulation a déclenché zéro appel. Une seconde prévisualisation confirmée
a déclenché un seul appel au transport OpenAI simulé. Le résultat simulé a
été affiché dans les cartes avec ses preuves et les titres régionaux.
Le contrôle utilise des identifiants fictifs. L’API OpenAI réelle n’a pas
été appelée.

## Régressions

Les cas couvrent le filtre marché, l’absence d’actualité à horizon court,
les horodatages exacts, la qualification du pays, la preuve citée, les
contradictions, les signatures sans fait étayé, les doublons, l’expiration
et l’approbation unique. Les tests de transport OpenAI du contexte global
restent compatibles.

La campagne finale donne 1 046 tests principaux, 28 Windows GUI et
intégration en groupe isolé et 22 tests dédiés aux ordres manuels DEMO.
Ruff, compilation Python, vérification du pack SR 4.1, audit projet et
contrôle du diff passent.
