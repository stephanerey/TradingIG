# Décisions

- Stéphane maintient l’actualité comme condition obligatoire en DEMO.
  La note issue de l’analyse automatique peut servir pour le CFD France 40
  EUR lorsqu’elle correspond au compte et à la connexion actifs. Elle
  exige des extraits de deux éditeurs officiels indépendants, des faits
  récents, une direction cohérente et un calendrier qualifié. Les règles
  de risque, de stratégie, de cotation et d’exposition restent requises.
  La provenance est journalisée et ne compte pas pour la qualification LIVE.
- Le calendrier couvert permet de conserver un risque normal quand la
  prochaine annonce est au-delà de l’horizon. Le début de la date locale
  est la borne prudente pour une annonce sans heure. La garde réévalue à
  la frontière et conserve la temporisation de la Fed. La méthode de
  notation de la veille passe en version `sentiment-watch-v6`.
- Le pilote DEMO associe le tarif direct standard au spread de sa propre
  cotation fraîche. Le montant saisi en Paramètres garde la priorité.
  Ce tarif ne chiffre pas le financement après la séance. [Tarifs IG](https://www.ig.com/fr/frais-et-commissions)
- La trace de gel utilise le journal applicatif rotatif et consigne une
  fois la pile Python du thread Qt. Aucun contenu de variable n’est
  journalisé. Un arrêt natif immédiat peut précéder cette trace.
