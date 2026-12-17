# Repérage avant intervention · 17 décembre 2026

Branche docs/gui-v2-prd, base v1.0.0 e040316. Le diff initial comprend déjà 65 fichiers suivis modifiés, des scripts et des tests locaux. La référence de cette étape est leur contenu local, archivé avant intervention. La fenêtre réellement construite en production reçoit les contrôleurs TradingWorkspace et Plans même hors session. La variante sans ces contrôleurs conserve la navigation historique de test.

| Fonction | Avant | Destination de l’étape 2 |
|---|---|---|
| Connexion, changement de compte, déconnexion | Bandeau permanent, compte répété | Bandeau commun, compte masqué, modes distincts |
| Autorisations, coûts, clés, langue | Paramètres | Paramètres en bas du menu, accessibles hors connexion |
| Accueil, tendance et veille | Tableau de bord | Espace de travail |
| Choisir un contrat | Tableau de bord → détail → Valeurs suivies | Favoris et graphique dans l’espace |
| Filtrer le catalogue ou consulter le Scanner | Outils → Marchés / Scanner. Double clic et bouton appellent le même ajout | Rechercher une valeur. Fiche sans ajout et ajout explicite |
| Graphique, indicateurs, historique de marché et essai local | Outils → Valeurs suivies, seconde liste | Graphique de la sélection, onglets contextuels |
| Comparaison et relance IA | Plans, seconde sélection, dernière alerte globale | Commande au-dessus des favoris et volet Analyse TradingIG |
| Propositions Scanner, sélection et confirmation | Opportunités | Propositions du Scanner dans l’espace |
| Ouverture manuelle CFD et différée | Outils → Positions, onglets de commandes selon le mode | Ticket d’ordre, préparation explicite selon droits |
| Barrière | Estimation sur le plan de la valeur | Ticket en simulation uniquement |
| Positions IG et ajustements | Carnet et outil manuel | Positions |
| Ordres confirmés, rapprochement | Carnet et outil manuel | Ordres différés, à vérifier séparément |
| Alertes des Plans | Bandeau sans filtre | Alertes et retour à la valeur |
| Actualités, sources, calendrier, note | Outils → Macro / IA | Actualités et calendrier, détails techniques dans Diagnostics |
| Clôtures et statistiques | Carnet, historique IG et journal local | Historique, origine explicite |
| Suivi local, décisions, rejeu, optimisation | Plusieurs pages, deux accès Strategy Lab | Simulations et raccourcis vers la même vue |
| Santé, données, incidents, IA | Outils → Diagnostics | Diagnostics en bas du menu |

Avant modification, la route positions sélectionnait directement le formulaire et appelait set_manual_tool_open, ce qui conditionne le rafraîchissement du portefeuille. Une sortie du mode manuel renvoyait à l’accueil. Le bouton de suspension enregistrait réellement la lecture seule. La route scanner active la couverture du catalogue. Un ajout émet le changement de favoris puis modifie le périmètre et les préférences du compte. Le graphique existant garde les bougies par EPIC. Les Plans et le Scanner ont des autorités différentes. Le vérificateur de navigateur du profil est désactivé pour ce projet de bureau. La recette utilise Qt sur Windows.

## Ce qui reste inchangé

La collecte, le calendrier, les commissions IG, les autorisations, les limites du portefeuille,
la cadence automatique et la recherche Web restent ceux de l’étape 1. Les deux changements
sous `app/projections` ne concernent que les informations nécessaires à la présentation.
Une projection publie l’EPIC déjà associé au résultat du Scanner. L’autre réutilise les
validateurs, les distances et les montants du pilote CFD pour afficher une estimation.

La **note technique** du Scanner, son **classement** par rapport au seuil, le **biais M5**
des Plans et l’**avis IA** sont distincts. La colonne technique indique M5 si seul ce biais
est disponible. La colonne Situation signale les simulations, les propositions prêtes du
Scanner ou le motif d’attente. Le détail donne aussi les autres contrôles. Un classement
ne prédit aucune probabilité. Une absence d’avis est indiquée par un tiret.

## Sélection et effets des commandes

- Les routes historiques restent utilisables. `dashboard` est l’accueil, `scanner` la recherche
  et `watchlist` renvoie vers l’espace. `orders` partage le composant de `positions` et
  `simulations` celui de `history`. `macro` désigne Actualités. En l’absence de session,
  connexion, Paramètres et consultation locale restent accessibles. Hors connexion, une
  donnée absente ne justifie aucune proposition.
- Une fiche s’ouvre par activation, Entrée ou double-clic. La recherche et les demandes de
  détail réutilisent les lectures existantes. L’ajout et le retrait explicites changent
  le suivi et les abonnements locaux du compte. Ils ne synchronisent aucune liste chez IG.
  Un contrat hors favoris peut donc ne pas avoir d’historique continu.
- La sélection associe la génération, l’environnement, le compte opaque, le sous-jacent,
  la référence, l’EPIC et l’échéance. Le tri conserve l’ordre pendant l’arrivée des prix.
  Une bougie M1 tardive peut compléter une période passée sans remplacer la plus récente.
  Une échéance différente suspend le brouillon. Une déconnexion invalide sa confirmation.
- Les alertes portent le plan, son origine, le sens, la révision et les deux échéances.
  Un lien ouvre l’analyse actuelle du sous-jacent. Le choix du produit reste explicite.
  Les anciennes alertes restent consultables pendant la session. Aucun historique
  d’alertes intersessions ni aucune alerte distante n’ont été ajoutés.
- « Passer en lecture seule » conserve la suspension existante et son enregistrement
  par compte. Les positions restent ouvertes. Les commandes de modification ou clôture
  sont alors bloquées dans TradingIG. La gestion des ordres différés requiert une action
  explicite et une nouvelle sélection dans la liste relue auprès du courtier.
- Les propositions du Scanner gardent leur sélection et leur confirmation propres.
  L’analyse ne préremplit aucun sens sur le ticket. « Préparer le ticket » ouvre un brouillon
  et peut déclencher une vérification de l’état du compte. Seule la confirmation finale
  autorisée emprunte le chemin IG préexistant. Annuler est le choix par défaut.
- L’onglet de simulation du graphique prépare l’essai sur le contrat suivi. Simulations
  rassemble le suivi, les occasions manquées, le rejeu, les tests et l’optimisation.
  Historique filtre l’origine et réserve les statistiques locales aux simulations.
  Le raccourci de qualité des données et celui de l’historique utilisent la même vue de test.

## Limites du périmètre

Le pilote manuel IG est limité au CFD France 40 vérifié à 0,5 contrat, sous réserve
des droits et des contrôles existants. Les autres CFD exacts et documentés peuvent
être estimés à leur quantité minimale en devise native. L’estimation seule ne vérifie
pas toutes les règles dynamiques du courtier. La revue avant envoi conserve cette vérification.
Les parcours automatiques du Scanner restent séparés du pilote manuel.

La couverture CFD n’est pas déduite de l’exposition. Les commissions non fournies au ticket,
le financement, le change et un éventuel coût de knock-out non isolé restent non chiffrés.
Le montant présenté au stop est brut et un stop ordinaire peut subir du glissement.
Une hypothèse de revente de Barrière est un calcul local. Changer de knock-out suppose
un autre contrat identifié et coté. Les autres produits conservent leurs données disponibles.
