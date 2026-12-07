# Vérification

## Dépôt avant mutation

- branche : `docs/gui-v2-prd` ;
- HEAD : `9abbd8ed80bec39868964ce913d4a0172932757a` ;
- suivi : `origin/docs/gui-v2-prd` ;
- worktree : propre.

## Archive privée

- fichier : `TradingIG-runtime-private-2026-12-07.zip` ;
- taille : 62 166 686 octets ;
- SHA-256 : `3ed54bcd85672ee6566e9e6c181a2043548778383168fcd53b439a75be1c528a` ;
- SQLite `PRAGMA quick_check` : `ok` ;
- credentials : exclus ;
- logs bruts : exclus ;
- configuration : anonymisée.

## Vérifications de clôture prévues

- `git diff --check` ;
- contrôle des fichiers ajoutés et recherche de motifs de secrets ;
- commit local ;
- publication fast-forward ;
- comparaison du HEAD local et distant.

Les tests applicatifs ne sont pas relancés pour un changement exclusivement
documentaire. La baseline R10 exacte reste celle consignée dans le rapport du
2026-11-14.
