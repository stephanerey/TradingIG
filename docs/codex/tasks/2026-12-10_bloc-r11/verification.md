# Vérification groupée R11

## Preuves techniques

- La campagne groupée compte 1 219 tests réussis, répartis en 1 167
  tests unitaires, 28 tests d’intégration et du flux de l’instrument
  sélectionné, puis 24 tests du panneau IG DEMO manuel. Le test du
  Strategy Lab a aussi été rejoué après le réglage de l’affichage du
  montant par point à deux décimales.
- Ruff, la compilation Python, les contrôles du pack et du projet
  SR Method 4.1 ainsi que le contrôle du diff passent.
- Interface Qt native vérifiée sous Windows à 100 % et 125 % pour le
  replay, les détails du journal et l’aperçu de la requête IA.
- Strategy Lab dans la GUI V2 avec le runner local, les profils bornés,
  la comparaison des trois filtres et l’export CSV explicite. Le contrôle
  utilise aussi les archives temporaires, vérifie le verrouillage des
  périodes et compare les plafonds sur un portefeuille aligné.
- Veille démarrée dans le worker Qt avec transport fictif. La reprise
  publique conserve Tavily désactivé. Un communiqué Fed reçu à 17 h et
  qualifié à 17 h 15 reste inconnu dans le replay de 17 h. La première
  disponibilité de la preuve est celle de 17 h 15.
- Une volonté explicite d’écarter et l’expiration d’un signal hors
  temporisation produisent une proposition terminale. Le journal est
  rouvert pour vérifier les motifs, l’isolation des comptes et la
  déduplication. Un échec intermédiaire de SQLite annule l’écriture.
  L’expérience confirme zéro ordre et zéro position pour ces cas.
- Le post-mortem IA facultatif affiche au préalable le corps exact de
  la requête. Le refus produit zéro lecture de clé et zéro appel. La
  confirmation déclenche une requête bornée sur transport fictif,
  à partir de faits agrégés du replay.

Les appels aux fournisseurs et les opérations sur IG DEMO font partie
de la recette en séance. La campagne technique utilise des transports
fictifs et des archives SQLite temporaires.

## Recette à regrouper en séance

1. Vérifier la veille publique, sa pause, la couverture Fed/BCE et la
   fraîcheur par source. Mesurer l’actualité à horizon court par marché.
2. Depuis le Scanner, observer l’attente calendrier, la reprise sur un
   signal frais, un ticket écarté et un ticket ouvert manuellement. Après
   clôture et relance, retrouver les faits dans le journal du compte.
3. Vérifier le pilote **IG DEMO manuel**, à savoir l’ouverture SELL et
   le resserrement du stop en conservant la limite. LIVE sert à la
   consultation seule.
4. Ouvrir des archives M1 plus longues sur plusieurs marchés avec coûts
   communs. Comparer les trois filtres sur les partitions verrouillées,
   relever les refus et vérifier la couverture avant toute conclusion.
5. Rejouer la campagne de continuité en séance, dont la reconnexion, les
   gaps et la distinction entre preuve obsolète et marché fermé.
   [Vérification R10](../2026-11-14_r10-reliability-history/verification.md)
