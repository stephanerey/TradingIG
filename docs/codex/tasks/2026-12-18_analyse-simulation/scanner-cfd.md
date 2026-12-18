# Qualification des CFD et effet de la veille sur le Scanner

## Ce que permettent les données du 17 décembre

Le [diagnostic du 17 décembre](../../../TradingIG_Diagnostic_20261217.md) recense sur la période du soir 128 signaux directionnels IEN et 96 sur l’or avec une devise non qualifiée et une paire non vérifiée. Le pétrole FWE3 a 89 signaux directionnels avec une unité de prix non vérifiée et une valeur de point manquante. Les fiches IG complètes ne figuraient pas dans le journal technique de cette période.

Pour le Nasdaq, le rejeu sous hypothèses fictives conservé dans [rejeu_nasdaq.py](../2026-12-17_absence-ordres/rejeu_nasdaq.py) donne 102 candidats sur 262 signaux, contre aucun dans les observations de cet intervalle. Cela mesure l’effet des hypothèses sur le classement. Ce chiffre ne permet pas de déduire combien de tickets auraient été admissibles.

Sur la version ancienne, après un échec en EUR, le code remplaçait ce premier diagnostic par celui de l’essai natif. Dans ce dernier appel, le chemin qui renvoie `CFD_CURRENCY_UNVERIFIED` est la sélection d’une devise par défaut unique dans `instrument.currencies[].isDefault`. Pour une devise unique sans ce champ, le validateur accepte déjà le seul code proposé. Plusieurs devises sans défaut, plusieurs défauts ou un défaut unique explicitement faux peuvent bloquer. Les journaux du 17 ne permettent pas de déterminer laquelle de ces formes IG avait effectivement envoyée.

## Expérience hors connexion

Les tests utilisent un transport local qui refuse toute méthode autre que GET, une horloge fixe et une base SQLite temporaire. Chaque scénario du tableau charge le catalogue, injecte des prix, clôture 30 bougies M1, fait tourner le Scanner, puis relit son journal. Les paramètres des instruments autres que les identités, types et échéances cités sont synthétiques. Le résultat des quatre scénarios est un signal technique d’achat, une note finale absente et `no_trade`. Aucune commande IG n’est nécessaire pour ces essais.

| Marché et série | Preuve et conséquence |
| --- | --- |
| US Tech 100, `IX.D.NASDAQ.IEN.IP`, référence IFD | Dans la fiche témoin, EUR est absent et la qualification USD aboutit. En changeant uniquement `isDefault` de vrai à faux dans la fiche USD, on obtient `no_default`. Le chargeur demande quand même EUR/USD une fois. Le flux reçoit 1,034 / 1,035 USD pour un EUR. Le contrat demeure non valorisable, même avec `NEWS_NEUTRAL`. |
| Or, `CS.D.CFEGOLD.CEF.IP` | La fiche d’essai indique `CURRENCIES`. L’unité explicite est validée, la commission sur ce type reste sans justificatif. L’avis de comparaison −20 est enregistré. Il empêche d’assimiler la veille à une absence de signal et n’autorise aucune orientation automatique. |
| Pétrole, `EN.D.CL.FWE3.IP`, référence UEF | Pour `JAN-27`, l’essai vérifie l’unité 0,01 USD par baril et l’échelle 100. Avec une échelle 1, le premier champ rejeté est `snapshot.scalingFactor`. Même avec l’échelle correcte, le tarif du comptant ne justifie pas une commission sur cette échéance. Le contexte effectif est `NEWS_NEUTRAL`. |
| Allemagne 40, `IX.D.DAX.IFMM.IP` | La référence est analysée hors favoris. La veille de l’essai manque du flux officiel BCE. Un test indépendant rétablit la couverture BCE et Eurostat et permet la neutralité. Le tarif pour un contrat suivi reste inapplicable à cette référence hors favoris. |

Les [résultats JSON](scanner-cfd.json) donnent les champs du dernier signal d’achat journalisé dans chacun de ces quatre essais. La [capture du panneau Scanner IEN](scanner-ien.png) provient du test Qt Windows, fenêtre masquée. Les décisions des Plans et le chiffrage des simulations sont traités séparément.

## Traçabilité

- Le journal des lectures normales du catalogue DÉMO utilise `ig.demo.cfd_catalogue.v1`. La projection publique se limite aux données d’instrument, règles de négociation et instantané nécessaires aux contrôles. Les valeurs de texte hors format sont remplacées et leurs chemins apparaissent dans `excluded`. Une fiche avec exclusions ne démontre pas la valeur originale d’un champ exclu. Aucun nom de compte, identifiant personnel, en-tête ou corps de réponse brut n’est enregistré. Cette collecte ne se déclenche pas en LIVE.
- La recherche de change distingue une paire non demandée, une paire introuvable, un cours non reçu, un cours périmé et une incompatibilité. La présence d’un code étranger unique dans la fiche autorise seulement l’observation de cette paire. La qualification d’un prix de conversion exige ensuite la fiche exacte et un flux PRICE récent. Les prix de l’instantané REST ne remplacent pas ce flux.
- Les signaux gardent leur projection initiale dans `context`. `effective_context` contient la projection réellement utilisée par signal, dont `NEWS_NEUTRAL`. `input_audit` distingue lecture déterministe, comparaison éventuelle, couverture manquante et données de coût. La voie assistée directionnelle du Scanner reste celle du France 40 DÉMO lorsque ses preuves sont réunies. Le rôle d’une comparaison directionnelle fraîche sur les autres marchés est de suspendre la qualification neutre. Les protections et les seuils restent inchangés.

## Reproduction sous PowerShell

Depuis la racine du dépôt, ces commandes lancent uniquement les 12 tests dédiés. Elles ne requièrent pas d’identifiants. Le dossier temporaire proposé est neuf à chaque lancement.

```powershell
$env:PYTHONPATH = 'src'
$env:QT_QPA_PLATFORM = 'windows'
$proof = Join-Path '.codex_artifacts' ([guid]::NewGuid().ToString())
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_cfd_catalogue_evidence.py --basetemp=$proof
Get-ChildItem -LiteralPath $proof -Recurse -File -Include 'scanner-ien.png','replay.sqlite'
```

Dans chaque base temporaire `replay.sqlite`, la requête suivante donne l’observation utilisée pour l’extrait JSON.

```sql
SELECT payload_json
FROM journal_events
WHERE json_extract(payload_json, '$.signal.side') = 'buy'
ORDER BY sequence DESC
LIMIT 1
```
