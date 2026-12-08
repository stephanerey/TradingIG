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

## Validation opérateur sur IG DEMO

1. Démarrer la GUI V2 et connecter le compte IG DEMO CFD en EUR pendant une
   séance avec cotation du France 40 au comptant. Ouvrir **Positions et ordres**,
   puis **IG DEMO manuel**. Rafraîchir les positions et vérifier que le compte
   est plat et que le ticket présente le contrat `IX.D.CAC.IMF.IP`.
2. Autoriser les ouvertures pour la session. Choisir la taille minimale `0,5`,
   un stop et une limite facultative conformes aux règles du marché. Vérifier
   que les montants se mettent à jour à la saisie. Préparer un BUY, relire
   l’estimation de risque et décider de l’envoi. Vérifier les niveaux du stop
   et de la limite dans la position après confirmation d’IG.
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

La preuve sur IG reste en attente pour la GUI. La preuve R07 antérieure couvre
un BUY depuis le probe supervisé et deux opérations de gestion associées.
