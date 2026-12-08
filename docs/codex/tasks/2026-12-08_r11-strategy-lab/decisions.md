# Décisions R11

## D1 — Chemin local

Le projet et son venv vivent sous `E:\PLDesign\IG_trading`. Les anciennes mentions
de `C:\Projects\TradingIG` décrivent le PC précédent et ne sont pas des chemins
runtime à reproduire.

## D2 — Données locales

La reprise utilise une nouvelle SQLite locale si nécessaire. L'archive privée du
PC précédent n'est ni recherchée ni restaurée.

## D3 — Exécution

La passe reste entièrement hors ligne pour la recherche et la simulation. LIVE
est lecture seule, AUTO demeure désactivé et aucun ordre broker n'est autorisé.

## D4 — Premier lot R11-01

Le premier lot est la qualification bornée d'un dataset SQLite en
`ReplayDataset`. Cette frontière réutilise les bougies, empreintes et gaps R10,
sans migration ni orchestration Paper prématurée. Elle doit refuser explicitement
les périodes vides, trop grandes, insuffisantes ou discontinues.
