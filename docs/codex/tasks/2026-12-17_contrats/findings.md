# Contrats, graphique et temps de réponse · 17 décembre 2026

## Ticket d’ordre

Dans le bureau initial, la saisie manuelle exigeait à la fois un profil manuel et le contrat pilote France 40. Une valeur pouvait donc afficher des prix et un graphique tout en refusant le ticket. Les données de l’or de la capture ajoutaient une difficulté de valorisation, avec un contrat en USD sur un compte en EUR.

Le ticket exploite maintenant la fiche IG du contrat sélectionné. Les commandes au marché, différées, la modification et la clôture reprennent son identifiant, son échéance et sa devise. Un clic sur une autre valeur ne déplace jamais un brouillon confirmé vers cette valeur. Le modèle d’un contrat dépourvu de valeur du point ne prend pas celle du France 40. Le pilote historique reste compatible avec ses fiches anciennes.

Le Scanner accepte aussi les favoris CFD distincts des cinq marchés des Plans. Un contrat sans référence connue dispose de ses propres bougies et doit avoir un contexte global ou spécifique vérifiable. Les Plans IA demeurent consultatifs. L’envoi automatique dépend des stratégies approuvées, de la fraîcheur, du coût, du risque, de la couverture du calendrier et des préférences du compte. Ouvrir ou fermer le ticket manuel ne suspend pas l’automate. La mise en lecture seule et la suspension des ouvertures restent effectives.

## Statut, frais et change

- La [référence IG du flux](https://labs.ig.com/streaming-api-reference.html) décrit le code DEAL. Le catalogue et la preuve de statut utilisent désormais la même interprétation. Un marché fermé ou suspendu ne devient jamais négociable via cette normalisation.
- La [fiche du marché](https://labs.ig.com/reference/markets-epic.html), les [positions OTC](https://labs.ig.com/reference/positions-otc.html) et les [ordres différés OTC](https://labs.ig.com/reference/working-orders-otc.html) guident la validation de la devise, de l’échéance, des unités et du montant. Le ticket reconnaît les CFD sur indices, matières premières, devises, actions, taux et secteurs quand leurs caractéristiques sont vérifiables. Les actions ou les montants à l’unité exigent une valorisation unitaire établie.
- Le compte conserve sa devise pour ses plafonds et le contrat sa devise d’exécution. Une fiche offrant plusieurs devises doit confirmer la valeur du point dans celle qui sera transmise. À défaut, l’application recherche une paire directe ou inverse et contrôle son identité, sa cotation et son échelle. La parité n’est jamais supposée. Une paire sans prix frais, une unité inconnue ou une perte aggravée entre préparation et envoi impose une nouvelle vérification. La réserve de change de 0,80 % reprend le [barème standard IG France](https://www.ig.com/fr/frais-et-commissions). Il s’agit d’une estimation, les frais effectifs dépendent du compte.
- Aucune nouvelle hypothèse de commission n’a été introduite. La règle publiée de la DÉMO pour certains indices et matières premières au comptant continue d’exiger ses justificatifs et son montant minimal converti. En LIVE ou si ces conditions manquent, il faut une commission configurée et qualifiée. Le pétrole utilise aussi le [calendrier de l’EIA](https://www.eia.gov/petroleum/supply/weekly/schedule.php), à l’intérieur de sa période vérifiée avec reports et heure locale.
- Le [guide API IG France](https://www.ig.com/fr/plateformes-de-trading/api-de-trading/comment-utiliser-les-api-de-trading-ig) présente la voie CFD utilisée ici. L’application n’a pas de procédure d’envoi vérifiée pour un KO ou une option. Les Barrières restent simulées. Les options n’empruntent pas la voie CFD.

## Sous-graphe et blocages

Le menu était entièrement vidé puis reconstruit à chaque rafraîchissement. Le test Qt a observé une suppression de lignes dès le premier rafraîchissement, alors que le menu était ouvert. Les choix restent désormais stables jusqu’à la fermeture du menu. Les bougies continuent de progresser.

Lecture seule du journal du 17 décembre entre 00 h 24 et 15 h 16, heure locale. Sur 423 alertes du moniteur Qt à cinq secondes, 421 piles contenaient la fonction de calcul du Scanner, dont 354 la recherche du dernier état de disponibilité d’un instrument. Les 60 dernières alertes en contenaient 59. Ces piles décrivent l’activité au moment des alertes, sans chronométrer individuellement tous les clics. L’inspection SQLite en lecture seule donnait une séquence maximale de 125 610 et un parcours complet de la table pour cette recherche.

Le Scanner regroupe les clôtures disponibles en un tour de boucle. Le calcul se fait sur une copie des références aux séries de bougies immuables. La publication revient au fil Qt et vérifie le compte, la connexion et la génération. Un second traitement écrit les observations techniques en ordre. Une seule transaction couvre le lot et le suivi reprend au dernier événement vérifié. Le premier chargement et les reprises après restauration se font également hors du fil d’interface. Les écritures des ordres et le contrôle du courtier restent indépendants de cette file. L’espace de travail regroupe les rafraîchissements de prix de la liste sur 50 ms, sans retarder la mise à jour du ticket.

L’ancienne session Windows n’a pas été interrompue. Le comportement connecté devra être observé après redémarrage. Voir [les preuves hors ligne](verification.md).
