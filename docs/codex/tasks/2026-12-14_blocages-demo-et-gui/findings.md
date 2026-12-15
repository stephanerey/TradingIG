# Constats du 14 décembre 2026

- À 21 h 05, heure de Paris, le journal DEMO contenait 8 655 évaluations
  et 3 082 signaux directionnels. Le Scanner avait reçu des bougies M1
  sur les cinq marchés. Il manquait trois composantes de classement,
  le contexte, le risque événementiel et les coûts. Aucune proposition
  ni tentative d’envoi n’avait été journalisée.
- Dans le tableau de bord, les signaux sans score à égalité étaient
  départagés par l’identifiant de stratégie. Les achats du France 40
  et de l’or et les ventes de l’US Tech 100 à 21 h 02 étaient masqués
  par des observations neutres.
- La note directionnelle déterministe couvrait l’or et le pétrole. La
  note interprétée par OpenAI servait à l’affichage. La date Eurostat
  sans horaire maintenait le risque inconnu même plusieurs jours avant.
- Pendant le gel, le processus restait présent et un thread saturait
  un cœur. Les lectures logiques dépassaient 200 Mio/s et le traitement
  des bougies prenait du retard. Le journal applicatif s’arrêtait à
  20 h 40. Aucun rapport Windows de crash ou de gel n’était disponible
  lors des relevés.
- Le journal technique exécutait le contrôle d’intégrité de la base
  de 416 Mio à chaque lot, directement sur le thread de la fenêtre.
  Le graphique retraçait aussi plusieurs fois les mêmes données à
  chaque mise à jour du catalogue.
