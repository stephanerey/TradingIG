# Vérification de la suite R11

## Vérifications techniques

- La campagne finale compte 1 232 tests réussis, répartis en 1 180
  unitaires, 28 tests d’intégration et du flux de l’instrument
  sélectionné, puis 24 tests du panneau IG DEMO manuel. Ruff,
  compilation Python et contrôles SR Method 4.1 passent.
- Les contrôles Qt ouvrent le suivi de simulation, réinitialisent les
  compteurs sur changement de génération, différencient un flux périmé
  et ouvrent le formulaire du Lab depuis la ligne exacte de Diagnostics.
- Les champs de montants du Strategy Lab suivent la langue de la fenêtre
  et affichent leur précision à deux décimales en français et en anglais.
- Les vues de supervision et de sélection d’archives ont été ouvertes
  avec Qt natif sous Windows, à 100 % et à 125 %.
- Le suivi montre quatre tickets à la fois, triés par état et échéance.
  Après réouverture d’une base temporaire, une attente Fed restitue le
  motif, le calendrier et l’échéance dans le compte d’origine. Les
  tickets encore actifs ou soumis figurent dans leur parcours courant.
- Les tests de veille utilisent des transports fictifs et une base
  temporaire pour les doublons, les heures de réception, le PIB réel BEA
  et l’interruption d’une source. Une statistique sans consensus reste
  contextuelle même si le modèle propose un sens. Des sondes HTTP
  indépendantes ont confirmé l’accessibilité des deux flux ajoutés.
  [Documentation BEA](https://www.bea.gov/resources/for-developers)
  [Documentation U.S. Census](https://www.census.gov/about/contact-us/feeds.html)
- Le test de charge local utilise 8 000 bougies fictives contiguës, trois
  profils de suivi de tendance et trois fenêtres de test. L’étude locale
  a mesuré environ 2,55 secondes et 131 Mio de mémoire de travail au pic.
  Le rejeu signale les interruptions de série avec l’heure UTC détectée.

## Validation en séance

La campagne groupée couvre la continuité d’IG, l’ouverture d’une vente
DEMO, la modification de son stop, la lecture des sources réellement
disponibles et la comparaison de stratégies hors période de réglage.
[Fiche précédente](../2026-12-10_bloc-r11/verification.md)
