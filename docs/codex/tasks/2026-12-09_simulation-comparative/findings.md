# Constats

- Le rejeu R11 compare déjà les décisions techniques et les deux filtres.
  Le calcul financier nécessite une simulation de l’entrée, des protections
  et du coût de chaque exécution. Le broker de simulation et le moteur de
  risque existent dans TradingIG.
- Les archives DEMO locales contiennent des séquences M1 exploitables. Pendant
  le diagnostic du 9 décembre, une bougie MID France 40 était journalisée
  entre 0,028 et 2,511 secondes après sa clôture. L’ouverture nominale
  suivante peut donc précéder la connaissance du signal.
- La fenêtre DEMO France 40 du 8 décembre 20 h 19 à 21 h 41 UTC contient
  82 bougies M1 consécutives, avec une collecte calendrier Eurostat fraîche.
  Cette durée permet de vérifier le moteur. Elle fournit trop peu de
  couverture simultanée pour mesurer l’apport des trois variantes.
- La note OpenAI affichée dans une session reste éphémère. Le replay utilise
  le moteur de contexte déterministe avec les preuves de veille horodatées.
  Sur le France 40, les preuves historiques présentes peuvent donner une
  attente, faute de biais directionnel qualifié.
