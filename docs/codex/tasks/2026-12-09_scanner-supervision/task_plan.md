# Signaux du Scanner dans le tableau de bord

## Objet du lot

Rendre visibles les observations automatiques avant soumission dans
**Tableau de bord → Suivi simulation**. Montrer une ligne par marché déjà
suivi par le Scanner, la décision technique et sa raison, la progression
des bougies et la validité disponible. Le journal des tickets soumis garde
ses filtres, ses transitions et ses positions liées. Le lot réutilise la
navigation actuelle.

L’état doit se dégrader à l’expiration, à la perte de flux et au changement
de session. Une note et un sens sont attribués à l’analyse exacte qui les
a produits. Le veto et la décision du Scanner conservent leur priorité.
Le suivi de session réutilise les instantanés existants, sans créer de
nouvelle observation dans la base ou de chemin d’exécution.

## SR Method 4.1

Routes mutation, interface, mémoire et vérification. Guide
`aurora-ui-visual-qa` et compétence `codex-tradingig-analysis-scanner`.
La lecture du code et les tests comparatifs couvrent la projection, la
portée compte/environnement, la mise à jour Qt et les vues en français
et en anglais.

## Preuves attendues

- Une session hors ligne montre le passage de bougies insuffisantes à
  une observation étayée. Le flux, l’expiration et les preuves insuffisantes
  donnent des états distincts et les chiffres indisponibles restent vides.
- Deux générations et deux instruments de cotation vérifient que l’état,
  la note et les détails ne sont pas attribués à la mauvaise source.
- Le panneau du journal garde son parcours et ses filtres. La présentation
  à 100 % et 125 % est vérifiée avec le thème Windows.
