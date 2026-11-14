# Décisions de conception

## D1 — Stockage des bougies

Les bougies clôturées sont stockées dans une table spécialisée, avec une identité
composite explicite : environnement, référence de compte pseudonymisée, EPIC produit,
EPIC source, base de prix, résolution et timestamp UTC. Une révision d'une même
bougie remplace seulement la projection canonique ; l'idempotence est garantie par
la clé primaire composite. Les journaux métier restent strictement append-only.

## D2 — Historique borné

La recharge est limitée en nombre de bougies et ne mélange jamais comptes,
environnements, produits, sources ou bases de prix. Les agrégations sont recalculées
depuis les seules M1 complètes.

## D3 — Exécution

Les changements de preuve sont appliqués uniquement à la simulation locale. Aucun
ordre IG, abonnement payant, mode LIVE d'exécution ou automatisme n'est ajouté.

## D4 — Preuve de prix

La preuve est un objet immuable distinct de la cotation d'affichage. Elle contient
l'identité exacte de la source et les droits d'usage. Le service de session refait
les contrôles à la soumission afin qu'une interface ou un appelant ne puisse pas
substituer silencieusement un prix, un produit, un compte ou un environnement.

## D5 — Compatibilité des checkpoints

Les anciens checkpoints locaux restent lisibles lorsque la preuve n'existait pas.
Ils ne gagnent toutefois aucun droit implicite : une nouvelle ouverture exige une
preuve fraîche conforme au contrat courant.

## D6 — Journal technique

Les états d'infrastructure et de données sont des résultats sémantiques, pas tous
des erreurs. Le journal conserve les transitions utiles et borne les répétitions
identiques pour rester exploitable après une session longue.

## D7 — R10-02 sans duplication

Les moteurs de stratégies existants satisfont déjà les contrats déclaratifs de la
première passe R10-02. Ils ne sont pas réécrits. La prochaine étape est la mesure
replay/walk-forward et le Strategy Lab, pas une seconde hiérarchie de stratégies.

