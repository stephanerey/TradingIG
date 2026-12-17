# TradingIG · Résultats des deux lots du 17 décembre 2026

**Les deux parcours ont été vérifiés hors ligne.** Le clic manuel a produit une recherche puis une synthèse comparative. Sur cinq contrats fictifs, la même application a généré cinq brouillons après confirmation du prix et cinq refus lorsque le spread a augmenté. Chaque essai étudie une seule position hypothétique. Aucun ordre envoyé, aucune simulation créditée au portefeuille du compte.

[Écran des cinq tickets](plans-simulation.png) · [Refus au prix](plans-refus.png) · [Diagnostics des deux appels](diagnostics.png) · [Reproduction et contrôles](verification.md) · [Inventaire](fichiers.md)

## Ce qui empêchait de relancer

Dans la base 1.0.0, les lancements manuel et automatique partageaient une réservation. Le clic pouvait donc être refusé après un échec, un appel de Veille ou avec un plafond nul. La recherche Web avait un délai fixe de 60 secondes. Le libellé générique NETWORK recouvrait plusieurs causes.

Le [journal local expurgé](incident-0842.json) confirme deux réservations à 08 h 42 min 47 s à Paris puis une recherche sur les cinq marchés. Elle échoue après 60,097 s, durée compatible avec cette limite. Aucune synthèse n’est enregistrée entre 08 h 40 et 08 h 50. Le journal de cette version ne précise pas l’origine du lancement. L’ancien enregistrement ne démontre ni un timeout ni un refus du modèle. La quantité réellement facturée pour l’incident reste inconnue.

La case des Plans pouvait perdre sa valeur **non enregistrée** au changement de compte. Une configuration d’ordres automatique sans stratégie sélectionnée pouvait aussi empêcher la sauvegarde. Ces deux possibilités ont été reproduites. La capture historique indique le mode effectif sur demande sans départager les causes. Les réglages communs, le brouillon, une erreur de validation et le mode enregistré sont maintenant distingués. Le test redémarre la fenêtre avec un fichier temporaire et conserve les permissions et la suspension des ordres.

[Brouillon](plan-settings-draft.png) · [Réglage enregistré](plan-settings-saved.png) · [Détail des contrôles et des unités](settings-and-simulation.md)

## Lot 1 · Appels, origine et limite automatique

- Chaque requête porte son origine, son identifiant client unique et celui du cycle. L’identifiant fournisseur est conservé quand il existe. La vérification distingue transport, validité de la réponse, hypothèses retenues localement et refus. Les contenus expurgés restent consultables pendant la session. Le journal des requêtes conserve les métadonnées. Le journal des Plans conserve séparément la décision et ses observations.
- Le clic manuel respecte la session, l’autorisation OpenAI, les limites du fournisseur et le verrou contre un double clic. Il ne réserve aucune unité automatique et ne repousse aucune échéance automatique. La Veille manuelle reste accessible.
- Plans et Veille partagent la réservation automatique atomique. Un cycle Plans nécessite deux unités disponibles au départ. Après échec Web, l’unité de synthèse inutilisée revient au solde. Une requête tentée sans réponse reste comptée par prudence et son coût est inconnu. Une lecture asynchrone antérieure ne peut plus rétablir l’ancien solde après restitution.
- Les délais par défaut de 110 s et 60 s s’inscrivent dans 180 s au total. L’horloge monotone borne les tentatives et rejette les retours tardifs. Un changement de compte ou un fait important invalide un résultat en cours. Si seule la synthèse échoue, la recherche compatible peut être réutilisée pendant moins de 15 minutes. Les prix et les bougies sont relus.
- [Trace du parcours manuel](cycle.json) avec plafond automatique nul, timeout Web, clic immédiat, 65 s de Web puis 20 s de synthèse en temps simulé. Les cinq avis d’attente sont valides et donnent zéro hypothèse exploitable. Les fiches restent visibles.

## Lot 2 · Couverture et décision

Le [JSON sérialisé par le transport de test](sources.json) part de 25 événements synthétiques. Huit pistes sont conservées dont une commune et au moins une par marché. Les deux publications distinctes de la BEA gardent la même URL, les répétitions Tesla sont regroupées et les publications sociales isolées exclues. Inverser les entrées ne change pas la demande. Le titre administratif de la Banque du Japon est sans priorité directionnelle sur l’or. Les quatre appels d’outil et le contexte Web low sont inchangés. Cette vérification ne reconstitue pas les octets de la requête historique et ne mesure pas l’exhaustivité d’une vraie recherche Web.

