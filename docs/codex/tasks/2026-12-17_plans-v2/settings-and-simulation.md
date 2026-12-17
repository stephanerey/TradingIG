# Réglages des Plans et simulation CFD

## Constat sur la version initiale

Un changement de compte, y compris une déconnexion suivie d’une reconnexion,
rechargeait tout le formulaire. Le test Qt a reproduit la perte d’une case
« Actualiser automatiquement les plans avec OpenAI » cochée sans enregistrement.
Une autorisation automatique de trading sans stratégie cochée pouvait aussi
empêcher la sauvegarde. Ces deux causes sont reproductibles. La capture de séance
ne permet pas d’attribuer avec certitude le mode sur demande à l’une d’elles.

Le panneau distingue maintenant le brouillon, l’erreur éventuelle et le mode
enregistré. Les préférences communes restent éditables hors connexion.
Une modification de compte recharge uniquement ses permissions. Les valeurs
sauvegardées passent par `MainWindowV2._save_trading_preferences`,
`save_config` puis `MarketPlansController.set_preferences`. Le test rouvre
la fenêtre avec le même fichier temporaire, vérifie le mode et la prochaine
échéance. Une sauvegarde des données communes conserve la suspension des ordres.
Les délais initiaux valent 110 s pour le Web et 60 s pour la synthèse. Ils
doivent rester strictement positifs et leur somme ne peut pas dépasser 180 s.

## Hypothèses à renseigner dans Paramètres → Automatisation

Le tableau « Plans · coûts estimés pour la simulation CFD » s’applique aux
deux environnements. Renseigner par marché deux montants non négatifs justifiés
par les conditions du contrat et l’horizon envisagé.

| Champ | Unité et application |
|---|---|
| Glissement | Points par côté. Le modèle retient un mouvement défavorable à l’entrée et à la sortie. |
| Financement | Total aller-retour en devise native pour un contrat. Le calcul multiplie ce montant par la quantité. |
| Commission | Dans « Frais du Scanner », montant natif par contrat et par côté. En l’absence de valeur configurée, la règle IG France locale ne couvre que ses CFD admissibles en DEMO et en EUR. |

Une paire vide laisse les coûts inconnus. Une paire incomplète empêche
l’enregistrement. Une valeur nulle saisie explicitement doit être justifiée par
le tarif ou le scénario. L’application ne choisit aucun couple par défaut. Les
chiffres synthétiques des tests ne sont pas un barème à recopier. Pour la
commission, la règle existante vérifie le contrat suivi, la classe, l’échéance,
le compte et le minimum notionnel de 300 EUR. Le comparateur vérifie aussi
ce minimum au stop et à l’objectif, glissement compris. Le financement fourni
est une hypothèse globale. Si l’horizon, le tarif ou le contrat changent,
réévaluer les montants.

## Portée du ticket local

Le plan doit avoir un déclencheur confirmé, conserver sa validité d’entrée,
sa référence, son prix simultané Bid et Ask et sa structure M5. La couverture
de veille et le calendrier doivent être qualifiés. Un plan hors zone, une
référence absente, un contrat non vérifié ou non suivi, une devise incompatible
ou un coût inconnu bloquent la simulation. La devise par défaut attestée par
la fiche détaillée prime sur l’ordre de présentation des devises du catalogue.
Il n’y a aucune conversion de change implicite.

Le comparateur et `TicketBuilder` utilisent la quantité minimale. À l’achat,
l’entrée se fait à l’Ask et la sortie au Bid. À la vente, l’entrée se fait au
Bid et la sortie à l’Ask. La projection des seuils suppose le spread courant à
la sortie. Le spread figure dans les prix exécutables et s’affiche séparément.
Il ne fait pas l’objet d’un second prélèvement. La valeur du point multiplie
les écarts de cours et le glissement. La commission et le financement sont
déjà exprimés en monnaie. Le stop reste non garanti.

`RiskEngine.evaluate` applique les limites existantes au portefeuille local.
La vue étudie chaque hypothèse séparément, avec pour capital les capitaux
propres disponibles sous forme de montant non estimé, sans positions et avec
un résultat journalier initial nul. Elle ne modélise donc pas un cumul de cinq
positions. Les tests injectent aussi un portefeuille occupé et un capital
insuffisant pour vérifier le refus. Le ticket de Plans reste un brouillon
en mémoire sur un compte local. Il ne réserve aucune exposition et n’ouvre
aucune position. L’exécution éventuelle, les contraintes d’envoi du courtier
et les autorisations du Scanner relèvent toujours de leur circuit existant.

## Reproduction locale

Dans PowerShell à la racine du projet, en utilisant le venv du projet

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_market_plan_preferences.py tests/unit/test_market_plan_simulation.py tests/integration/test_market_plans_five.py
```

Le test de simulation utilise 245 M1 clôturées, un retest M1, des fiches de
contrat synthétiques traitées par le catalogue réel puis le comparateur,
le constructeur de ticket et le moteur de risque. Pour chacune des cinq
références, avec un capital fictif de 10 000,00 EUR, une unité à 1,00 EUR
par point, un spread de 1 point, 0,10 point de glissement par côté et
0,25 EUR de financement, les deux directions donnent 11,44 EUR de perte
estimée et 40,45 EUR de gain net estimé. Sans les hypothèses, les dix cas
s’arrêtent sur `TRADING_COSTS_UNKNOWN`. Il s’agit du résultat de la géométrie
du scénario, sans résultat de clôture ni mesure de performance.
