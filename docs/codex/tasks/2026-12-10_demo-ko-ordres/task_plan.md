# Barrières et ordres en attente IG DEMO

1. Qualifier les opérations Barrières et les données KO à partir des
   contrats publics IG et des preuves du dépôt. Exposer les informations
   explicitement connues et une estimation de perte fondée sur la prime
   quand la cotation du contrat le permet. Exiger une preuve de compte,
   d’instrument et de sélection du KO avant tout chemin d’écriture.
2. Relier les ordres natifs CFD documentés au pilote France 40 EUR.
   Préparer création STOP ou LIMIT, modification et annulation,
   confirmer chaque écriture et réconcilier la réponse et la liste IG.
   Réutiliser le risque, le verrou de session et le journal existants.
3. Raccorder le panneau Qt, rendre lisible la distinction entre seuil
   de déclenchement, stop de protection, limite et KO. Couvrir les
   changements de compte, refus, exécutions concurrentes et reprises.

Compétences `codex-tradingig-accounts-risk` et
`codex-tradingig-storage-audit` de la SR Method 4.1.
Le périmètre d’écriture du pilote est IG DEMO. IG LIVE reste en lecture
seule. Vérification hors ligne via transports fictifs et une base
temporaire. Les tests IG authentifiés font partie de la recette groupée.
L’instance ouverte poursuit la collecte sur sa version courante.
