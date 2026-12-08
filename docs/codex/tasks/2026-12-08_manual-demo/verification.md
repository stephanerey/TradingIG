# Vérification

## Campagne hors ligne

- 882 tests unitaires dans la campagne principale, 27 dans le harnais Windows
  GUI et Lightstreamer isolé, et 1 test replay et intégration.
- Les tests dédiés couvrent BUY et SELL, la confirmation annulée par défaut,
  la protection du compte LIVE, le changement de compte, le risque journalier,
  le rejet de deux ouvertures concurrentes, la cotation périmée jusque dans le
  contrôle final, un échec d’accusé après exécution et la reprise SQLite.
- Rendu Qt Windows vérifié en français à 1280 × 800 avec données simulées.
  Les commandes, les protections et l’état de la position sont visibles en
  DEMO. Les contrôles d’ordre sont désactivés dans le contexte LIVE.
- Ruff, compilation de `src`, contrôle du diff, cohérence du pack et audit
  projet SR Method 4.1 vérifiés. Les cinq compétences projet passent leur
  validation. Le contrôle complémentaire des compétences de méthode signale
  six descriptions trop courtes dans les fichiers SR 4.1 déjà présents.
  `tzdata` fournit le fuseau Europe/Paris sur Windows. PyYAML a été installé
  dans le venv pour exécuter l’audit de politique.

Les suites ont utilisé des réponses simulées et des bases temporaires. Aucun
appel authentifié ni ordre IG n’a été exécuté pendant la mise au point.

## Complément limite et montants indicatifs

- La nouvelle campagne donne 912 tests unitaires principaux, plus 28 tests
  Windows GUI, Lightstreamer et intégration dans le groupe isolé.
- Les tests ciblés couvrent la mise à jour des montants sans accès réseau, la
  limite facultative sur BUY et SELL, la conformité au prix exécuté et la
  limite conservée au resserrement du stop. Une valeur incohérente en relecture
  bloque les envois. Un journal de la version précédente reste lisible.
- Le rendu Qt Windows vérifie le ticket à 1280 × 800 avec les montants, la
  colonne de limite et la confirmation. Les appels au courtier sont simulés.

## Correction du faux blocage multi-compte

- IG DEMO a déclaré deux comptes CFD EUR éligibles. La lecture du compte
  sélectionné donnait zéro position et zéro ordre en attente. Le journal de
  l’application ne contenait aucune tentative d’envoi DEMO.
- Une session temporaire en lecture seule a validé le flux PRICE exact et la
  préparation de deux tickets, BUY et SELL, avec la taille `0,5`, le stop à
  30 points et la limite à 60 points. La session a été fermée. Aucun ordre
  n’a été envoyé et aucun compte n’a été lié au journal par ce contrôle.
- 931 tests unitaires principaux, plus 28 tests Windows GUI, Lightstreamer et
  intégration. Ils couvrent l’ouverture avec un second compte éligible, la
  réservation concurrente, les messages d’exposition, une cotation sans
  drapeau de délai et le refus lorsque le marché est déclaré différé.
- Rendu Qt Windows contrôlé sur les messages et la confirmation. Ruff,
  compilation de `src`, cohérence du pack, audit SR et contrôle du diff passent.

## Contrôle après confirmation

- Le journal de 16 h 22, heure de Paris, indique une annulation locale
  avant la requête d’ordre. La lecture ultérieure d’IG DEMO confirme zéro
  position et zéro ordre en attente sur le compte sélectionné.
- Deux simulations contrôlées ont utilisé les lectures authentifiées du
  compte et la cotation PRICE, avec un cours indicatif décalé dans le ticket.
  BUY et SELL ont passé l’attestation de session et le contrôle de risque
  malgré un écart supérieur à un point. Le transport a intercepté toutes les
  écritures avant l’appel réseau. Aucun ordre n’a été envoyé.
- Les tests vérifient le maintien des distances du stop et de la limite,
  le rejet d’une hausse du risque au-delà de l’estimation confirmée, la
  revalidation, les motifs de refus et l’état du dernier envoi après une
  actualisation des positions.
- 920 tests unitaires généraux, 19 tests Qt du volet DEMO, puis 28 tests
  Windows GUI, Lightstreamer et intégration dans le groupe isolé. Ruff,
  compilation de `src`, contrôle du diff et audits SR passent.

## Rapprochement de l’ouverture opérateur