Les prix et leur réception sont datés séparément. Un historique CHART, même long, ne remplace jamais le PRICE simultané des deux côtés. Le test Nasdaq distingue le contrat suivi IEN et la référence IFD. Une cotation de référence supplémentaire est réservée aux Plans. La fiche signale l’abonnement refusé, l’âge du prix, une rupture M1 et le rétablissement M5 le plus tôt possible si le flux reste continu. La tendance vient de M5. Les taux et l’indice dollar restent absents sans observations vérifiées. Une cotation EUR/USD exacte et fraîche peut enrichir le dossier.

Une réponse partiellement incorrecte garde les autres marchés si l’enveloppe est valide. Une citation inconnue ou des niveaux non résolus ne peuvent armer une alerte. L’avis, le sens et l’état local sont distincts. La fenêtre d’entrée expire au plus tard au bout de 15 minutes. La thèse de 60 minutes reste consultable après cette fermeture. Les notifications actives disparaissent quand leur condition cesse.

## Démonstration dans la fenêtre Qt

La [trace intégrale synthétique](five.json) contient le dossier, la réponse de test, les identifiants des plans, les coûts et les décisions. L’essai passe par les services de collecte, une base SQLite temporaire, le catalogue, le bouton de la fenêtre, les deux appels simulés, les contrôles de références et de prix, le comparateur, TicketBuilder et RiskEngine. Les hypothèses du faux modèle désignent des niveaux calculés localement. Aucun candidat qualifié n’est injecté.

| Marché | Sens de l’essai | Après retour en zone, spread 1 | Même Bid, spread 20 |
| --- | --- | --- | --- |
| US Tech 100 | Achat | Ticket simulé | Écarté au prix |
| Or Spot | Vente | Ticket simulé | Écarté au prix |
| France 40 | Vente | Ticket simulé | Écarté au prix |
| Allemagne 40 | Achat | Ticket simulé | Écarté au prix |
| Pétrole US | Achat | Ticket simulé avec calendrier fictif | Écarté au prix |

À 07 h 40 UTC, 245 clôtures M1 par marché donnent des niveaux. À 07 h 40 min 03 s, les hypothèses reçues attendent toutes une nouvelle cotation. À 07 h 41, la 246e clôture et le prix confirment le retour dans la zone. La série contient alors 49 M5, 15 M15 et 3 H1. Le manque de profondeur H1 demeure visible. Une seconde plus tard, le prix exécutable dégradé retire les tickets et les alertes actives.

Les contrats, calendriers, cours, frais et réponses IA sont **fictifs**. Les mêmes amplitudes servent aux cinq marchés pour rendre les calculs comparables. Sur un portefeuille vide de 10 000,00 EUR par hypothèse, la perte estimée est de 11,44 EUR et le gain net potentiel de 40,45 EUR. Ces chiffres ne sont pas un résultat de trading. Aucune conversion USD/EUR n’est présumée. Les contrats d’essai sont volontairement en EUR. Une source BCE a échoué pendant le test, les autres reçus sont visibles. Avec la seule veille pétrole installée, sans calendrier EIA daté fourni par le test, **la simulation pétrole reste bloquée**. Le test le vérifie séparément.

## Deux incidents France 40 distincts

| Heure de Paris | Observation |
| --- | --- |
| [17 décembre, 08 h 24](france-0824.txt) | Scanner. Deux achats archivés sans classement faute de contexte et de risque. Dans le rejeu, correction de l’heure HICP en mémoire, veille neutre DEMO établie sur deux flux, commission directe 0,00 EUR. Le coût du spread représente 2,50 / 6,255775 soit 39,96 % du gain brut. Les deux signaux atteignent 67,65/100 pour un seuil de 75. Décision de surveillance. |
| [15 décembre, 08 h 27](france-0827.json) | Reconstitution de la géométrie d’achat. Entrée Ask 8 232,60, risque 5,56 points et gain 3,02 points. Ratio 0,54 R hors frais et glissement. Refus au prix. La vente miroir est fictive. |

Les [2 076 détections d’achat de la session précédente](../2026-12-17_demo-qualification/findings.md) concernent le Scanner. Le premier rejeu utilise les signaux archivés et les reçus disponibles à l’instant, sans recalcul des indicateurs ni preuve d’un prix exécutable. Les réglages du compte n’ont pas été lus. Le second rejeu utilise une reconstruction. Aucun de ces résultats ne prouve qu’un ordre aurait été exécuté ou gagnant.

## Portée

Le Scanner garde ses stratégies, contrôles et permissions. Les Plans présentent une simulation locale indépendante pour un CFD de référence exact, suivi et qualifié. Aucun remplacement silencieux d’une Barrière, d’une option ou d’un contrat différent. Un ticket présenté dans la fiche n’est ni une position, ni un ordre en attente, ni une proposition du Scanner. Aucun seuil de trading n’a été modifié. Les tests ne valident ni la réponse d’un modèle réel, ni les droits de flux du compte, ni une amélioration financière.

[Comparaison hors échantillon des trois méthodes](comparaison.md)
