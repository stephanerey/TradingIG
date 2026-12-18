# Validité des zones et comparaisons IA

## Résultats et reproduction hors connexion

Les six fichiers ci-dessous donnent **84 tests réussis, zéro tentative réseau Python interceptée**. Ils font tourner le contrôleur Qt, le journal SQLite temporaire et les adaptateurs de requête avec une horloge et des réponses contrôlées. La passe élargie incluant entre autres le parcours de continuité, les sources et la veille donne 249 tests réussis, dont ces 84. Aucun appel fournisseur, ordre IG ou changement des réglages de l’utilisateur. Les seuils de trading restent inchangés.

Depuis la racine du projet, la commande suivante reproduit le contrôle ciblé.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
.\.venv\Scripts\python.exe scripts/verify_daily_workspace.py --worker `
  tests/unit/test_market_plan_zone_validity.py `
  tests/unit/test_market_news_automation.py `
  tests/unit/test_market_plan_preferences.py `
  tests/unit/test_openai_market_plans.py `
  tests/unit/test_qt_market_plans_controller.py `
  tests/integration/test_market_plans_cycle.py
```

## Zone France 40 du 17 décembre

Le [test de l’annexe](../../../../tests/unit/test_market_plan_zone_validity.py) reconstitue 120 bougies M1 avec une zone d’achat créée à 14 h UTC et une validité jusqu’à 14 h 15 exclues. La réponse propose un horizon de 30 minutes. Les prix de cette expérience sont fictifs.

| Envoi UTC | Retour UTC | Constat |
| --- | --- | --- |
| 14:10:00 | 14:10:36 | Attente d’une nouvelle cotation, puis hypothèse `ACTIVE` à 14:10:37. Fin impérative à 14:15:00. |
| 14:14:24 | 14:15:00 | Rejet `PLAN_EXPIRED` à la borne exacte. |
| 14:14:50 | 14:15:26 | Rejet `PLAN_EXPIRED`. Auparavant la zone reprenait vie jusqu’à 14:30:26. |
| 14:15:10 | — | La zone et ses références liées sont déjà absentes des choix du dossier. |

Un autre essai bloque la réponse en vol, franchit l’invalidation, puis revient dans la zone. Le résultat technique reste `STRUCTURE_INVALIDATED`. La réponse reste lisible et ne réarme rien. Sont aussi contrôlés le remplacement de la structure, un changement de cible à identifiant inchangé, le sens et l’identité du contrat. Un prix qui évolue sans changer la structure laisse la recherche utilisable. Le contrôleur vérifie à nouveau la structure locale pendant les cotations suivantes.

## Répartition UTC et priorité des Plans

Pour utiliser des créneaux, ouvrir **Paramètres**, puis **Veille et IA · commun à DEMO et LIVE**. Activer l’affichage des Plans et leur actualisation automatique. Indiquer un plafond global et remplir **Créneaux Plans (heures UTC)**, puis choisir **Enregistrer les préférences**. Ces réglages s’appliquent aux analyses. Ils ne donnent aucune autorisation de trading.

Les anciennes configurations conservent leurs choix. Un champ vide conserve la cadence habituelle. Quand les Plans automatiques sont actifs et le plafond atteint au moins deux requêtes, une première comparaison reste prioritaire sur les titres. Avec des heures explicites, chaque créneau commence à l’heure indiquée et prend fin au suivant ou à minuit UTC. Il permet au plus un cycle, sous réserve de données récentes ou d’un événement matériel. Un créneau manqué ne provoque aucun rattrapage. Un cycle interrompu après un envoi ne se répète pas dans le même créneau. La partie réservée aux Plans ne devient pas un objectif de consommation. Le plafond et le délai de cinq minutes entre deux démarrages automatiques sont communs aux deux usages. Les appels manuels restent potentiellement payants et hors de ce compteur.

Dans [le scénario des quatre créneaux](../../../../tests/integration/test_market_plans_cycle.py), le plafond est fixé à **10** et les heures à **08, 11, 14, 18**. La veille utilise le vrai service de réservation avec des titres fictifs. L’envoi des classifications est simulé au point de décompte. Les Plans utilisent les deux phases de l’adaptateur avec des transports locaux.

| Heure UTC | Opération | Réponses Plans | Solde automatique |
| --- | --- | --- | --- |
| 07:42 et 07:47 | Deux classifications admises | — | 8 |
| 07:52 | Troisième classification différée par la réserve | — | 8 |
| 08:00 | Web et synthèse | 5 marchés en attente | 6 |
| 11:00 | Web et synthèse | 5 marchés en attente | 4 |
| 14:00 | Web et synthèse | 5 marchés en attente | 2 |
| 18:00 | Web et synthèse | 5 marchés en attente | 0 |

La prochaine échéance possible est le lendemain à 08 h UTC. Les quatre comparaisons ont produit huit requêtes simulées et aucun déclencheur. Ce cas vérifie le partage du budget et le traitement d’un avis d’attente. La [preuve d’admissibilité en simulation](../../../../tests/integration/test_market_plans_five.py) est distincte.

Dans le [test concurrent](../../../../tests/unit/test_market_news_automation.py), quatre demandeurs visent chaque créneau et un seul est admis. Toute phase dont l’absence d’envoi est établie est restituée. Un envoi incertain reste comptabilisé. Si minuit survient entre les phases, la phase suivante est interrompue, la journée suivante conserve son plafond et le délai commun continue de courir.

Deux essais changent les préférences pendant un appel. Le plafond passe de 10 à 4 et les Plans automatiques sont désactivés. Pendant le Web, une phase a été envoyée et la synthèse restituée, solde 3. Pendant la synthèse, les deux phases sont déjà parties, solde 2. Le journal enregistre deux cycles annulés dans leurs bases respectives. Aucune hypothèse de ces réponses ne devient active. La réponse structurée tardive reste consultable.

## Fraîcheur, incidents et limites

- Une cotation provoque une réévaluation locale. Deux analyses manuelles rapprochées utilisant une recherche citée encore valable produisent un Web et deux synthèses. La seconde synthèse précise la date de la recherche réutilisée et actualise les cotations. Une nouvelle information matérielle ou un démenti invalide le contexte et les hypothèses associées.
- La recherche propose au plus huit pistes dans une consigne ciblée limitée à 3 000 caractères. La synthèse reprend au plus 4 000 caractères du compte rendu Web. Chaque phase conserve un plafond de 6 000 jetons de sortie. Le cycle partage une limite de 180 secondes avec les délais configurés. Les erreurs `TIMEOUT` et `OUTPUT_LIMIT` restent identifiables. Après un échec facturable, six nouvelles cotations espacées de six minutes n’ont entraîné aucun nouvel envoi automatique. Une nouvelle échéance réservée, un changement de jour ou un fait matériel peuvent conduire à un réexamen selon le solde restant.
- Un retour valide mais hors délai conserve son commentaire daté à part. Il ne remplace jamais le dernier bilan utilisable. La priorité liée à une zone disparaît à sa fin. Le bilan expire après 15 minutes et reste consultable. Au redémarrage, la lecture est limitée aux 20 analyses les plus récentes du périmètre, sans restaurer priorité, déclencheur ou alerte IA.
- Aucune source actuelle n’apporte un taux chiffré ou un indice dollar structuré, identifié et suffisamment récent. Ces deux champs restent indisponibles. Une cotation IG simultanée et récente EUR/USD peut compléter le dossier séparément. Elle ne sert pas à reconstruire le DXY. Le test maintient ces deux limites même lorsque le change est présent.
- Les preuves portent sur les décisions locales, le traitement des réponses et les flux simulés. Elles ne mesurent ni la qualité des contenus produits en ligne, ni la latence réelle, ni les frais que facturerait un fournisseur.
