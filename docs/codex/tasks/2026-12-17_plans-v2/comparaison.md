# Comparer trois simulations sur les mêmes séances

Le comparateur lit un **registre déjà produit** par trois simulations indépendantes. Il ne génère ni positions ni avis IA. La commande existante `replay-economics --example` permet de vérifier le moteur technique et le calendrier sur des données fictives. Sa troisième variante applique un filtre d’actualité historique. Elle ne contient pas les deux étapes Web et synthèse des Plans.

## Essai reproductible depuis la racine du dépôt

```powershell
$registre = 'docs/codex/tasks/2026-12-17_plans-v2/registre-fictif.csv'
.\.venv\Scripts\python.exe -X utf8 scripts/compare_plans_oos.py $registre --frozen 2026-12-31 --sessions 2027-01-04 2027-01-05
```

Le [registre fictif](registre-fictif.csv) utilise des montants et des empreintes de démonstration. La méthode assistée s’abstient toute la première séance, avec un coût de consultation. Le total attendu de ses frais d’analyse vaut 0,01 EUR après arrondi de deux montants de 0,006 EUR. Le [résultat du calcul](comparaison-exemple.txt) permet de vérifier la comptabilité.

## Préparer une comparaison hors échantillon

1. **Avant la première séance**, figer la dernière date de mise au point (`--frozen`), la liste exhaustive des dates test (`--sessions`, heure de Paris), les horaires, les cinq contrats exacts, la grille d’observation, la version du code, les paramètres, le modèle et ses consignes. Exclure les séances déjà examinées pour régler le moteur, dont les 15 et 17 décembre 2026. Archiver le protocole et son SHA-256.
2. **Rejouer les trois méthodes séparément** sur la même grille, avec le même capital initial, les mêmes plafonds de risque et d’exposition et le même modèle de remplissage. Pour `technical`, utiliser le signal technique. Pour `calendar`, appliquer aussi la fenêtre événementielle. Pour `assisted`, ajouter la recommandation reçue et validée des Plans. Garder les contrôles de contrat, de prix, de coût et de risque dans les trois cas. Les simulations restent hors ligne.
3. **Respecter le temps de réception**. Archiver les bougies clôturées, les deux côtés du contrat, les versions du calendrier, les faits et les réponses IA avec leurs heures de disponibilité, d’expiration et de décision. Ne jamais demander aujourd’hui à un modèle de reconstituer son avis passé. Une réponse arrivée trop tard entraîne une abstention à cet instant. Si les avis contemporains manquent pour toute la période, recueillir de nouvelles séances en observation avant de comparer.
4. **Renseigner une ligne par séance et par méthode**, même sans entrée. Utiliser une devise unique et une seule fenêtre intrajournalière par date, avec toutes les positions soldées selon une règle commune fixée avant le test. Conserver les preuves d’exécution simulée et les motifs détaillés à part. Le logiciel ne fournit pas encore d’export automatique complet des trois registres.
5. **Comparer les écarts appariés** sur toutes les dates, le cumul net, les clôtures, les données manquantes et la perte maximale depuis un précédent sommet aux fins de séance. Cette mesure ignore les baisses intrajournalières. Examiner ensuite plusieurs fenêtres indépendantes et les régimes de marché définis à l’avance. Tout changement de règle appelle de nouvelles séances inédites.

## Colonnes du CSV

| Colonnes | Convention |
| --- | --- |
| `session`, `variant` | Date ISO de Paris et méthode `technical`, `calendar` ou `assisted`. |
| `protocol_sha256`, `dataset_sha256` | Empreinte du protocole commun et empreinte de l’archive horodatée de la séance, commune aux trois variantes. |
| `currency` | Devise commune des montants. Documenter les conversions et leur coût en amont. |
| `decisions`, `missing`, `trades` | Nombre de créneaux marché × instant, abstentions pour données indisponibles, positions simulées ouvertes puis soldées. Une entrée au maximum par créneau. |
| `gross_bid_ask` | Résultat aux cours d’achat et de vente de chaque exécution, spread déjà inclus une fois, avant les coûts suivants. |
| `commission`, `slippage`, `financing`, `analysis` | Totaux de commissions et frais d’exécution, glissement, financement et coûts d’analyse attribués une seule fois à chaque méthode. Un crédit de financement s’écrit en négatif. Inclure les analyses même sans trade. |

Le net vaut `gross_bid_ask - commission - slippage - financing - analysis`. Les montants utilisent le point décimal. Documenter les hypothèses, y compris tout zéro. Un coût inconnu ou une séance absente laisse la comparaison incomplète. Le script refuse les champs vides, les grilles de taille différente et les séries non appariées. Il contrôle les valeurs déclarées sans authentifier les empreintes, les dates de gel ou la causalité des données brutes. Il ne démontre aucun avantage financier.
