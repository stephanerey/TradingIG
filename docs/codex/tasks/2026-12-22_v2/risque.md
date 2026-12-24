# Moteur financier V2

Périmètre du lot validé du 22 décembre 2026, méthode SR 4.1.
Application des guides `codex-tradingig-accounts-risk` et `codex-tradingig-storage-audit`.
Le mandat V2 modifie les seuils en DÉMO et en simulation. Les limites antérieures
plus strictes restent applicables. Aucune modification du moteur LIVE ou des bases existantes.
Les essais ciblent le ticket commun et le registre financier sur des fichiers temporaires,
avec des données fictives, dans le venv du projet. Aucune connexion externe.
## Utilisation

Le volet **Risque** affiche le compte sous forme masquée et les dix seuils du profil
expérimental. Un champ affiché à 0,5 % correspond à la fraction JSON 0,005. Les trois
compteurs prennent des entiers strictement positifs, les fractions vont de 0 à 100 %,
le ratio minimal est strictement positif. Un plafond financier à zéro interdit de fait
une exposition qui le consommerait. Une limite de perte à zéro est atteinte dès l’égalité.

**Importer**, **Par défaut** et le sélecteur d’historique chargent un brouillon.
**Appliquer** crée une version si les valeurs ont changé. Une modification concurrente,
un profil incompatible ou un import autorisant les ordres est refusé. Le journal garde
le JSON, sa version de schéma et l’heure UTC. L’empreinte du contenu accompagne le
ticket. L’utilisateur doit toujours sélectionner le mode séparément.

Les références du jour, de la semaine et du sommet ainsi que les hypothèses du CFD
doivent être attestées. Le jour et la semaine suivent l’heure de Paris avec bascule
le lundi à minuit. Un démarrage tardif sans référence ne fixe pas le solde de départ.
Un changement de référence déjà enregistrée au cours de la période nécessite un
rapprochement, par exemple un transfert attesté. Les frais non applicables valent zéro
uniquement si cette absence est connue.

En cas de suspension durable, fournir un compte rendu sans identifiant ni donnée
sensible dans **Risque** puis utiliser **Examiner la reprise**. La validation humaine
peut ouvrir un nouveau cycle de pertes. En cas de drawdown, la baisse mesurée doit
également être strictement inférieure au seuil applicable à la suspension et au seuil
courant. Les autres verrous continuent à s’appliquer.

## Hypothèses et conventions

- `v2/risk.py` produit le même ticket pour l’aperçu, la simulation, la réservation
  et la dernière vérification. La quantité est le plus grand pas couvert par le budget,
  la marge et la taille maximale. Une quantité demandée explicitement est vérifiée
  telle quelle. Aucune modification du stop ou de la cible.
- Les CFD linéaires utilisent la liquidation BID pour un achat et ASK pour une vente.
  Le spread est inclus une fois. Le glissement est exprimé en points aller-retour.
  Les commissions, minima de commission, provisions de financement, conversion et
  compléments propres à chaque issue sont exprimés dans la devise du compte.
  Les minima s’appliquent séparément à chaque commission. La saisie de financement
  couvre la détention envisagée. Le moteur peut aussi sommer des échéances datées
  explicitement fournies entre l’entrée et la fin prévue.
- Le seuil de prix s’obtient par recherche sur les pas négociables, à spread, change
  et coûts du scénario fixés. Les contrôles comparent les montants décimaux avant
  affichage, y compris si un ratio arrondi semble admissible. Le scénario défavorable
  double le glissement prévu au stop. Un gap peut causer une perte supérieure.
  Le taux d’équilibre suppose exclusivement deux sorties fixes.
- Une barrière ou une option requiert un modèle et des paramètres spécifiques.
  La V2 conserve le calcul indicatif de prime de barrière existant et bloque
  l’envoi CFD pour un dérivé. Les frais et règles réels des produits n’ont pas
  été recherchés en ligne dans ce mandat hors réseau.
- `v2/capital.py` reçoit des capitaux propres incluant le latent et les charges connues.
  La marge disponible borne séparément la taille. Chaque risque ouvert est mesuré
  depuis la liquidation actuelle jusqu’au stop, augmenté des charges futures.
  Une référence de période en argent vaut la valeur de part de départ multipliée
  par le nombre actuel de parts. Un transfert signé modifie ce nombre à la valeur de
  part immédiatement antérieure. Le montant d’un transfert ne neutralise aucun frais.
  Une correction explicite rejoue l’historique et nécessite les références corrigées.
- Les engagements manuels, automatiques, natifs et en transit d’un même compte
  DÉMO partagent les plafonds. Le nombre d’engagements simultanés et les limites
  existantes peuvent être plus restrictifs que les quatre ouvertures quotidiennes.
  Les EPIC d’un même sous-jacent partagent leur compteur. Un budget résiduel de
  corrélation peut restreindre le calcul lorsqu’il est fourni. Aucune matrice de
  corrélation n’est déduite des noms des marchés.
- Les positions extérieures restent sous maîtrise manuelle. Une position externe
  valorisable compte dans l’exposition. Un historique non rapproché, une protection
  manquante ou un ordre externe non attribué interdit toute augmentation de risque.
  L’état du carnet seul ne prouve pas l’heure du premier remplissage.

## Persistance et reprise