- À 16 h 33, heure de Paris, IG a confirmé l’ouverture utilisateur BUY de `0,5`
  sur le CFD France 40. Une relecture authentifiée après confirmation a donné
  une position ouverte et aucun ordre en attente. L’entrée `8 341,3`, le stop
  `8 311,3` et la limite `8 401,3` correspondaient aux captures. La lecture a
  retrouvé le même compte que dans My IG et le même ordre que dans le journal.
- Sur la plateforme web de trading IG de ce compte DEMO, la vue **Positions**
  se trouve dans le menu latéral. La capture **My IG → Aperçu** montre les
  soldes et les transactions de l’espace compte. [Emplacement dans la plateforme IG](https://www.ig.com/fr/portail-d-aide/articles/839601-comment-puis-je-cloturer-une-position)
- Le raccord de **Positions ouvertes** réutilise la même lecture que le ticket
  manuel. L’état est réinitialisé lors d’un changement de compte, et une lecture
  vide vérifiée se distingue de l’absence de lecture. Les tests de la vue utilisent
  un transport simulé et ne modifient pas la position DEMO opérateur.
- 920 tests unitaires généraux, 20 tests Qt du volet DEMO et 28 tests Windows
  GUI, Lightstreamer et intégration. Ruff, compilation de `src`, contrôle du
  diff, cohérence du pack et audit projet SR passent.

## Historique des ordres et clôture opérateur

- À 16 h 45, heure de Paris, IG a confirmé la clôture utilisateur. Le
  rapprochement avec l’activité détaillée identifie l’ouverture de `0,5` à
  `8 341,3` et la clôture à `8 334,3` sur le même compte. La relecture du
  courtier a confirmé zéro position et zéro ordre en attente après la clôture.
- Le parcours de lecture de production a retrouvé les deux dates, types et
  cours exécutés. Une préparation SELL en lecture seule après la clôture a
  réussi avec le relevé de risque journalier français. Aucun ordre n’a été
  transmis lors de ces vérifications.
- Les tests vérifient les bornes, la troncature de l’activité, l’absence de
  suivi des liens de continuation, la reconnaissance du relevé français,
  l’affichage après clôture, le changement de compte, l’état indisponible et
  l’isolation des positions et de la réconciliation lors d’une lecture.
- 924 tests unitaires généraux, 22 tests Qt du volet DEMO et 28 tests Windows
  GUI, Lightstreamer et intégration. Le rendu Qt Windows a été vérifié avec
  des fiches simulées. Ruff, compilation de `src`, contrôle du diff et audits
  SR 4.1 passent.

## Validation opérateur sur IG DEMO

1. Démarrer la GUI V2 et connecter le compte IG DEMO CFD en EUR pendant une
   séance avec cotation du France 40 au comptant. Ouvrir **Positions et ordres**,
   puis **IG DEMO manuel**. Rafraîchir les positions et vérifier que le compte
   est plat et que le ticket présente le contrat `IX.D.CAC.IMF.IP`.
2. Autoriser les ouvertures pour la session. Choisir la taille minimale `0,5`,
   un stop et une limite facultative conformes aux règles du marché. Vérifier
   que les montants se mettent à jour à la saisie. Préparer un BUY, relire
   l’estimation de risque et décider de l’envoi. Vérifier les niveaux du stop
   et de la limite dans la table **Positions du courtier · IG DEMO** après
   confirmation. Si le contrôle annule l’envoi, lire le motif au-dessus des onglets.
3. Sélectionner la position. Préparer et confirmer un stop plus protecteur,
   puis vérifier le stop actualisé et la limite conservée. Préparer et confirmer
   la clôture intégrale. Vérifier que la position disparaît de la table.
4. Répéter avec un SELL et vérifier le sens inverse du resserrement. Si IG
   signale un résultat incertain, utiliser **Relire l’état chez IG**. Le blocage
   persiste tant que le rapprochement exact demeure impossible. La fenêtre
   d’activité de reprise est bornée et un historique incomplet interdit de
   lever le blocage automatiquement.
5. Vérifier le verrouillage visuel dans le contexte LIVE si nécessaire, sans
   déclencher d’ordre. Relever les messages affichés en cas de refus, sans
   relever de clé, de jeton ou d’identifiant brut.

Le BUY et sa clôture depuis la GUI sont validés. L’ouverture SELL et le
resserrement depuis la GUI restent à valider sur IG. La preuve R07 couvre un
BUY depuis le probe supervisé et deux opérations de gestion associées.
