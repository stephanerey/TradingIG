# Décisions d’implémentation

- Le parcours consultatif reçoit les projections de session, les cotations,
  le catalogue et les séries M1 closes. Les horizons M5, M15 et H1 sont
  agrégés à partir de fenêtres complètes. Un trou exclut les données
  antérieures de la structure contiguë. Les autres marchés suivis gardent
  leur parcours d’analyse existant.
- Les plans sont évalués au plus tard quinze minutes après leur création.
  Le seuil indicatif de 1 R sert à expliquer le refus au prix de référence.
  Les sorties et la valeur du point du contrat restent des preuves distinctes.
- Une annonce datée peut être significative par sa catégorie et son impact
  sur le marché considéré. Une fenêtre d’attente exige un horaire attesté.
  Un changement matériel ou un démenti rend l’ancien scénario IA caduc.
- Un dépassement de deux ATR M1 déclenche une recherche prioritaire par
  tranche de cinq minutes, sous réserve de la cadence et du budget. Une
  transition technique confirmée ou une annonce matérielle peut aussi
  avancer la prochaine analyse.
- L’adaptateur utilise une recherche web groupée et une réponse structurée.
  Le modèle par défaut des plans est `gpt-6.3-astra`, modifiable dans les
  préférences. L’analyse automatique des plans est désactivée par défaut.
  Le dossier exclut les identifiants de compte, secrets, soldes et positions.
  [Recherche web](https://developers.openai.com/api/docs/guides/tools-web-search) · [Sorties structurées](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses)
- Le journal réutilise les événements locaux immuables. La reprise conserve
  les plans techniques et leur opérateur. Les analyses de sessions
  précédentes restent consultables dans le journal local.

## Exécution multi-contrat et journal OpenAI

- Les Plans de marché restent un outil d’analyse. Le Scanner produit les
  tickets ouvrables sur le CFD de la série qu’il a évaluée. La fiche de
  l’EPIC et le compte authentifié attestent la taille, l’unité, l’échelle
  et la valeur du point en devise de compte. Les confirmations
  correspondent au signal et aux niveaux en vigueur lors de l’envoi.
- Les variantes suivies US Tech 100 et pétrole utilisent leurs propres
  données PRICE. Une référence indicative du même sous-jacent ne valide
  aucune transposition de prix. Le périmètre d’analyse couvre les cinq
  sous-jacents configurés et les variantes explicitement rattachées.
- La veille neutre justifiée du pilote DEMO et la qualification LIVE
  existante gardent leurs conditions respectives. Les paramètres du
  poste demeurent le point d’autorisation pour chaque compte.
- Les quatre transports OpenAI affichent les contenus expurgés en
  mémoire pendant la session. Le dépôt SQLite existant ne conserve que
  leurs métadonnées. Les anciennes réservations ne sont pas assimilées à
  des requêtes. Le retour HTTP et la validation métier du résultat ont
  des états distincts.