`protection.sqlite` est une base V2 dédiée. Elle refuse les schémas étrangers et les
versions inconnues. Son journal est protégé contre les mises à jour et les suppressions.
Les tables d’état, d’engagements et de résultats sont des projections. Le cœur ne crée
aucun fichier à l’import. Les opérations du registre financier et leur journal sont
validés ensemble par SQLite. Un verrou d’écriture est pris avant de relire les budgets,
les engagements et les places. Les appels au courtier ont lieu hors de ces transactions.

`RiskBook.reserve` ne transmet rien. `recheck` consomme la réservation une seule fois.
Une perte de réponse conserve le risque et impose le rapprochement. Le premier
remplissage consomme une place du jour. Les autres remplissages et sorties fractionnées
réutilisent cette place. Le moteur libère uniquement le reliquat confirmé. Chaque
résultat rapproché compte une fois, un résultat nul termine la série de pertes.
Un résultat inconnu interdit la reprise. Une correction tardive peut révéler une série
de pertes antérieure, même si une opération gagnante a été clôturée depuis.

`v2/native.py` enveloppe le service manuel existant et utilise son contrôle juste avant
la mutation. Un ordre natif simple conserve les distances confirmées par l’utilisateur.
Un STOP manuel ne garantit aucun prix de remplissage. Un plan local avec borne de prix
ou confirmations ne devient pas un STOP natif. Toute modification exige l’identité
rapprochée de l’ordre, sa réservation et des protections sans augmentation du risque.
Le journal V1 permet de retrouver la confirmation après incident. En cas de course
entre exécution et annulation, la position relue est traitée avant toute libération.
Seule une entrée gérée, en présence d’une autorisation automatique DÉMO courante et
d’une suspension applicable, peut faire l’objet d’une demande d’annulation automatique.
Les ordres externes et les protections ne sont jamais candidats. Hors connexion, la
surveillance locale ne peut empêcher une exécution déjà confiée au courtier.

Les sorties manuelles sont rapprochées par identité, devise, quantité et prix sur
l’historique disponible. Un historique tronqué ou une correspondance absente reste à
rapprocher. Les règles exactes de ventilation des frais ou du financement chez IG
restent à vérifier sur des données rapprochées. Il n’y a pas de preuve de résultat
financier réel.

Pour la sauvegarde, conserver ensemble le journal historique et les fichiers V2,
notamment `protection.sqlite`. Ne pas remplacer un registre actif ni supprimer un
verrou pour relancer le poste. Voir [conservation et retour arrière](restauration.md).

## Preuves hors ligne

Le JSON du kit a été lu directement dans son archive et reconnu identique au profil
par défaut. Chiffres sur données fictives uniquement.

| Situation | Constat |
|---|---|
| Achat ASK 8 319, budget 16 € | 0,5 contrat, 31,25 € bruts, 1,25 € de coûts, 30 € nets, risque 15 €, ratio 2, équilibre 33,33 % |
| ASK 8 319,01 | Refus sur le rapport exact 29,995 / 15,005 malgré l’arrondi visuel |
| ASK 8 320 | 29,50 € nets pour 15,50 € de risque, borne admissible 8 319 |
| Vente miroir à BID 8 319 | Même risque et même gain net |
| Budget 2 € | Quantité minimale à 15 € de risque refusée |
| Frais de 10 € puis 10,01 € sur 100 € bruts | Acceptation à 10 %, refus au-delà malgré un ratio supérieur à 2 |
| Départ 10 000 €, baisse à 9 500 €, dépôt 5 000 €, retrait 2 000 € | Valeur de part 95, drawdown 5 %, résultat −500 € |
| Perte du jour 100 €, supplément aux stops 30 €, réservation 10 € | Solde du budget journalier 10 € |
| Deux déclencheurs sur la dernière place | Une réservation acceptée via deux connexions SQLite concurrentes |
| Exécution pendant l’annulation | Une seule position suivie, aucune réémission |
| Perte de réponse HTTP | Réservation conservée et rapprochement par le journal après reprise |

La vérification ciblée suivante a donné **399 tests réussis** dans le venv du projet.

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
$tests = @(
    "tests/unit/test_v2_risk.py"
    "tests/unit/test_v2_risk_native.py"
    "tests/unit/test_ig_manual_demo.py"
    "tests/unit/test_risk_engine.py"
    "tests/unit/test_manual_demo_execution.py"
    "tests/integration/test_manual_demo_working_orders.py"
    "tests/unit/test_ig_rest_adapter.py::test_order_execution_methods_are_hard_blocked_in_p00"
    "tests/unit/test_manual_demo_panel.py"
    "tests/unit/test_workspace_order_ticket.py"
    "tests/integration/test_v2_delivery.py"
    "tests/integration/test_v2_desk.py"
)
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --tb=short @tests
```

Sous Windows, le module hors écran de Qt 5.15.2 provoquait une violation d’accès dans
l’affichage d’une boîte de message minimale, indépendamment du logiciel. La base de
polices Qt était également vide. `tests/conftest.py` charge Segoe UI depuis Windows
si nécessaire et confie l’événement d’affichage de la boîte à la classe de base
`QDialog` dans ce contexte de test. Les boutons Qt, les signaux, le choix par défaut,
les assertions métier et le fonctionnement du poste en mode graphique sont conservés.
Les parcours de service utilisent l’adaptateur IG et un transport HTTP factice. Aucun
test de ce lot n’a contacté IG ou OpenAI.
