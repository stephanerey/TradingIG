# TradingIG 2.1 · correctif du 28 décembre 2026

Le correctif conserve le numéro de construction `2.1.0+20261224.4`. Le commit Git identifie la révision publiée.

## Bureau et séance DÉMO

Le bureau V2 distingue le mode de séance et la préférence enregistrée. Une confirmation de séance ne reste valable que pour la connexion qui l’a présentée. Le bilan de préparation contrôle le rapprochement du compte, les références financières et la qualification de chaque contrat. La protection des engagements existants reste distincte de l’autorisation de nouvelles entrées.

Le lundi, le début de journée et celui de la semaine ont la même limite horaire à Paris. Les valeurs suggérées restent à confirmer. Un minimum exact vérifié ne permet pas de déduire un pas de quantité. Un changement de quantité, de contrat ou de profil de risque impose une nouvelle vérification. Les provisions antérieures restent des suggestions.

La surveillance sépare les limites du fournisseur IA du budget automatique local. Un échec de synthèse ne doit pas provoquer une seconde recherche web pour le même dossier en cache. Après épuisement du quota fournisseur, une analyse manuelle réussie peut lever la suspension.

## Vérification hors ligne

Depuis la racine du dépôt, avec l’environnement de développement du projet, la commande suivante lance la suite complète avec un profil temporaire et Qt hors écran.

```powershell
.\.venv\Scripts\python.exe -B scripts\recette_20261224.py --all
```

Le premier passage complet a validé 3 128 cas et relevé quatre échecs de libellé au démarrage. Après rétablissement des mentions de séance et de préférence, les 321 tests de la sélection finale ont réussi, y compris les quatre cas concernés. Le contrôle complémentaire des six parcours de démarrage et du bureau a également réussi. Ces sélections se recouvrent. Les simulations ne vérifient pas l’acceptation d’un ordre par le courtier.

## Contrôle de la publication

Les 32 fichiers de tests ajoutés ou modifiés ont été exécutés depuis une copie extraite de la sélection Git. Les deux groupes distincts ont validé 514 et 13 cas, soit 527 tests réussis. Ruff est passé sur les sources, les tests et les deux scripts inclus. L’import du bureau Qt et la commande de démarrage V2 ont été contrôlés sans ouvrir de séance.
