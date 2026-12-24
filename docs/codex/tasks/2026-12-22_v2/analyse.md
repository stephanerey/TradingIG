# Avis et indicateurs de séance

Périmètre du mandat du 22 décembre 2026, §§ 2 et 3. Application des guides locaux
codex-tradingig-analysis-scanner et codex-tradingig-storage-audit. Conserver les
lecteurs v4 et v5, les contrôles de diffusion et le journal append-only. Ne jamais
déduire une autorisation d’un ancien enregistrement. Vérifier les données du
dossier effectivement transmis, le rejet isolé, l’expiration, la reprise et la vue
Qt hors ligne dans le venv. Aucune connexion et aucune activation.

## Parcours en production

Le bureau V2 installe le suivi des contrats dans `SessionFeed`. La cotation et la
lecture de l’archive fonctionnent aussi quand l’IA est désactivée. Le contrôleur
emploie les mêmes identités de marché, les mêmes sources publiques et la même
comptabilité des appels que la version précédente. En V2, les anciens plans
techniques, hypothèses, simulations et alertes de ce contrôleur ne démarrent
plus. Le lecteur historique V5 et la projection V4 restent testés séparément.

`qt_market_plans_controller.py` lance la recherche sur un travailleur. Une seule
veille dessert les favoris concernés. Avant la synthèse, le contrôleur reprend
les barres closes, les prix et les sources à la date effective du dossier.
Le transport OpenAI Responses existant reçoit le schéma strict
`tradingig:2.0`, le texte de consigne en français et un objet public. La même
fonction `analyze_market_plans` dessert le clic manuel et le cycle automatique.
Les prix, les quantités finales, les accès et les droits d’envoi restent sous
contrôle local. Les seules données de prix transmises sont les observations IG
et les mesures dérivées des données publiques du dossier.

Le bouton manuel avertit du coût éventuel. Le quota local et le délai des cycles
automatiques ne s’y appliquent pas. Le budget, les échéances et les motifs de
report sont visibles dans le panneau. Le calendrier existant distribue les
créneaux, réserve des unités pour les alertes et tient compte des flux
exploitables. Une proximité à un écart de cotation ou un réexamen arrivé à
échéance peut avancer un créneau, une seule fois par révision et par motif.
`request_v2_review(epic, reason)` réutilise ce calendrier pour les événements
métier. Aucun clic dans le tableau et aucun rafraîchissement du graphique
n’interroge GPT.

## Historique et limites du dossier

- L’identité est celle du contrat et de son échéance dans l’environnement et le
  compte sélectionnés. Un seul historique exact alimente la proposition d’un
  même sous-jacent. Les autres contrats conservent leurs caractéristiques et
  leurs observations propres, sans emprunt de cours ni de preuve.
- H1 couvre les cinq dates antérieures observées et la date en cours à Paris.
  Le nombre de séances H1 complètes tient compte des minutes connues fermées.
  Jusqu’à 200 barres antérieures par résolution servent à initialiser les
  calculs, sans déplacer la période montrée ni former de nouveaux niveaux.
  H4 nécessite quatre H1 consécutives du même bloc horaire parisien, sans
  franchir une coupure ni un changement de décalage. Une lacune M1 ne retire
  aucune barre H1 native. Aucun comblement d’une cotation manquante.
- `v2/analysis_packet.py` calcule EMA 9 et 21, RSI 14, ATR 14, MACD 12/26/9,
  volatilité sur 20 rendements et extrêmes disponibles. Les tests de zones
  proviennent de `session_history`. La réaction à un communiqué compare des
  clôtures M5 consécutives du contrat exact. Un indicateur sans données
  suffisantes reste indisponible.
- Le plafond de 96 000 octets englobe le schéma et l’échappement JSON.
  Les résolutions courtes et la liste des zones sont réduites en premier.
  Les comptes disponibles et transmis par résolution, les bornes, les
  coupures et la réduction sont conservés. Une série H1 raccourcie est
  explicitement partielle. L’absence d’un horizon requis bloque le plan.
  Les octets de la requête sont relus avant le transport. Le contrôle porte
  sur l’empreinte publique, les identifiants, les heures, les comptes et les
  prix OHLC finis et cohérents. Les URL restent locales, sans chaîne de
  requête ni fragment dans les preuves du journal.

## Relecture et décision

Le signal Qt `v2_result` transmet le delta de `AnalysisBook.apply`. Un
`AnalysisResult` porte l’identifiant du dossier, les dates de référence et
de réception UTC, la réponse expurgée, les preuves, les observations
valides, les plans retenus et les diagnostics. Une observation est indexée
par marché, EPIC facultatif, champ et horizon. Le climat mondial requiert
une preuve explicite. L’agrégation des biais compte les sous-jacents distincts.
Le rejet d’une cible n’efface ni la tendance justifiée ni une opposition
sourcée. Une réponse antérieure ou déjà reçue ne réarme aucun plan.
L’expiration est recalculée par une horloge locale, sans prolongation.

