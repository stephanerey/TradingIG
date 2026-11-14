# Matrice de couverture du prompt R10

Cette matrice distingue la présence du code de sa validation financière. Aucun
élément ci-dessous n'autorise l'exécution automatique ou l'envoi d'un ordre IG.

| Lot | Couverture implémentée | État |
| --- | --- | --- |
| R10-00 | preuve de prix immuable, qualité/fraîcheur, journal sémantique, logs bornés | codé et testé hors ligne |
| R10-01 | SQLite additif, M1 canonique par périmètre, gaps, recharge bornée, agrégation, export CSV/Parquet optionnel | codé et testé hors ligne |
| R10-02 | évaluations persistées, versions/paramètres/provenance, warmup, continuité, absence de probabilité inventée | codé ; pertinence des paramètres à valider |
| R10-03 | simulation locale, cycle de proposition, ordres conditionnels logiciels persistants, clôtures partielles/totales, frais, slippage, gap, stop/objectif et checkpoint | cœur codé et testé ; parcours GUI à valider |
| R10-04 | replay ex-post et point-in-time séparés, MFE/MAE, expectancy, profit factor, drawdown, partitions OOS/walk-forward | codé et testé ; campagnes quantitatives requises |
| R10-05 | contexte macro/IA historisé par instrument et date de disponibilité, comparaison technique seule / macro protégée, refus UNKNOWN/WAIT | raccordement runtime codé et testé ; qualité des sources à valider |
| R10-06 | diagnostics qualité, journal, historique, Strategy Lab et supervision dans les pages V2 | codé ; lisibilité et charge longue à valider |
| R10-07 | contrats d'expérience, identité déterministe, résultats par partition, statuts hypothèse/candidat/OOS/rejeté | fondations prévues par le prompt codées ; découverte/optimisation automatique volontairement non activée |
| Dashboard long terme | propositions, transitions, positions et décisions corrélées dans un read model borné | fondation codée ; ergonomie finale différée |

## Règles de gouvernance actives

- Un résultat ex-post reste une hypothèse et ne peut pas devenir OOS validé.
- Un résultat incertain ou insuffisamment échantillonné reste une hypothèse.
- Le statut OOS validé exige plusieurs partitions chronologiques positives.
- Une analyse macro absente, future, expirée, conflictuelle ou à risque élevé
  produit `WAIT` au lieu de fabriquer une direction.
- Les corps d'articles ne sont pas persistés ; seules les références, sources,
  dates, faits structurés et décisions restent auditables.
- Les ordres conditionnels restaurés après redémarrage doivent être observés à
  nouveau ; les observations fugitives ne sont jamais reconstituées.
- Toute exécution demeure locale à la simulation. LIVE broker et AUTO restent
  hors chemin d'exécution.

## Limites explicites

- Les tests logiciels ne prouvent ni rentabilité, ni pertinence des signaux, ni
  fidélité exacte aux fills IG.
- Le Strategy Lab final de découverte automatique et le dashboard produit final
  nécessitent d'abord des datasets suffisamment longs et une validation humaine.
- Les paramètres `scanner-preview-v1-unvalidated` ne sont pas qualifiés pour AUTO.
