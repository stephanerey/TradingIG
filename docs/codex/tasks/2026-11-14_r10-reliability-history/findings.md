# Constatations

## Avant la passe

- La préparation de simulation exigeait déjà une cotation Lightstreamer fraîche,
  mais le contrat de preuve complet n'était pas conservé jusqu'à la soumission.
- Le parcours GUI V2 utilisait `apply_session_m1_update`, sans persistance de
  bougies, et repartait donc de zéro après redémarrage.
- Les agrégations complètes M5 et supérieures existaient déjà et pouvaient être
  réutilisées après recharge de M1.
- Toute indisponibilité du scanner était enregistrée comme
  `technical_analysis_failed` à chaque évaluation.
- Le journal métier était déjà append-only et la migration SQLite existante savait
  créer une sauvegarde et restaurer en cas d'échec.
- Le niveau de log par défaut était DEBUG.

## Après la passe

- Une soumission de simulation transporte désormais une `PriceEvidence` immuable :
  produit exact, bid/ask, devise, source, horodatage, environnement IG, compte
  pseudonymisé et droits limités à la simulation. La preuve est vérifiée à nouveau
  au moment de l'ouverture locale ; une cotation altérée ou des droits incomplets
  sont refusés.
- Le même contrat strict couvre la GUI V2 et l'ancienne interface. Une preuve est
  invalidée au changement de cotation, compte, environnement ou produit.
- Le journal technique distingue maintenant les cycles évalués, ignorés,
  indisponibles, échoués et rétablis. Les indisponibilités répétitives sont bornées
  sans supprimer les événements de signal utiles au post-mortem.
- Les bougies M1 clôturées sont persistées dans une table SQLite dédiée, séparée
  par environnement, compte pseudonymisé, produit, source, base de prix et
  résolution. La projection canonique est idempotente et une correction versionnée
  remplace uniquement la bougie concernée.
- La recharge est bornée et ne mélange aucun périmètre. Les agrégations supérieures
  restent recalculées depuis des M1 complètes et continues.
- L'audit R10-02 confirme que `TREND_FOLLOW`, `BREAKOUT`, `PULLBACK` et
  `EVENT_DRIVEN` portent déjà version, paramètres, durée de validité et provenance.
  Le preview scanner exclut la bougie potentiellement ouverte, ne conserve que le
  suffixe continu et calcule explicitement le nombre minimal de bougies clôturées.
- Le profil scanner reste volontairement nommé
  `scanner-preview-v1-unvalidated` : sa structure est mûre, mais ses paramètres et
  performances ne sont pas encore validés quantitativement pour AUTO.