L’identité d’une structure combine marché, direction et bougie d’origine de
la zone. Une autre rédaction ou un autre EPIC peuvent produire une nouvelle
révision sans multiplier cette identité. Les observations et le plan de la
ligne partagent la révision. La preuve du seuil, de la borne d’entrée, de
l’invalidation, du stop et de la cible est recherchée dans les niveaux et les
bougies **effectivement envoyés**. Une divergence H4/H1 exige une explication.
Les conditions de clôture utilisent M5. Les entrées immédiates requièrent
une configuration M15 et une clôture M5 observée. La durée visée de 30 à
240 minutes est distincte des dates de réexamen et d’expiration.

Pour une attente de publication, `reviewed_publication(plan, result)` ne
renvoie l’identifiant du calendrier initial qu’après vérification du
communiqué et d’un réexamen citant la révision concernée. La clé de veille
relie les deux éditions, dont les identifiants changent. La publication
doit suivre l’heure prévue et rester pertinente pour le même marché et le
même contrat. Une source sans correspondance stable, une rumeur, le seul
horaire ou une réponse contradictoire laissent la condition en attente.
La confirmation de prix ultérieure reste indispensable. Les suspensions
sont exposées séparément par `AnalysisResult.suspensions`.

Le journal existant reçoit des événements `market_indicators_v2` par compte
et environnement. La relecture `AnalysisBook.restore(events, now)` contrôle
l’empreinte et les dates et reconstruit uniquement les observations connues
à cet instant. La fenêtre courante utilise les 128 derniers retours, sans
purge du journal. Les anciens plans ne sont jamais réémis par ce lecteur.
Aucune migration de schéma n’est nécessaire pour ces événements.

## Recette hors ligne

Les données de `tests/fixtures/v2_france.py` sont fictives. Elles produisent
130 bougies H1, 32 H4, 8 M15 et 24 M5 à 10 h de Paris le 22 décembre 2026.
Les cinq favoris partagent une recherche et une synthèse. Le Nasdaq reçoit
ensuite une référence H1 inconnue. Son premier avis reste horodaté et valide
jusqu’à son expiration. Les quatre autres lignes progressent indépendamment.
Le second scénario vérifie quatre unités automatiques, deux consommées et
deux réservées, puis une demande manuelle pendant le délai automatique.

| Capture Qt hors écran | Résultat observé |
|---|---|
| [Vue des cinq favoris](captures/indicateurs-5-sur-5.png) | Cinq avis valides, un scénario conditionnel France 40. |
| [Graphique](captures/indicateurs-graphique.png) | Barres du dossier et niveaux annotés. |
| [Rejet Nasdaq](captures/indicateurs-rejet.png) | Ancien avis préservé et référence refusée dans l’historique. |
| [Expiration](captures/indicateurs-expiration.png) | Quatre avis sur cinq, sans requête supplémentaire. |

Autres contrôles ciblés dans `test_v2_analysis_contract.py` et
`test_v2_analysis.py` — trois produits d’un seul sous-jacent, interruption
de flux, réception désordonnée, preuve d’opposition, publication, calculs
antérieurs, références absentes, données privées et relecture depuis SQLite
temporaire. Le test historique `test_session_path.py` sélectionne
explicitement le lecteur V5 pour ses anciennes réponses synthétiques.

La vérification porte sur les contrôleurs, le budget, l’adaptateur existant,
ses vrais octets de requête et la réponse d’un **transport factice**.
Aucune connexion, aucune activation et aucun accès à un compte ou à une base
utilisateur. Le comportement effectif du modèle distant, son interprétation
du schéma et la disponibilité des éditions liées de chaque publication
restent à vérifier dans un environnement autorisé.

## Vérifications reproductibles

Dans le dépôt et son environnement virtuel, le dernier passage ciblé
a validé **163 tests en 24,36 s**. Les 25 cas des deux nouveaux fichiers
de tests sont inclus dans ce total. Ruff a validé les modules et tests modifiés.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONIOENCODING = 'utf8'
$tests = @(
    'tests/unit/test_v2_analysis_contract.py'
    'tests/integration/test_v2_analysis.py'
    'tests/integration/test_v2_delivery.py'
    'tests/unit/test_session_advice.py'
    'tests/unit/test_session_path.py'
    'tests/unit/test_session_history.py'
    'tests/unit/test_openai_market_plans.py'
    'tests/unit/test_qt_market_plans_controller.py'
    'tests/integration/test_market_plans_cycle.py'
    'tests/integration/test_session_desktop.py'
)
.\.venv\Scripts\python.exe -m pytest -q @tests --tb=short
```

La variable facultative `TRADINGIG_INDICATORS_PROOF` désigne un dossier
de sortie pour les captures. Pour les reproduire, la définir uniquement
lors du lancement isolé de `tests/integration/test_v2_analysis.py`.
