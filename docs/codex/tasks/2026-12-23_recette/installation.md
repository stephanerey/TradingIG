# Installation locale du 23 décembre 2026

La version `2.0.0+20261223.1` est intégrée au projet Windows habituel. Le [rapport de recette](rapport.md) décrit la phase précédente sur copie. Le code et les tests correspondent au commit de recette local `d8863a632e4e729f3cb13fd70a3fccdf3cbc17c1`. Les documents de suivi ont été actualisés dans le projet principal. Branche de travail `docs/gui-v2-prd` conservée sans publication ni modification de l’index.

Le lanceur du bureau V2 utilise les sources locales. Une fermeture normale de l’ancienne fenêtre et une relance habituelle chargent la nouvelle version. Le titre doit indiquer `2.0.0+20261223.1`. Ouvrir **Espace de travail → Préparation** pour lire le mode de séance et le budget. La préférence enregistrée est distincte de l’autorisation effective. Le démarrage reste en Observation.

Contrôles effectués le 23 décembre après intégration

- Identité exacte des 34 fichiers de la recette et des sources du projet. Les 1 996 fichiers de l’arbre ont été comparés avant les ajouts documentaires.
- Import du module et de Préparation avec le Python habituel, cohérence du numéro de version et de la configuration du paquet.
- `scripts/recette_20261223.py` avec profil jetable et transports externes interdits, 254 tests réussis en 59,40 s, y compris les démarrages Qt et les profils migrés. Ruff valide sur les sources, les tests et le lanceur de recette.
- Aucune intervention sur les identifiants, les réglages, les bases de compte ou la fenêtre connectée. Aucun ordre ni requête payante de vérification. La relance en environnement connecté n'a pas été effectuée pendant cette intégration.
- Le comportement en cas de réponse IA tronquée (`OUTPUT_LIMIT`) reste celui de la version de recette. Il doit être examiné séparément.

Sauvegarde locale de l’état précédent sous `.codex_artifacts/installation_20261223_1724`. L’archive contient les fichiers préexistants touchés, y compris les trois documents de suivi. Le manifeste identifie les ajouts. La vérification inverse du correctif réussit sans écriture.
