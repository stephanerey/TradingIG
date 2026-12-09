# Temporisation et réévaluation du ticket issu du Scanner

## Objet

Appliquer au ticket issu du Scanner la décision calendrier et actualité
déjà affichée. Un ticket en attente affiche le motif et, si elle existe,
l’heure de fin de la fenêtre. La réévaluation démarre automatiquement
sur le temps écoulé et sur les réceptions pertinentes de la veille ou du
Scanner. Une attente peut survivre à l’expiration du premier signal et à
une interruption temporaire de cotation dans la même session.

Après la fenêtre, seul un nouveau signal valide issu d’une bougie
clôturée à partir de la fin de l’attente permet de réévaluer le même
produit, stratégie et sens. Le contexte et le prix doivent de nouveau
être utilisables. Un résultat modifié est présenté et peut nécessiter
une nouvelle sélection. La confirmation manuelle et le nouveau contrôle
de risque gouvernent toujours l’ouverture de la position de simulation.

## SR Method 4.1

Routes mutation, interface, mémoire et vérification. Compétences
`codex-tradingig-analysis-scanner` et `codex-tradingig-paper-execution`.
Le minuteur du ticket ne produit qu’une revue locale. Les ordres et les
services externes conservent leurs chemins existants.

## Preuves attendues

- Scénario FOMC avec note favorable, expiration du signal initial,
  absence d’ouverture à l’échéance et revue d’un nouveau signal après
  l’annonce et sa fenêtre. Les preuves plus anciennes restent bloquées.
- Refus ou changement du contexte pendant la confirmation, séparation
  des comptes et parcours du ticket manuel. Les cas utilisent une base
  temporaire et un transport hors ligne.
