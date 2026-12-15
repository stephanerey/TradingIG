# Recommandation IA par contrat IG

## Objectif

TradingIG présente dans le tableau de bord des recommandations de trade qui combinent les signaux techniques, les contrats réellement disponibles sur le compte IG et une recherche d’actualité macroéconomique et géopolitique. Une recommandation précise le contrat, le sens sur le sous-jacent, les conditions d’entrée, la raison d’attendre ou d’écarter le trade, et la durée de validité.

Cette proposition reprend la sélection des Barrières et Options, le ticket complet et l’analyse macro prévus dans le produit. Elle fixe le rôle de l’IA dans la décision par contrat. [Spécification d’origine](../01_product/product_brief.md) · [Analyse et recommandation, ADR-013](../01_product/decisions.md)

## Données envoyées à l’IA

- **Sous-jacent et analyse technique.** Marché, horodatage, tendance sur les horizons utiles, structure, volatilité et signaux actifs avec leur zone d’entrée, invalidation, objectif et expiration. Ajouter les mouvements de taux, dollar, pétrole, or et indices qui éclairent ce marché lorsque les données sont disponibles.
- **Contrats du compte IG.** Fournir au modèle une sélection d’EPICs exacts avec les cotations, la devise, le spread, la taille minimale et les contraintes disponibles. Pour une Barrière, ajouter le sens du produit, les niveaux KO disponibles et la prime. Pour une Option, ajouter call ou put, strike et échéance. Chaque champ indique sa fraîcheur ou son indisponibilité. Le moteur calcule les coûts, le risque et les scénarios de gain à partir des données contractuelles.
- **Actualité et calendrier.** Une recherche web automatique explore les faits récents susceptibles d’affecter le sous-jacent. Les banques centrales, l’inflation ou l’emploi américains, les annonces politiques majeures et les chocs géopolitiques sont des pistes à vérifier selon le marché. Une statistique secondaire reste dans le briefing si elle apporte un éclairage et reçoit un poids dans la décision seulement si un effet concret et attribuable est établi. Un message public influent peut lancer une réévaluation. La preuve conserve le lien original, l’heure, l’attribution et la distinction entre annonce confirmée et rumeur.

Une synthèse globale est partagée entre marchés. Lorsqu’un signal devient exploitable ou qu’un événement matériel survient, la requête cible le marché et les contrats concernés. L’application déduplique les événements et les signaux et applique le budget configuré. L’API Responses d’OpenAI propose la recherche web et fournit les citations à afficher. [Documentation OpenAI](https://developers.openai.com/api/docs/guides/tools-web-search)

## Décision proposée

> Analyse cette opportunité comme un analyste de marché intraday. Recherche les faits récents qui peuvent changer la décision pour cet horizon. Explique leur mécanisme, le scénario contradictoire et la réaction déjà visible dans les prix. Compare les contrats IG fournis et propose le plus adapté au scénario, ou attends ou écarte le trade. Cite tes sources et précise la condition qui ferait changer ta recommandation.

L’application conserve la synthèse lisible et une décision structurée. Les prix et paramètres de ticket sont calculés ou vérifiés par le moteur sur les données IG. Le sens anticipé du sous-jacent est distinct du sens de l’ordre sur l’option ou la barrière correspondante. Le journal conserve les faits cités, la recommandation et l’état de qualification de l’ordre.

| Situation | Décision attendue |
| --- | --- |
| Configuration technique exploitable et aucun événement matériel identifié | Proposition technique visible, avec le résultat de la recherche. Une panne ou un résultat expiré affiche « IA indisponible » et laisse la proposition technique suivre ses contrôles. |
| Catalyseur confirmé et cohérent avec le marché | Réévaluation technique immédiate et priorité donnée à la proposition si le prix reste dans la zone. |
| Annonce majeure imminente ou choc contraire qui concerne ce marché | Attente motivée avec une condition de réexamen. Le signal est recalculé à la fin de la fenêtre ou après le changement de situation. |
| Annonce secondaire ou sans impact établi | Information consultative. Son heure inconnue ne donne aucun motif de suspension. |
| Prix déjà parti, invalidation ou produit trop coûteux | Proposition écartée avec le prix, le seuil ou le coût qui motive la décision, même si la lecture de marché reste haussière ou baissière. |

Le moteur valide au prix achetable ou vendable selon le sens, puis contrôle le coût par rapport au gain net, le risque au stop, le risque au KO ou à la prime selon le produit, les capacités IG et les limites de portefeuille. Un contrat dont la capacité d’envoi n’est pas attestée peut faire l’objet d’une recommandation consultative. Le mode déjà configuré gouverne la validation ou l’envoi à IG.

## Recette comparative

1. Comparer, sur le même marché, les analyses obtenues avec le même dossier de données et la même question dans l’application et dans ChatGPT avec recherche. Vérifier la pertinence pour le marché, la traçabilité des faits, le choix du contrat et la précision des conditions d’entrée ou d’attente.
2. Rejouer les mêmes signaux et les mêmes prix avec la technique seule puis avec les recommandations assistées. Mesurer les entrées, les attentes et leurs issues, le résultat après coûts et le drawdown. Les cours simulés à partir de bougies restent identifiés comme approximatifs. Les recommandations utilisées dans la comparaison sont celles disponibles à l’instant du signal, avec heure de réception et validité journalisées.
3. Vérifier trois cas en simulation locale ou en observation DEMO. Une séance calme laisse passer une configuration valide. Une annonce majeure pertinente diffère une entrée puis déclenche sa réévaluation. Une entrée déjà dépassée est refusée malgré une actualité favorable. Ajouter un scénario de comparaison de deux contrats IG de même sens avec des primes, KO ou échéances différents.

### Mesure initiale

Le rejeu local du France 40 CFD du 15 décembre 2026 de 13 h à 20 h 45, heure de Paris, couvre 465 bougies M1 Bid archivées. La stratégie de suivi de tendance a simulé **26 entrées et −29,64 € nets** seule et avec le calendrier. L’ajout de l’exigence d’une actualité directionnelle a produit **zéro entrée**, en mettant en attente 350 signaux. Simulation avec 0,50 € par point, spread fixe de 2,50 points, glissement de 0,10 point par côté, commission nulle et une position simultanée. Ce rejeu mesure une stratégie et une fenêtre sur le CFD. Il reste à mesurer la valeur de la recommandation par contrat et le résultat sur des séances différentes.
