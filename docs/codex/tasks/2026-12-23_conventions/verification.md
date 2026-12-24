# Vérification de la construction 2.0.0+20261223.2

[Diagnostic](findings.md) · [Capture des six cas](plans.png) · [Décisions](decisions.md)

## Essais isolés

- Les requêtes réelles archivées du 23 décembre jusqu’à 20 h 44 ont été lues en mode SQLite `ro` et `query_only`. Pour les quatre WATCH du Nasdaq, le rejeu des paquets originaux puis des extraits anonymisés aboutit aux mêmes quatre premiers motifs de rejet. Les archives de prix ont été relues aux quatre dates de constitution des dossiers, sans anticipation.
- `tests/fixtures/v2_nasdaq_20261223.json` ne conserve que le marché concerné, les cours, les niveaux, les références utiles, les observations nécessaires et le plan. L’empreinte est recalculée pour chaque extrait. Les niveaux du plan et les étapes n'ont pas été changés. Ce jeu réduit ne permet pas de reconstituer le contexte mondial ni les 12 dossiers entiers.
- `tests/integration/test_v2_plan_conventions.py` vérifie le passage par le décodeur, les observations conservées, le livre des avis, le journal, les motifs visibles, les prix et les conditions du prochain dossier. Une seconde ingestion ne double pas le refus. Un autre contrat ne reçoit pas le code.
- Deux réponses fictives de retest sur France 40 sont testées en simulation locale. Après une première clôture M5, une deuxième clôture sans passage dans la zone ne suffit pas. Le passage dans la zone puis la confirmation M5 et la cotation exécutable permettent chacun des deux tickets. Capital fictif de 3 200,00 €, quantité 0,50, budget 16,00 €, perte au stop estimée 15,00 €, gain net à la cible estimé 30,00 €, frais estimés à la cible 1,25 €, ratio 2,00. Ce sont des estimations de tickets, aucun résultat réalisé.
- `tests/unit/test_session_history.py` vérifie notamment 57 minutes PRICE et 59 minutes CHART qui se complètent mais ne peuvent pas être fusionnées. La dernière minute CHART est reçue cinq minutes après l’heure. Une H1 devient disponible à cet instant et les M1, M5 et M15 restent identiques. Une H1 native prime dès sa réception. Une série REST partielle ou reçue trop tard est exclue.
- `tests/unit/test_v2_partial_capital_references.py`, `tests/integration/test_v2_finance_preparation.py` et `tests/unit/test_v2_session_inputs.py` exercent la reconstitution partielle, l’expiration des justificatifs, la protection des saisies et l’absence de validation implicite.
- La capture assemble six panneaux Qt produits hors écran par la version installée. Les quatre premiers utilisent les extraits réels et les deux derniers les données fictives. Les résultats des scénarios n’ont pas été enregistrés sur le compte de l’utilisateur.

## Reproduction locale

Depuis le répertoire du projet dans PowerShell, exécuter la suite complète avec le profil jetable et l’interdiction réseau du lanceur de recette.

```powershell
.\.venv\Scripts\python.exe -B scripts\recette_20261223.py --all
.\.venv\Scripts\ruff.exe check src tests scripts\recette_20261223.py
```

## Résultats

- Contrôle ciblé après installation dans le répertoire habituel. 313 tests réussis en 85,14 s, avec profil jetable, transports bloqués et application Qt hors écran.
- Contrôle Ruff réussi sur les sources, les tests et le lanceur. Le Python habituel importe `2.0.0+20261223.2` depuis le dossier local `src`. Le titre et la version du paquet sont testés.
- Suite complète dans l’arbre de recette après correction du double de test Qt, 2 873 tests réussis en 330,40 s. Vérification des empreintes des fichiers livrés dans le projet Windows, y compris les sources et tests utilisés pour la recette.
- La sauvegarde des 20 fichiers remplacés et le manifeste figurent dans `.codex_artifacts/conventions_20261223`. Aucun changement de la branche, de l’index, des seuils, du schéma des bases ou des autorisations.

Aucun appel payant ni ordre de test n’a été envoyé. La session connectée pendant ces travaux est restée en version précédente. La nouvelle requête n’a pas été soumise à un modèle externe. Le prochain résultat du modèle, la disponibilité réelle des informations de compte et les éventuels frais ne sont pas prouvés par ces tests.
