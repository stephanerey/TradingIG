# Vérification

## Incident observé sous Windows

L’événement AppHangTransient et le statut « Ne répond pas » décrivent
le blocage de la GUI V2. La lecture ponctuelle de la pile, sans variables
locales et sans vidage mémoire, a établi l’enchaînement suivant.

Connexion REST réussie → publication du compte → rafraîchissement du montant
→ appel direct à unpolish dans le thread d’interface.

## Régression testée

Le test Qt ouvre la GUI V2 avec le thème complet et rejoue connexion,
changement de compte, déconnexion et reconnexion. Il contrôle l’action active,
les états gain, perte et indisponible, la couleur Qt effective et l’absence
d’appel manuel à unpolish ou polish. Le transport IG du test est simulé.

Le même test passe dans une deuxième exécution avec une mise à l’échelle
Qt de 125 %. La campagne complète donne 1 047 tests principaux, 28 tests
Windows GUI et intégration isolés et 22 tests dédiés aux ordres manuels DEMO.
Ruff, compilation Python, vérification du pack SR 4.1 et audit projet passent.
