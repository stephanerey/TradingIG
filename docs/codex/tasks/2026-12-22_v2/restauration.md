# Conservation de la V1 et retour arrière

## Principe

Le schéma historique de TradingIG V1 reste au niveau SQLite 7. Le bureau V2 garde
ses tables de décision, de protection et de santé dans des fichiers distincts.
L’index de lecture des anciennes propositions est facultatif. Il ne contient aucun
ordre exécutable. Les lignes `v1-lecture` décrivent les liens vers l’historique et
signalent les conditions locales suspendues. Elles n’annulent aucun ordre chez IG.
Un contrôle des positions, protections et ordres du courtier reste indispensable
avant toute reprise, quel que soit le choix de version.

Le script fonctionne hors ligne avec le Python du venv et n’ouvre pas le coffre
d’identifiants. Il écrit seulement dans les nouvelles destinations explicites ou
ajoute les liens manquants à un index V2 reconnu. Il n’effectue aucune bascule de
version et ne remplace aucun fichier de l’installation.

## Commandes PowerShell

Depuis la racine du dépôt, ces commandes utilisent les chemins par défaut du projet.
Adapter les chemins si l’application est lancée avec un autre fichier de configuration.
Choisir un dossier local privé, hors Git et hors synchronisation publique. Les copies
restent confidentielles. Les identifiants protégés restent dans le coffre Windows du
profil d’origine. Un autre profil exigera de reconfigurer les accès.

```powershell
$python = ".\.venv\Scripts\python.exe"
$homeIG = Join-Path $HOME ".trading_ig_assistant"
$db = Join-Path $homeIG "data\trading_ig_assistant.sqlite"
$config = Join-Path $homeIG "config.json"
$work = Join-Path $env:LOCALAPPDATA ("TradingIG-Controle-" + (Get-Date -Format yyyyMMdd-HHmmss))
$copy = Join-Path $work "Archive"
$index = Join-Path $work "V2\cycles.sqlite"
$restored = Join-Path $work "V1-restauree"
& $python scripts\v2_recovery.py snapshot $db $copy --config $config
if ($LASTEXITCODE) { throw "Copie incomplète" }
& $python scripts\v2_recovery.py verify $copy
if ($LASTEXITCODE) { throw "Parité non établie" }
& $python scripts\v2_recovery.py migrate $copy $index
if ($LASTEXITCODE) { throw "Indexation incomplète" }
& $python scripts\v2_recovery.py migrate $copy $index
if ($LASTEXITCODE) { throw "Seconde indexation incomplète" }
& $python scripts\v2_recovery.py restore $copy $restored
if ($LASTEXITCODE) { throw "Restauration incomplète" }
```

Si le fichier de préférences n’existe pas, omettre l’option `--config`. Ajouter à
la commande `snapshot` une option `--log chemin` par fichier de journal local
à conserver, rotations comprises. Les formats acceptés sont `.log`, `.jsonl` et leurs
rotations numériques. Les autres fichiers de la V1 restent en place. Ne fournir
aucun fichier d’authentification. Le script ne recherche pas de secrets dans les
anciens logs et n’en affiche pas le contenu.

## Ce que vérifie le script

- L’API SQLite de sauvegarde inclut les écritures validées présentes dans le WAL.
  La source est ouverte en lecture seule. La copie est comparée à l’inventaire
  précédent. Une modification pendant la copie peut nécessiter un nouveau contrôle.
- Chaque table a un effectif et une empreinte sur toutes les lignes ordonnées.
  Le manifeste compare aussi les identifiants et liens du journal, les transitions,
  les corrélations, les premières et dernières dates UTC, les montants décimaux
  par devise et statut, par couple compte et contrat pseudonymisé. Les clés des
  ordres différés Paper peuvent différer de celles des exécutions.
- Chaque point de reprise Paper est contrôlé avec sa somme de contrôle. Le dernier
  donne les effectifs ouverts, protégés, clôturés et en attente par état. Les
  propositions archivées et les conditions Paper non terminales sont indexées
  sans réactivation. Les préférences et logs explicitement inclus sont conservés
  octet pour octet.
- Le manifeste `controle.json` est écrit en dernier. Une erreur laisse l’original
  intact. Ne pas utiliser une destination partielle. Reprendre vers un nom neuf.
  Les empreintes détectent l’altération accidentelle. Elles ne constituent pas
  une signature contre la substitution malveillante de toute l’archive.

## Revenir à la version précédente

L’original V1 est toujours lisible. Pour revenir au logiciel précédent, conserver
le répertoire de travail modifié et les journaux V2. Utiliser une installation V1
préservée, dans un environnement isolé, sans restaurer une autorisation automatique.
Si une récupération de fichiers est nécessaire, utiliser le dossier neuf créé par
`restore`, qui contient `data\trading_ig_assistant.sqlite`, et selon les options
`config.json` et `logs\`. Ne pas recopier une ancienne base sur une base plus récente.
Contrôler d’abord les écarts depuis la date de sauvegarde, notamment les événements
de compte ou ordres natifs qui ont pu évoluer. Une ancienne copie ne peut pas
rétablir l’état courant du courtier. Ne jamais interrompre l’instance connectée
pour ce contrôle.

## Essai synthétique

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_v2_recovery.py
```

Quatre tests passent sur fichiers temporaires. La fixture utilise le vrai schéma,
le codec Paper, une clôture, une position protégée, une condition armée, une
proposition et ses liens d’ordre, de risque et de position, deux devises, des
préférences et un journal rotatif. Les deux indexations conservent deux éléments
de consultation. Le retour vérifie la lisibilité avec les dépôts V1. Sont aussi
testés le WAL non consolidé, l’altération d’une pièce jointe, un chemin sortant,
une base étrangère, le refus d’écraser et les quatre commandes en sous-processus.
Aucun fichier utilisateur ni service connecté n’a été utilisé dans ces essais.
