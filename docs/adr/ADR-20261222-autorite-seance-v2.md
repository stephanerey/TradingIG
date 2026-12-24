# ADR du 22 décembre 2026 · Autorité du plan et protection du capital

Décision retenue pour TradingIG 2.0, construction 20261222.1.

## Pourquoi

Le poste possédait un avis de séance, un ticket de simulation et une voie indépendante de propositions à la minute. Ces chemins ne reposaient pas sur la même révision. Un accord entre l'écran et la commande de courtage ne pouvait donc pas être garanti.

## Décisions

1. **Une autorité de séance volatile.** Le point d'entrée `gui --ui v2` installe `DecisionBinding`. Il interdit les nouvelles ouvertures par le workflow Scanner et laisse les lectures, la gestion des positions et les historiques existants en service. Les modes partent en observation. Une sélection explicite du compte et du mode est nécessaire à chaque reprise. Les droits persistants forment un plafond. Le chemin V2 de plan ne sait ouvrir qu'en DÉMO. L'ancien service manuel LIVE reste distinct et nécessite une option de lancement explicite.
2. **Une révision transportable.** L'analyse publique et sa validation sont séparées des données financières privées. Une observation expirée n'est pas réanimée par une erreur réseau. Un plan validé fige ses preuves et sa géométrie. Le bureau, le calcul du ticket et la surveillance consomment ce plan. Un ordre manuel natif garde sa provenance. Une surveillance locale ne se transforme pas silencieusement en ordre différé.
3. **Une machine déterministe par contrat.** Les événements portent l'heure de marché et l'heure de réception. La surveillance compte des clôtures postérieures à l'armement. Un trou coupe la série. L'admission à la dernière étape exige une cotation exécutable ultérieure. Les confirmations humaines sont liées à un aperçu précis. Une opposition, un changement de session ou une nouvelle révision invalide la commande antérieure.
4. **Réservation locale, vérification à l'envoi, relecture.** Les montants utilisent Decimal. Les réservations sont arbitrées dans une transaction SQLite par compte. Aucun appel réseau n'est fait dans cette transaction. Une erreur de transport après le début d'envoi laisse un état incertain. Les protections et les quantités sont relues avant de déclarer l'exécution rapprochée. Les sorties partielles consomment le solde de la même position.
5. **Stockage additif.** Le journal V1 reste la source des historiques et de l'analyse horodatée. Les états de séance, engagements et mesures sont séparés dans trois fichiers SQLite V2. Une panne entre registres peut nécessiter un rapprochement. L'absence de preuve bloque toute réémission. Le convertisseur ne réarme pas les anciennes conditions.
6. **Mesure indépendante.** Un travailleur de séance sérialise les calculs, les lectures et les interactions avec l'adaptateur. La vue Santé effectue ses lectures hors du fil Qt. Les portefeuilles virtuels disposent d'un journal, d'un profil figé et d'un budget distincts, sans commande de courtage. Un résultat statistique favorable ne change jamais le mode.

## Conséquences

Les modules V1 restent disponibles aux lecteurs de traces, à l'interface historique et aux rejeux. Leurs états ne constituent pas une autorisation V2. Une ouverture à prix de marché peut glisser après le dernier contrôle. L'absence de correspondance dans l'historique, une protection non confirmée ou une exécution hors borne doivent être examinées. Aucune promesse de prix garanti ou de bénéfice n'est déduite des essais.

Voir la [recette et les limites](../codex/tasks/2026-12-22_v2/livraison.md).
