# Vérification

## Fixture de replay FOMC

Les six décisions proviennent des mêmes bougies clôturées. Le journal de la
fixture conserve la décision FOMC et une baisse de taux explicite, publiée
avant sa réception par TradingIG. Le scénario vérifie la fenêtre FOMC,
l’abstention pendant ce décalage, puis la confirmation d’une indication
technique et le refus d’une indication opposée.

| Variante | Achat | Vente | Attente |
| --- | ---: | ---: | ---: |
| Technique seule | 4 | 1 | 1 |
| Technique et calendrier | 3 | 1 | 2 |
| Technique, calendrier et actualité | 1 | 0 | 5 |

Ces résultats portent sur des décisions en fixture. La comparaison de
résultats financiers en simulation et la validation hors échantillon
nécessitent un historique commun et des fills attestés. Le service accepte
une partition de test verrouillée.

## Couches de preuve

- Scoring versionné, doublons, contradictions, conditions, dates estimées,
  source non autorisée, fenêtres avant et après événement et dates civiles.
- Relecture SQLite de révisions et séparation des réceptions à la
  microseconde. Le service utilise la version disponible au moment de
  la décision, y compris si l’horaire est ensuite revenu à sa valeur initiale.
- Raccordement du vrai runner sur un dataset SQLite qualifié en 60 secondes.
  Comparaison répétable et cloisonnement de la partition hors réglage.
- Rendu natif vérifié en français à 1 000 × 800. Le parcours de production
  en Qt à 125 % a recalculé le score +29, affiché l’attente FOMC et constaté
  la fin de la fenêtre pendant la pause, sans nouvelle collecte.
- 978 tests unitaires principaux, 28 tests Windows GUI, Lightstreamer et
  intégration en groupe isolé et 22 tests dédiés aux ordres manuels DEMO.
  Ruff, compilation Python, vérification du pack SR 4.1 et audit projet passent.
- Les contrôles ont utilisé des données locales simulées. Aucun appel
  authentifié ni crédit OpenAI ou Tavily n’a été utilisé.
