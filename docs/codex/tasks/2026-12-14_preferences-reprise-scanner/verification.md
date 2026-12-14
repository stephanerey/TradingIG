# Vérification

- **1 473 tests réussis** sous Windows pour le lot de reprise, dont
  1 413 unitaires, 30 tests d’intégration et du streaming sélectionné
  et 30 tests du panneau d’ordres. Les **six tests du poste de trading**
  ont ensuite été réexécutés après le changement de l’en-tête.
- Les régressions couvrent la lecture d’une configuration précédente,
  le retour sur le compte DEMO après enregistrement du compte LIVE,
  la persistance du budget OpenAI, le HTTP 500 groupé et la continuité
  après coupure. Ruff, compilation Python et audits SR Method 4.1
  réussis.
- Rendu Qt Windows vérifié à 125 % sur les paramètres DEMO et LIVE.
  Le bouton Stop et le sélecteur du compte ont la même apparence
  au repos et pendant une actualisation fictive. Les actions de
  connexion sont verrouillées pendant l’opération.
- Le journal local montre une séquence M1 complète entre 12 h 35
  et 12 h 49 à Paris pour les cinq références. Le journal INFO ne
  mesure pas les interruptions de transport inférieures à la minute.
- La récupération auprès d’IG et la reprise de l’évaluation en séance
  restent à confirmer après lancement de la GUI V2 corrigée.
