# Décisions

## D1 — GitHub est la source de vérité du développement

Le code, les tests, le PRD, le prompt R11 et la mémoire SR 4.1 sont versionnés.
La continuité ne dépend pas de l'historique d'une conversation locale.

## D2 — Le runtime reste privé et séparé

La base et les caches sont transportés dans une archive privée avec checksum. Ils
ne sont pas ajoutés au dépôt public.

## D3 — Les secrets ne sont pas exportés

Les secrets du keyring Windows doivent être ressaisis sur le nouvel ordinateur.
La configuration incluse est anonymisée et sert uniquement de référence.

## D4 — Les logs bruts ne sont pas déplacés

Leur volume et leur caractère potentiellement privé ne sont pas justifiés pour
R11. Un inventaire de taille est conservé ; les constats utiles sont déjà dans la
mémoire versionnée.

## D5 — Le cloud couvre les lots hors ligne

Codex Cloud est utilisé avec le dépôt et des fixtures déterministes. Les sessions
IG, les secrets, la base privée et les validations GUI Windows restent locales.
