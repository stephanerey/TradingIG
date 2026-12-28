# CURRENT_STATE.md — TradingIG

[TradingIG 2.1 · correctif du 28 décembre et vérifications hors ligne](codex/tasks/2026-12-28_publication_github/verification.md)

## TradingIG DÉMO · 28 décembre 2026 · correctif local sur 2.1.0+20261224.4

Le bureau V2 refuse une confirmation liée à une connexion remplacée. Les provisions antérieures sont à reconfirmer. La préparation du lundi et les délais du fournisseur IA ont été adaptés en conservant les contrôles du 24 décembre. Le numéro de construction reste inchangé. Le correctif est déjà en place dans le répertoire de lancement, sans ouverture de séance.

## TradingIG 2.1 · 24 décembre 2026 · construction 20261224.4

Le bureau et le moteur partagent le bilan de préparation. Une demande prématurée reste en Observation. La reprise du compte DÉMO déjà inscrit exige une capacité vérifiée. L’autorisation de récupération temporaire est séparée et limitée à la connexion. Les incidents du fournisseur et le budget local sont distincts. Aucune migration des données ni modification LIVE.

## TradingIG 2.1 · 24 décembre 2026 · construction 20261224.3

Le consentement local se rapporte à une confirmation explicite existante du compte. Préférence, autorisation et capacité de financer un ticket restent distinctes. Les anciennes préférences automatiques seules ne suffisent pas. Aucun changement LIVE.

## TradingIG 2.1 · 24 décembre 2026 · construction 20261224.2

Le démarrage reconstruit les états sans republier les anciens résultats. Le contrôle strict des doublons reste actif à l’écriture. Une instance déjà lancée en 20261224.1 nécessite une relance volontaire.

## TradingIG 2.1 · 24 décembre 2026 · construction 20261224.1

Le bureau V2 utilise des scénarios M15 identifiés localement, un avis structuré et une confirmation M5 postérieure à l’armement. La préférence enregistrée et le droit de séance sont distincts. Aucune migration destructive. La recette hors ligne est rejouable avec `scripts/recette_20261224.py`. Toute vérification chez IG nécessite une séance volontaire distincte.

## TradingIG 2.0 · 23 décembre 2026 · construction 20261223.2

[Diagnostic et prise en main](codex/tasks/2026-12-23_conventions/findings.md) · [Contrôles](codex/tasks/2026-12-23_conventions/verification.md)

Le moteur vérifie la fraîcheur des données avant envoi, précise les conditions d’un plan et explique les rejets. L’aide financière distingue une journée vérifiable, une semaine incomplète et un sommet à justifier. Les seuils et l’autorisation explicite sont inchangés.

## TradingIG 2.0 · 23 décembre 2026 · construction 20261223.1

[Installation dans le projet courant](codex/tasks/2026-12-23_recette/installation.md) · [Preuves de recette](codex/tasks/2026-12-23_recette/verification.md)

Le bureau V2 inclut désormais Préparation, le détail des références financières et le réexamen informatif des demandes de niveau. Les entrées commencent en Observation. La limite de sortie de la synthèse IA reste inchangée.

## TradingIG 2.0 · 22 décembre 2026 · construction 20261222.3

[Correction du gel à la connexion et rejeu Qt](codex/tasks/2026-12-22_v2_connexion/findings.md) · Chargement et conservation des bougies M1 hors du fil graphique. Aucun changement de stratégie, de schéma SQLite ou d’autorisation.

[Correctif de séance et recette hors ligne](codex/tasks/2026-12-22_v2_session/bilan.md) · Délai de synthèse et reprise IA, historiques H1/H4, pétrole par échéance, valorisation DÉMO et aide à la saisie des hypothèses vérifiées.

Le bureau `gui --ui v2` démarre en observation. L'autorité de séance V2 remplace la voie autonome M1 pour les nouvelles entrées. Le ticket DÉMO est raccordé à l'adaptateur et testé exclusivement hors ligne. Les relevés V1 et les contrôles d'accès existants sont conservés. Une reconnexion exige un nouveau choix de mode. Les résultats d'expérimentation restent synthétiques.

[Livraison et preuves](codex/tasks/2026-12-22_v2/livraison.md) · [Décision d'architecture](adr/ADR-20261222-autorite-seance-v2.md) · [Retour arrière](codex/tasks/2026-12-22_v2/restauration.md)

Les sections suivantes décrivent les versions antérieures.

## Validation intraday 1.1 · 18 décembre 2026

Le bureau V2 observe en parallèle les quatre CFD DÉMO exacts dans « Intraday simulé ».
Le parcours ne dispose d’aucune fonction de transmission. Les décisions actives sont inchangées.
Le comparateur 1.0 différé est reproduit avant la règle de réentrée 1.1. Départ prospectif
le 19 décembre à minuit à Paris, point descriptif après 20 séances complètes attestées.
Les preuves de risque en euros, les horaires et la couverture des avis restent à documenter.
Voir le [rapport et les commandes](codex/tasks/2026-12-18_intraday_1_1/rapport.md).

## Reprise locale du 18 décembre 2026 · DÉMO et graphique

Le bureau V2 utilise désormais le profil `demo-m1-bid:1` pour les CFD suivis en DÉMO.
Les prix du contrat exact déclenchent une hypothèse et les confirmations techniques ou
un avis qualifié des Plans v4 permettent de la retenir. Une donnée macro absente laisse
la technique autonome exploitable. Les contrôles financiers et la protection événementielle
restent obligatoires. Les droits par compte et le parcours LIVE sont conservés.
La comparaison sans et avec avis est enregistrée dans `demo_decision_v1`.

[Recette hors ligne, captures Windows et résultats du rejeu](codex/tasks/2026-12-18_reprise/verification.md).
Les constats plus anciens ci-dessous décrivent les versions antérieures.

## Scanner DÉMO après relance · 18 décembre 2026

- [Diagnostic, tests et relevés par contrat](TradingIG_Diagnostic_20261218.md).
  De 08 h 19 à 09 h 30 à Paris, les coûts ont été calculés pour les 200 évaluations
  directionnelles. Le contexte manque dans 52 cas sur le Nasdaq et 38 sur France 40.
  Aucun candidat. Les Plans ont leur propre circuit de simulation.

## Plans et chiffrage par contrat · 18 décembre 2026

- [Recette locale et preuves](codex/tasks/2026-12-18_analyse-simulation/verification.md).
  Les fiches distinguent les cinq références et les contrats suivis. Une
  activation journalise un brouillon local ou sa cause de refus. Le Scanner
  conserve son circuit d’exécution et ses seuils.
- Ordonnancement IA optionnel dans les préférences, validité des zones
  vérifiée au départ et au retour, historique consultable après expiration.
- Le rejeu du 17 identifie 39 blocages sur 56 premières activations. Les 17
  autres manquent de preuves. Les [contrôles de la nuit du 18](codex/tasks/2026-12-18_cfd-nuit/verification.md)
  couvrent les fiches DÉMO du catalogue et les séries PRICE séparées IEN et FWE3.
  Le rejeu IEN atteint le seuil sur deux minutes avec un change fictif.
  Les prix d’achat de clôture restent hors zone. Après relance,
  le Scanner accepte le change EUR/USD. Les hypothèses de coûts des Plans
  restent à vérifier séparément.
  Aucun accès IG ou IA réel pendant la recette, aucune activation LIVE.

## Diagnostic du Scanner DÉMO · soirée du 17 décembre 2026

- De 16 h 27 à 20 h 45 à Paris, 980 évaluations directionnelles sur les quatre
  favoris, zéro candidature et zéro tentative IG. Le France 40 atteint 72,06/100
  pour 75 requis. Les trois autres contrats n’ont pas de coût complet.
- Classe analytique de l’or corrigée, qualification des unités du contrat et
  découverte de la paire de change revues. Situation précise les blocages
  sur le contrat suivi. Seuils et autorisations inchangés.
- [Rapport et rejeu](codex/tasks/2026-12-17_absence-ordres/verification.md).
  Vérification hors ligne uniquement. Examiner les codes des prochaines
  évaluations après relance pour contrôler les données réellement fournies.

## Contrats et réactivité du bureau V2 · 17 décembre 2026

- Le ticket manuel reste disponible en mode Automatique. Les CFD des favoris et
  de la recherche utilisent leurs propres caractéristiques. Le Scanner peut traiter
  automatiquement les CFD suivis selon le compte, ses stratégies et ses plafonds.
  Un compte LIVE déjà autorisé en automatique a donc un périmètre élargi à la reconnexion.
  Le ticket manuel demande toujours confirmation. Aucun ordre IG pendant la recette.
- Le change s’appuie sur une paire IG vérifiée. Le pétrole utilise aussi le calendrier
  des stocks de l’EIA. Pas de modification des seuils ni des préférences enregistrées.
  Les Barrières restent simulées. Les options n’ont pas de route d’envoi vérifiée.
- Sous-graphe conserve la ligne survolée ou choisie au clavier pendant les cotations.
  Le calcul du Scanner et le journal technique utilisent deux traitements en arrière-plan.
  Les séries restent entières et la base conserve le même schéma.
- [Diagnostic et limites](codex/tasks/2026-12-17_contrats/findings.md) ·
  [Vérifications reproductibles](codex/tasks/2026-12-17_contrats/verification.md).

## Espace de travail V2 · 17 décembre 2026

- Étape 2 locale sur la base de l’étape 1. L’entrée de bureau reste `gui --ui v2`.
  La barre de titre lit la version du projet. Les Favoris, le graphique, les Plans,
  le Scanner et le ticket partagent une sélection. La consultation du catalogue
  et celle du carnet sont séparées des commandes manuelles.
- Les plans admissibles produisent des simulations locales. Les permissions IG,
  les marchés autorisés et les critères de la stratégie restent ceux du moteur.
  Une Barrière reste une estimation. Les alertes affichées couvrent la session.
- [Avant et après](codex/tasks/2026-12-17_workspace/findings.md) ·
  [Parcours et preuves](codex/tasks/2026-12-17_workspace/verification.md) ·
  [Périmètre exact](codex/tasks/2026-12-17_workspace/fichiers.md).
  Recette hors ligne sous Windows avec `python scripts/verify_daily_workspace.py --all`.

## Plans de marché V2 · 17 décembre 2026 (étape 1)

- Depuis **Espace de travail → Analyser mes marchés**, un clic manuel reste disponible
  hors budget automatique. Les délais Web et synthèse se règlent séparément.
  **Diagnostics → Requêtes IA** rapproche les phases par identifiant de cycle.
- Les cinq marchés sont comparés sur un dossier reconstruit après la recherche.
  Le panneau distingue tendance M5, avis IA, déclencheur et simulation locale.
  Une nouvelle cotation, le calendrier, le contrat exact, les coûts et le risque
  restent contrôlés. Le brouillon ne déclenche aucun envoi au courtier.
- Les réglages de coûts sont facultatifs et vides par défaut. Sans estimation
  admissible ni couverture du calendrier, la fiche explique le blocage.
  Le flux d’actualité pétrole seul ne qualifie pas le calendrier.
- [Résultats et limites de la recette hors ligne](codex/tasks/2026-12-17_plans-v2/findings.md)
  et [procédure de reproduction](codex/tasks/2026-12-17_plans-v2/verification.md).

## Qualification des propositions DEMO — 2026-12-17

- L’heure de l’inflation Eurostat est déterminée par sa règle de
  publication et le jour du calendrier officiel. La couverture Fed
  associe un calendrier partiel à la borne effective de ses mois
  publiés. Les intitulés informatifs restent consultables.
- Le Scanner admet une veille neutre DEMO par marché lorsque les
  sources et le calendrier la justifient. Il vérifie de nouveau le
  périmètre de la preuve avant le ticket. Un CFD exact peut bénéficier
  du barème de commission publié sous ses conditions.
- Le tableau indique le seuil de classement d’une proposition. Le
  rejeu d’un achat France 40 à 8 h 24 donne 67,65/100 au seuil de 75,
  une fois l’horaire de l’inflation corrigé.
  [Constats de la session](codex/tasks/2026-12-17_demo-qualification/findings.md)

## CFD suivis et journal des requêtes OpenAI — 2026-12-16

- Le Scanner conserve une évaluation par EPIC pour les séries propres
  aux CFD suivis. DEMO et LIVE utilisent les permissions, plafonds et
  qualifications du compte. La fiche IG doit confirmer les unités et
  la valeur du point dans la devise du compte. Les Stops et clôtures
  des positions du Scanner conservent le même contrat.
- **Diagnostics → Requêtes IA** indique les heures, le type d’appel,
  le modèle et la réponse ou l’erreur. Les contenus expurgés sont
  visibles pendant la session. Le journal conserve les métadonnées.
- Les étapes du Scanner et les motifs de blocage sont détaillés et
  colorés dans le Tableau de bord. Le diagnostic historique sur l’or
  et les conditions du parcours multi-contrat sont documentés.
  [Constats](codex/tasks/2026-12-16_market-plans/findings.md)

## Plans de marché consultatifs — 2026-12-16

- **Tableau de bord → Plans de marché** présente cinq sous-jacents dès la
  connexion IG, avant la qualification du Scanner. La vue indique le
  scénario, la condition de réexamen, la cotation Bid et Ask, les niveaux
  et les contrats observés. Les alertes locales suivent une transition de
  plan et restent actives pendant que la fenêtre est en arrière-plan.
- **Paramètres → Automatisation** configure séparément la vue et son
  actualisation IA. Une analyse OpenAI utilise une recherche commune et
  une demande structurée, soit deux unités du budget partagé en automatique.
  Depuis la correction V2, les demandes manuelles sont comptées séparément.
  Les deux requêtes passent hors du thread graphique. Au retour, seules
  les données datées de la session courante peuvent enrichir la vue.
- Le journal consigne la création et les révisions d’un plan, le contexte
  reçu, les cotations et les issues observées. Le parcours consultatif
  ne possède aucune dépendance au circuit de mutation IG.
- Le simulateur compte le spread et le glissement une fois. Le rejeu
  France 40 du 15 décembre à 8 h 27 retrouve 0,54 R au prix Ask et le
  témoin du Scanner à 67,65/100.
  [Audit du journal et commande de rejeu](codex/tasks/2026-12-16_market-plans/audit.md)

## Indicateurs des valeurs suivies et calendrier — 2026-12-15

- Les graphiques des valeurs suivies calculent les indicateurs sur les
  bougies clôturées du contrat, de la période et de la base sélectionnées.
  Les niveaux issus d’un signal du Scanner gardent leur provenance et
  leur contrat. Le tableau de bord expose le classement, le coût rapporté
  au gain brut et l’échéance qui explique le risque événementiel.
- Deux flux officiels ciblés et récents peuvent attester une veille neutre
  même pendant une période sans article récent retenu au compteur de
  pertinence. Le calendrier Eurostat applique les heures publiées pour
  les séries documentées. Une annonce à 11 h assujettie à cette règle
  suspend les ouvertures de 10 h 30 à 11 h 15. À la fin de la fenêtre,
  la décision attend un signal technique postérieur ou égal à 11 h 15.
- Le rejeu du France 40 à 8 h 27 explique un classement de 67,65/100
  sous le seuil de 75 avec la veille et le calendrier corrigés. Le
  signal d’achat avait une zone plus basse que l’offre de la capture.
  [Vérification](codex/tasks/2026-12-15_rejeu-nocturne-indicateurs/verification.md)

## Veille neutre et valeurs suivies DEMO — 2026-12-14

- Le CFD France 40 EUR en DEMO peut retenir une configuration technique
  avec une actualité à **0/100 · neutre**. Cette note exige une veille
  récente Insee et Eurostat, aucune actualité pertinente en suspens et
  un calendrier qualifié. Le classement exclut alors le poids de
  l’actualité. La fraîcheur des cours, les coûts, le risque et les limites
  du compte restent requis. La preuve est revue avant l’envoi et toute
  ouverture issue de cette règle reste hors qualification LIVE.
- Le catalogue privilégie les métadonnées structurées du contrat IG. Le
  CFD France 40 récupère son type et son calcul de frais même si une
  ancienne fiche lui attribuait le type Barrière. L’état des marchés
  affiche le sens du signal et ses motifs de blocage.
- Les listes jamais configurées des comptes CFD DEMO démarrent avec
  France 40 `IX.D.CAC.IMF.IP`, Or Spot `CS.D.CFEGOLD.CEF.IP`, US Tech 100
  `IX.D.NASDAQ.IFD.IP` et Pétrole US `CC.D.CL.UEF.IP`. Les listes
  enregistrées, y compris celles vidées, sont reprises par compte.
  [Vérification](codex/tasks/2026-12-14_actualite-neutre-demo/verification.md)

## Gel de navigation et qualification du pilote DEMO — 2026-12-14

- Le Scanner réutilise le journal SQLite initialisé au démarrage et
  évite de reconstruire les indicateurs quand seule la bougie M1 en
  cours évolue. Le graphique groupe les mises à jour et retire les
  tracés redondants. Le journal applicatif capture une pile du thread
  graphique après cinq secondes sans réponse.
- Le Tableau de bord affiche les causes d’un signal directionnel écarté.
  Une échéance officielle située hors de l’horizon reste affichée. Un
  calendrier dont la couverture est absente reste inconnu.
- Le CFD France 40 EUR en DEMO peut utiliser le tarif standard IG France
  quand un prix exact et récent atteste le spread et que la commission
  est absente des réglages. La note d’actualité reste obligatoire.
  Avec l’analyse automatique autorisée, une note signée et étayée par
  deux éditeurs officiels peut entrer dans la décision de ce seul pilote.
  Le ticket vérifie la même preuve à l’envoi. Cette provenance est
  identifiée dans le carnet DEMO et exclue de la qualification LIVE.
  [Vérification](codex/tasks/2026-12-14_blocages-demo-et-gui/verification.md)

## Stabilité du Scanner en séance — 2026-12-14

- **Valeurs suivies** conserve les largeurs de Cours, Technique et
  Actualité pendant les mises à jour. La note technique déjà valide
  reste visible pendant les nouvelles réceptions de graphique.
- Les réceptions de référence et les prix exacts du contrat ont des
  provenances distinctes. En cas de HTTP 500 sur le lot de catalogue,
  le repli priorise les références et isole un échec individuel.
- **Paramètres → Frais du Scanner** enregistre les frais estimés.
  Le Scanner peut exploiter le contexte intrajournalier qualifié de
  la veille pour le marché évalué. Les preuves manquantes restent
  visibles parmi les causes de blocage.
  [Vérification](codex/tasks/2026-12-14_stabilisation-scanner/verification.md)

## Préférences et reprise du Scanner — 2026-12-14

- **Paramètres → Automatisation** indique le compte IG concerné par
  les réglages d’ordres et la portée commune de la veille et de l’IA.
  Une mise à jour relit la configuration hors du dépôt, y compris le
  choix historique de démarrage de la veille quand la préférence V2
  correspondante manque.
- Le catalogue essaie une fiche exacte après un HTTP 500 du lot.
  Le Scanner reprend après une coupure dès que sa fenêtre M1
  continue et fraîche atteint le minimum requis. Le Tableau de bord
  indique les causes observées lorsqu’un signal reste écarté.
- L’en-tête garde son état connecté pendant une actualisation.
  Une opération courtier verrouille temporairement la déconnexion
  et le changement de compte.
  [Vérification](codex/tasks/2026-12-14_preferences-reprise-scanner/verification.md)

## Notes et cours de référence hors séance — 2026-12-13

- Le Tableau de bord présente un **cours de référence daté** si le
  cours exact du contrat suivi manque. En l’absence de note journalisée,
  il recalcule la note technique à partir du dernier bloc M1 continu
  et qualifié du compte actif. La note et le cours proviennent du
  Scanner et de ses archives en lecture seule pour cet affichage.
- Le catalogue complète une réponse groupée partielle avec des
  lectures IG bornées. Les Diagnostics affichent la couverture
  réelle de la veille publique. Une note d’actualité reste disponible
  lorsqu’elle repose sur des preuves qualifiées pour le marché.
  [Vérification](codex/tasks/2026-12-13_notes-debut-session/verification.md)

## Données affichées hors séance — 2026-12-13

- À la connexion, la GUI V2 relit les fiches IG des valeurs suivies et
  les références du Scanner, y compris si le catalogue local est vide.
  Les cours du relevé restent indicatifs avant réception d’un prix frais.
- Le Tableau de bord relie une Barrière France 40, les variantes US Tech
  100 et Pétrole US observées aux marchés analysés, avec la mention
  **Référence indicative** quand la liaison ne dispose pas d’une
  qualification métier. Une note technique d’archive affiche sa date.
- Le Tableau de bord affiche les variations de référence reçues d’IG
  si elles permettent un aperçu et si une tendance qualifiée manque.
  La liste vide explique la disponibilité du flux, la fermeture attestée
  ou le nombre de bougies M1 reçues pour chacun des cinq marchés.
  [Vérification](codex/tasks/2026-12-13_disponibilite-notes/verification.md)

## Tableau de bord opérationnel et automatisation — 2026-12-12

- La GUI V2 ouvre directement le **Tableau de bord**. La tendance,
  les valeurs suivies, les opportunités filtrables et le carnet IG
  partagent la même vue. Le menu **Outils** donne accès aux sources,
  aux graphiques, au catalogue et à la recherche.
- **Paramètres → Automatisation** mémorise le mode Lecture seule,
  Confirmation manuelle ou Automatique pour le compte IG connecté.
  Le plafond porte soit sur le nombre d’engagements simultanés, soit
  sur le notionnel brut. Positions, ordres en attente et soumissions
  ambiguës sont pris en compte avant un nouvel envoi.
- Le Scanner journalise ses candidats et leur disponibilité. Après
  un report d’actualité, une décision exige un nouveau signal. Le
  pilote CFD France 40 EUR prépare, transmet et réconcilie l’ordre
  dans le même compte. Le Carnet garde les expirations et les
  transactions de clôture attestées. L’association à une proposition
  s’affiche lorsque des références IG exactes permettent de la prouver.
- La veille publique démarre par défaut. Tavily, X et OpenAI se
  règlent séparément. OpenAI est borné par un nombre de tentatives
  quotidiennes partagé et aucun appel autonome ne peut émettre un ordre.
  [Recette groupée](codex/tasks/2026-12-12_poste-de-trading/verification.md)

## Passe finale et pilote manuel IG LIVE — 2026-12-12

- **Positions et ordres** permet l’achat, la vente, le resserrement du
  stop, la clôture et la gestion des ordres en attente STOP/LIMIT sur le
  pilote CFD France 40 EUR. Le lancement standard conserve LIVE en
  lecture seule. L’option `gui --ui v2 --enable-live-manual` met en
  service le panneau LIVE, avec armement des ouvertures par session
  et confirmation individuelle sur le compte réel. La séparation de
  DEMO et LIVE couvre le transport, le journal et les cotations.
- **Strategy Lab** teste des fenêtres M1 séparées. Il distingue les
  fermetures attestées des interruptions inconnues et détaille les
  résultats par fenêtre et contexte d’actualité reçu. Le post-mortem
  retrouve le motif des propositions écartées dans le journal.
- **Veille mondiale** affiche la couverture et le délai médian par
  source officielle. Elle intègre le NBS Chine et une comparaison du
  PIB américain à une enquête de prévision déjà reçue. Le suivi X de
  Donald Trump et Elon Musk est facultatif, borné et nécessite un
  jeton autorisé.
- La fiche Barrière affiche le KO lorsque les métadonnées IG
  l’attestent. L’envoi d’une Barrière dépend encore de la preuve du
  contrat IG de sélection du KO. Les parcours techniques utilisent
  un courtier fictif et la recette sur les comptes IG reste à effectuer.
  [Recette groupée](codex/tasks/2026-12-12_recette-finale/verification.md)

## Barrières et ordres en attente IG DEMO — 2026-12-10

- **Positions et ordres → En attente** lit les ordres chez IG DEMO.
  Le pilote France 40 CFD EUR prépare les ordres natifs STOP et LIMIT,
  jusqu’à annulation ou jusqu’à une échéance UTC. Création, modification
  et annulation demandent une confirmation par action. IG surveille
  ensuite le seuil. Le journal et la relecture broker attestent l’effet.
- **Valeurs suivies → Plan de trade** présente la fiche Barrière IG DEMO.
  Le KO explicite, l’échéance et la prime sont affichés lorsqu’ils sont
  attestés. La perte au KO et le résultat brut à une prime cible utilisent
  la cotation du contrat exact et la valeur du point. L’ouverture demande
  encore une preuve de soumission et de sélection du KO auprès d’IG.
- Le lot technique est exercé avec un courtier fictif. La recette
  authentifiée IG DEMO reste groupée. IG LIVE est en lecture seule.
  [Vérification](codex/tasks/2026-12-10_demo-ko-ordres/verification.md)

## Suite R11 pendant la collecte — 2026-12-10

- **Tableau de bord** ouvre le suivi de simulation. Il montre les
  tickets prêts, en attente ou bloqués et les positions simulées ouvertes.
  Les préparations précédentes restent consultables après relance, avec
  leur motif et leur échéance. Une ouverture repart d’une évaluation sur
  signal frais et requiert la confirmation manuelle.
- **Diagnostics → Qualité des données** affiche la base de prix. Un
  double-clic sur une série M1 admissible préremplit le marché, le compte,
  les dates et la base de prix dans **Strategy Lab**. Le rejeu est lancé
  explicitement. Les archives restent soumises aux contrôles de continuité.
- **Strategy Lab** accepte jusqu’à 8 000 bougies M1 contiguës sur un
  marché et 4 000 par marché pour une comparaison de portefeuille. Le
  comparatif rend visibles le volume effectivement qualifié, les fenêtres
  de test et le nombre de décisions par résultat.
- **Macro / IA → Veille mondiale** lit aussi les publications BEA et
  U.S. Census toutes les trois minutes. Le PIB réel américain affiche la
  variation trimestrielle annualisée déclarée, lorsque sa période est
  vérifiable. Les statistiques sans consensus attesté restent contextuelles.
- Validation groupée des flux et du pilote IG DEMO en séance.
  [Vérification](codex/tasks/2026-12-10_suite-r11/verification.md)

## Passe groupée R11 — 2026-12-10

- **Historique / Analyses → Strategy Lab** lance désormais les replays
  hors ligne depuis un exemple fictif ou des archives locales M1. Les
  stratégies et profils sélectionnés comparent la technique, le
  calendrier et l’actualité. L’expérience dispose d’une progression,
  d’un arrêt, d’un export CSV et du détail des motifs. Les résultats
  archivés réutilisent le registre d’expériences existant. La comparaison
  des plafonds 1, 2 et 3 utilise un exemple ou des archives de marchés
  alignées. Une synthèse IA facultative présente le contenu agrégé, le
  modèle et le coût indicatif avant une confirmation par demande.
- **Macro / IA → Veille mondiale** relit les communiqués publics prioritaires
  toutes les trois minutes. Le démarrage de la veille publique peut être
  mémorisé et les recherches Tavily disposent d’une activation séparée.
  La qualification et l’heure de disponibilité des nouvelles preuves sont
  prises en compte dans le rejeu historique.
- **Tableau de bord → Suivi simulation** conserve les tickets Scanner
  écartés explicitement et les expirations hors temporisation attestée.
  Ces décisions sont consultables avec leur chronologie et leurs motifs.
  L’ouverture en simulation exige une confirmation manuelle.
- La fiche regroupe la campagne technique et la recette ultérieure sur
  TradingIG et IG DEMO. [Vérification](codex/tasks/2026-12-10_bloc-r11/verification.md)

## Journal des décisions et des clôtures simulées — 2026-12-10

**Tableau de bord → Suivi simulation** relit la chronologie d’un ticket
Scanner après soumission. Le détail rattache le signal initial et le
signal confirmé aux phases d’attente, de réévaluation et de contrôle
observées avant l’ouverture. Une clôture locale journalisée montre le
motif, la quantité initiale, les prix d’entrée et de sortie finale ainsi
que le PnL net simulé. Ces données restent consultables après relance
dans le périmètre du compte qui a fourni la cotation.
[Vérification](codex/tasks/2026-12-10_journal-simulation/verification.md)

## Chronologie des tickets de simulation — 2026-12-10

Dans **Tableau de bord → Suivi simulation**, la ligne sélectionnée affiche
les changements d’état, les motifs et leurs heures UTC. Le contrôle de
risque courant indique la perte estimée, le budget et les plafonds de
positions lorsque l’évaluation fournit ces chiffres. Chaque transition
conserve les valeurs qui étaient disponibles à ce moment. La chronologie
du brouillon reste en mémoire pendant la session. L’ouverture reste
soumise à confirmation manuelle dans le ticket.
[Vérification](codex/tasks/2026-12-10_ticket-decision-history/verification.md)

## Tickets préparés dans le tableau de bord — 2026-12-10

**Tableau de bord → Suivi simulation** affiche les tickets préparés à
partir du Scanner. Chaque ligne indique le contrat, le sens, le motif,
l’échéance éventuelle et l’état **En attente**, **Bloqué** ou **Prêt à
confirmer**. Plusieurs contrats restent suivis quand on change de page.
**Voir le ticket** rouvre le brouillon exact et ses paramètres. L’ouverture
reste soumise à une confirmation manuelle dans le ticket. Les brouillons
sont limités à la session et au compte courant.
[Vérification](codex/tasks/2026-12-10_dashboard-tickets/verification.md)

## Temporisation du ticket issu du Scanner — 2026-12-09

Le double-clic dans **Valeurs suivies → Analyse technique** prépare le
ticket à partir du candidat sélectionné. Une attente calendrier affiche
son échéance et conserve le brouillon dans la session. À l’échéance, le
ticket se réévalue automatiquement avec un nouveau signal du même
instrument, de la même stratégie et du même sens, une cotation récente
et le contexte intrajournalier recalculé. L’ouverture reste soumise aux
contrôles de risque et à la confirmation manuelle.
[Vérification](codex/tasks/2026-12-09_ticket-temporisation/verification.md)

## Calendrier et actualité sur les signaux — 2026-12-09

**Tableau de bord → Suivi simulation** explique l’effet consultatif du
calendrier et de la note d’actualité intrajournalière de la veille sur
un signal directionnel actuel. Le détail montre le motif, l’annonce
et sa fenêtre d’attente lorsqu’elles sont attestées. Le tableau reprend
les données déjà publiées par la veille.
[Vérification](codex/tasks/2026-12-09_scanner-contexte/verification.md)

## Du signal au ticket simulé — 2026-12-09

Le suivi de la simulation explique le stade du signal sélectionné. Dans
**Valeurs suivies → Analyse technique**, le double-clic sur le candidat
du produit exact ouvre le ticket de simulation et évalue ses conditions.
Le ticket reprend le sens, les niveaux et la fenêtre du signal. Le
journal donne le signal source et les faits chiffrés du risque lorsque
la soumission les atteste. Les montants affichés ont deux décimales.
[Vérification](codex/tasks/2026-12-09_signal-proposal/verification.md)

## Signaux du Scanner dans le tableau de bord — 2026-12-09

**Tableau de bord → Suivi simulation** montre l’état courant des marchés
suivis par le Scanner dès que l’application reçoit leurs données. Le motif
explique le chargement des bougies, l’attente, un veto ou une piste
technique. Les détails indiquent l’instrument analysé et, si elle est
attestée, la validité. La perte du flux, l’expiration et le changement de
session invalident la présentation courante. Le journal des tickets soumis
reste consultable en dessous.
[Vérification](codex/tasks/2026-12-09_scanner-supervision/verification.md)

## Positions IG DEMO dans le tableau de bord — 2026-12-09

**Tableau de bord → IG DEMO** montre les positions ouvertes du compte
courtier sélectionné avec le prix d’entrée, le stop et la limite. La
première consultation charge l’état si celui-ci est encore inconnu.
Le tableau suit les retours du contrôleur après une ouverture, une
modification ou une clôture. L’onglet **Suivi simulation** lit le journal
de la simulation locale.
[Vérification](codex/tasks/2026-12-09_dashboard-ig-demo/verification.md)

## Suivi des propositions de simulation — 2026-12-09

**Tableau de bord → Suivi simulation** affiche les propositions journalisées,
les positions locales corrélées et les transitions de la ligne sélectionnée.
Les filtres portent sur l’état, le produit, la stratégie et la période. La
lecture est isolée par environnement et compte et se met à jour après une
soumission ou une clôture dans la simulation. Les prix et résultats dépendent
des preuves de la session locale. Les signaux avant soumission restent dans
le Scanner et les contrôles du ticket.
[Vérification](codex/tasks/2026-12-09_supervision-proposals/verification.md)

## Post-mortem du replay — 2026-12-09

`replay-economics --example --post-mortem` relie les décisions des trois
variantes à leurs attentes, refus et exécutions simulées. Le rapport donne
les délais, prix, commissions et incertitudes observables. L’export
`--post-mortem-csv` détaille chaque décision et chaque variante.
`replay-economics --capacity-example` rejoue trois propositions fictives
avec un capital commun et des plafonds séparés de 1, 2 et 3 positions.
Le contrôle sur le France 40 archivé a expliqué 30 décisions sans entrée.
[Vérification](codex/tasks/2026-12-09_replay-postmortem/verification.md)

## Simulation comparative — 2026-12-09

La commande locale `replay-economics --example` compare la technique,
le filtre calendrier et le filtre calendrier plus actualité. Le moteur
réutilise le courtier de simulation et le RiskEngine avec des coûts
communs. Les séances archivées se sélectionnent en lecture seule sur
les premières réceptions STREAM de la série exacte. Un contrôle sur
82 bougies France 40 a vérifié la lecture et les motifs des non-exécutions.
[Vérification](codex/tasks/2026-12-09_simulation-comparative/verification.md)

## Blocage de la connexion IG — 2026-12-09

La pile Python du processus figé a localisé l’attente dans le recalcul de
style d’une carte du compte après la réussite de la connexion. Les cartes
et le bouton de connexion sélectionnent des variantes Qt à style fixe.
Le contrôle a rejoué connexion, changement de compte et reconnexion en
Windows avec le thème réel et un transport IG simulé.
[Vérification](codex/tasks/2026-12-09_ig-connection-hang/verification.md)

## Pertinence de la note d’actualité — 2026-12-09

- Le France 40 reçoit les publications conjoncturelles de l’Insee, et les
  indices européens reçoivent les indicateurs Eurostat horodatés. Les
  communiqués institutionnels génériques quittent la liste par marché.
- **Macro / IA → Note par marché → Analyser l’actualité** prépare un aperçu de
  titres publics qualifiés à 6 h, 24 h ou 7 jours. Une confirmation lance un
  appel OpenAI borné. L’interprétation citée expire dans la session et
  l’application calcule les contributions.
- Le contrôle Windows a utilisé les vraies sources et un retour OpenAI
  simulé. [Vérification du lot](codex/tasks/2026-12-09_market-news-relevance/verification.md)

## Note d’actualité par marché — 2026-12-08

- **Macro / IA → Note par marché** expose la note technique du Scanner,
  le biais d’actualité et ses preuves par horizon, la confiance et la
  temporisation FOMC. **Exemple expliqué** montre le calcul sur un cas fictif.
- Les règles expérimentales signées couvrent l’offre de brut attestée par
  l’EIA et les variations explicites des taux de la Fed pour l’or. Une
  preuve insuffisante garde le score inconnu.
- Le France 40 affiche un contexte de fond chiffré à partir du PIB trimestriel
  français d’Eurostat. La note de court terme dépend de ses propres preuves.
  L’interface explique les états de connexion et de préchauffage du Scanner.
  [Vérification France 40](codex/tasks/2026-12-08_france40-score/verification.md)
- Le replay compare trois variantes sur les mêmes décisions techniques. Les
  révisions sont relues à leur heure de réception. La
  [vérification du lot](codex/tasks/2026-12-08_market-sentiment/verification.md)
  distingue les décisions sur fixture des résultats financiers à mesurer.

## Veille mondiale en observation — 2026-12-08

- **Macro / IA → Veille mondiale** affiche communiqués, actualités et
  échéances. Le tableau indique la source, les marchés associés par thème,
  l’heure annoncée ou publiée, la réception et le délai mesurable.
- La veille démarre à la demande. Les communiqués publics sont relus toutes
  les cinq minutes, les calendriers toutes les heures et GDELT toutes les
  trente minutes lorsqu’il est activé. Les recherches Trump et Musk
  sont horaires, facultatives et soumises au budget Tavily partagé.
- Le journal SQLite permet de retrouver les observations et les résultats de
  collecte à la relance. Les heures d’origine incertaines restent inconnues.
  Les publications Eurostat sans horaire officiel documenté restent
  affichées à la journée près.
- Les limites de couverture, les résultats réseau et la campagne locale sont
  consignés dans la [vérification du lot](codex/tasks/2026-12-08_world-watch/verification.md).

## Ordres manuels IG DEMO — 2026-12-08

- La GUI V2 présente **Positions et ordres → IG DEMO manuel** pour le compte CFD en EUR.
  Le pilote couvre BUY, SELL, le resserrement d’un stop fixe et la clôture
  intégrale du France 40 au comptant (`IX.D.CAC.IMF.IP`, taille `0,5`). Les
  ouvertures sont bloquées au démarrage et après changement de compte.
- Le ticket affiche pendant la saisie la perte au stop et le gain possible à
  la limite, en EUR avant coûts. La limite facultative accompagne le stop à
  l’ouverture. Son niveau est vérifié puis affiché dans les positions, et un
  resserrement du stop le préserve. Le KO relève du produit Barrière.
- Le compte DEMO sélectionné a été confirmé plat en lecture seule malgré la
  présence d’un second compte CFD EUR dans l’inventaire IG. Le compte du pilote
  se lie à la première ouverture confirmée ou encore à réconcilier. Les
  préparations BUY et SELL ont réussi sur le compte sélectionné avec le flux
  IG et les paramètres de la capture.
- Le clic d’envoi signalé a été annulé avant la requête d’ordre. Après
  correction, le cours indicatif d’un ordre au marché peut bouger si le
  risque confirmé et les règles de distance restent respectés. Le motif d’une
  annulation est enregistré et le résultat du dernier envoi est affiché
  pendant la session. BUY et SELL ont atteint la frontière d’écriture avec
  le transport d’ordre intercepté et les lectures authentifiées sur IG DEMO.
- Le BUY utilisateur de `0,5` a été confirmé par IG DEMO à 16 h 33, heure de
  Paris. La relecture a retrouvé la même position sur le compte de l’aperçu
  My IG, avec entrée `8 341,3`, stop `8 311,3` et limite `8 401,3`. La GUI V2
  affiche les positions courtier dans **Positions ouvertes** et le volet
  **IG DEMO manuel** pour la saisie et la gestion. Les positions simulées dans
  TradingIG se consultent dans **Simulation locale**.
- La clôture opérateur du même BUY a été confirmée par IG DEMO le 8 décembre à
  16 h 45 au cours `8 334,3`. **Historique des ordres** affiche les activités
  de positions des 30 derniers jours sur le compte DEMO sélectionné. Une lecture
  authentifiée a retrouvé l’ouverture et cette clôture.
- Le ticket expire après 60 secondes. Avant l’envoi, la session active, la
  cotation exacte, les règles du contrat, l’exposition et le risque sont
  contrôlés. Le journal SQLite bloque un second envoi tant que la confirmation
  et l’état des positions ne concordent pas. Une reprise demande une relecture.
- Le code et les scénarios hors ligne sont vérifiés selon SR 4.1. La
  [validation depuis la GUI sur IG DEMO](codex/tasks/2026-12-08_manual-demo/verification.md)
  reste à compléter pour l’ouverture SELL et le resserrement. LIVE est en lecture seule et AUTO reste
  désactivé. Les lots de veille mondiale et de notation d’actualité suivent le
  [plan validé](prd/02_tasks/phases/DEMO_manuel_et_veille_mondiale.md).

## Scanner et périmètre DEMO — 2026-12-08

- Les quatre vues de marchés du Scanner ajoutent désormais la référence aux
  valeurs suivies lorsqu'il existe un produit IG de même EPIC dans le catalogue
  courant. Une correspondance indirecte ouvre le choix du contrat explicitement
  associé. Un changement de compte invalide ce choix.
- L'utilisateur autorise le chantier d'ordres manuels sur IG DEMO et confirme la
  lecture seule pour IG LIVE.
  Périmètre et critères détaillés dans le
  [plan DEMO et veille mondiale](prd/02_tasks/phases/DEMO_manuel_et_veille_mondiale.md).

## Correctif des profils IG — 2026-12-08

- Les paramètres GUI V2 exposent **IG DEMO** et **IG LIVE** dans
  **API fournisseurs de données**. Chaque profil utilise la même entrée
  du coffre Windows pour la connexion, la consultation et le test REST.
- Le test sur demande s'exécute en worker Qt et conserve son résultat ainsi que
  la date du dernier succès par profil. L'écran masque automatiquement les
  secrets après huit secondes et en quittant le profil, la page ou la fenêtre.
- Les anciennes entrées portant un environnement restent compatibles. Le coffre
  générique IG est laissé intact et ignoré. Les entrées OpenAI et Tavily restent
  gérées par le coffre fournisseur existant.
- Procédure de saisie et de validation : [Profils IG](codex/IG_CREDENTIALS.md).
  Les deux tests authentifiés sont à faire par l'utilisateur avant la reprise de R11.

## Checkpoint de reprise R11 — 2026-12-08

- Le projet est repris sous Windows dans `E:\PLDesign\IG_trading`, sur
  `docs/gui-v2-prd` depuis le checkpoint distant `b536149`.
- Le venv Python 3.12.8 est reconstruit localement avec les extras
  `secure-store,dev,gui`; PyCharm Community dispose d'une configuration locale
  ignorée par Git pour lancer `gui --ui v2`.
- La baseline du nouveau PC est verte : 785 tests unitaires dans la campagne
  principale après R11-01A, 25 tests GUI/Lightstreamer isolés, 1 test
  replay/intégration, Ruff, compileall et `git diff --check`.
- R11-00 est documenté dans
  `docs/codex/tasks/2026-12-08_r11-strategy-lab/coverage_matrix.md`. Les
  fondations R10 sont réutilisées ; aucun moteur parallèle n'est créé.
- Le premier lot R11-01A qualifie désormais une période SQLite par pages bornées,
  avec correction canonique, budget mémoire, empreinte incluant les bornes UTC,
  warm-up, gaps attestés et conversion en `ReplayDataset` future-blind. Une
  sélection vide, trop grande, trop courte ou discontinue est refusée
  explicitement.
- Le smoke natif GUI V2 sans credentials ouvre Dashboard, Scanner, Valeurs
  suivies, Positions, Historique/Strategy Lab, Diagnostics et Paramètres sans
  erreur critique. La SQLite locale neuve passe `PRAGMA quick_check = ok` en
  schéma 7.
- R10 reste `implemented_pending_grouped_validation` et ses onze validations
  humaines ne sont pas déclarées acquises. LIVE reste lecture seule, AUTO et les
  mutations broker restent désactivés.

## Checkpoint de continuité — 2026-12-07

- La branche de continuité est `docs/gui-v2-prd` ; le checkpoint R10 vérifié est
  `9abbd8ed80bec39868964ce913d4a0172932757a`.
- R10 reste `implemented_pending_grouped_validation` : code et tests hors ligne
  sont verts, mais les validations Windows/IG, longue session et financières ne
  sont pas déclarées acquises.
- Le prompt R11 complet et la procédure de reprise sur un autre PC sont versionnés
  dans `docs/prd/02_tasks/phases/R11_strategy_lab_postmortem_dashboard.md` et
  `docs/codex/CONTINUATION_HANDOFF_2026-12-07.md`.
- Une archive runtime privée vérifiée a été produite séparément ; elle ne fait pas
  partie du dépôt et ne contient aucun secret. AUTO et toute mutation broker
  restent désactivés.

## Dernière mise à jour
- Date : 2026-12-08
- Auteur : Codex / humain

## Résumé court
Application desktop PyQt5 existante, conservée et reprise sans reconstruction. SR Method 4.1 est installé et vérifié. R00–R07 et les lots GUI Paper sont terminés avec preuves locales. Une proposition validée peut ouvrir une position dans une session Paper strictement locale, avec vues Positions/Ordres/Journal, suivi du P&L estimé, resserrement manuel du stop et clôture locale explicite. Deux actions explicites permettent de sauvegarder ou restaurer le dernier checkpoint local append-only et contrôlé par checksum ; aucune base n'est ouverte au démarrage. Le ticket propose par défaut des distances relatives stop/objectif `4/12`, cohérentes avec le profil initial equity 1 000 EUR/risque 1 %/taille 1, avec un mode absolu alternatif ; le KO Barrière reste absolu et sa perte max initiale de 9 EUR est une hypothèse Paper à vérifier. Le test R07 DEMO borné a confirmé une ouverture CFD minimale, un resserrement de stop et une clôture avec zéro position finale. R05 dispose de frontières typées pour macro/news et IA ainsi que de sources automatisées Fed/BCE en lecture seule. Le probe GUI OpenAI a été validé humainement avec `gpt-6-luna`. Après ce probe, une action manuelle ou un consentement distinct de session peut envoyer au modèle jusqu'à 20 titres officiels autorisés, sous forme de preuves grises sans score, puis afficher une analyse consultative séparée dans le ruban. Le consentement périodique, désactivé et non persisté par défaut, déclenche au plus un appel toutes les 15 minutes et le résultat ne touche ni scanner, ni ticket, ni ordre. R08 dispose d'un gate AUTO default-deny, de métriques replay, d'un flux future-blind, d'un orchestrateur de signaux et de plans chronologiques/walk-forward liés à l'empreinte du dataset, purement hors ligne et sans chemin broker. La GUI V2 propose le pilote manuel sur IG DEMO et la lecture seule sur IG LIVE. Les vues de simulation affichent le mode Simulation locale ; les contrats internes historiques restent nommés PAPER pour compatibilité. AUTO et toute exécution broker LIVE restent désactivés.

## Stack détectée
- Python : 3.12.8 dans `.venv` projet (`pyproject.toml` exige >=3.11)
- Layout : `src/trading_ig_assistant`
- UI : PyQt5 + pyqtgraph
- Tests : pytest
- Packaging : `pyproject.toml` / setuptools

## Dernière tranche terminée
- SR00, R00–R07, le ticket GUI, la session/les vues Paper et les cœurs génériques replay R08-2/5
  sont terminés localement, sans commit.

## Tranche active
- La passe R11 du 10 décembre relie le dataset SQLite borné, le moteur
  déterministe, les comparaisons et la GUI. La recette en séance reste
  ouverte. Les preuves hors échantillon dépendent de la couverture des
  archives observées et de la pertinence des hypothèses de coûts.
- Le périmètre d'implémentation demandé par le prompt consolidé R10 est désormais
  couvert jusqu'aux fondations R10-07 et dashboard prévues à ce stade. Les ordres
  conditionnels logiciels et les clôtures partielles sont inclus dans le checkpoint
  local ; une restauration ne recrée jamais une observation de marché fugitive.
  Le contexte macro/IA est conservé point-in-time avec modèle, version, sources et
  validité, sans corps d'article, afin que les replays ne puissent pas consommer une
  information future. Les expériences ont une identité déterministe et des statuts
  gouvernés : l'ex-post reste hypothèse et `OOS_VALIDATED` exige plusieurs partitions
  chronologiques positives. Les vues V2 exposent qualité de données, expériences,
  propositions, transitions et corrélations. La campagne hors ligne passe avec
  803 tests unitaires au total (778 dans la suite large et 25 dans le harnais
  GUI/stream Windows isolé), le replay/intégration passe,
  et `ruff check src tests` est vert. La pertinence financière, les parcours GUI
  longs et les hypothèses de fill restent à valider humainement ; AUTO et toute
  exécution broker LIVE demeurent désactivés.
- Première passe R10 implémentée, en attente de validation humaine groupée : une
  ouverture en Simulation exige désormais une preuve de prix immuable et fraîche,
  liée au produit, au compte pseudonymisé et à l'environnement exacts. Les bougies
  M1 clôturées sont persistées dans SQLite par périmètre strict puis rechargées de
  façon bornée au redémarrage. Le journal technique distingue évaluations,
  indisponibilités, échecs et rétablissements sans répéter indéfiniment le même état.
  L'audit R10-02 confirme les contrats versionnés et future-blind des quatre moteurs
  existants ; le profil scanner demeure explicitement non validé pour AUTO. Aucun
  ordre IG ni chemin d'exécution LIVE/AUTO n'a été ajouté. La campagne unitaire
  élargie passe avec 759 tests ; le teardown PyQt/Lightstreamer Windows du fichier
  `test_gui_v2_selected_market_stream.py` reste isolé de la campagne monolithique.
- Le moteur technique écrit désormais chaque évaluation de stratégie et chaque échec explicite
  dans le journal SQLite append-only existant, avec bougies closes, indicateurs, niveaux,
  décisions et provenance. Le compte IG est pseudonymisé dans la base. Une commande dédiée
  exporte un paquet de validation encore plus strict, sans identifiant de compte, PnL, ticket,
  ordre ni position, pour dépôt manuel dans Rooms. Cet ajout est purement observationnel : il
  ne modifie aucun signal et n'ouvre aucun chemin d'exécution IG.
  La régression complète associée passe avec 776 tests ; une session GUI déjà ouverte doit être
  relancée avant de produire ses premiers événements exportables.
- Le bandeau GUI V2 regroupe maintenant à gauche le choix DEMO/LIVE et une action unique de
  connexion : PLAY bleu avant connexion, STOP vert lorsque la session read-only est active.
  L'action STOP permet la déconnexion et le sélecteur d'environnement reste alors verrouillé.
  À droite, Equity IG, Solde, Disponible et PnL IG sont affichés dans quatre cartes à chiffres
  agrandis; seul le PnL attesté utilise le vert/rouge financier. Les rafraîchissements temps réel
  ne reconstruisent plus le menu des comptes, supprimant son scintillement. Les noms et types
  broker, y compris SPREAD BET/ACTIONS ou un type brut inconnu, rendent tout compte supplémentaire
  identifiable. Les captures Qt natives sont lisibles et la suite complète passe avec 693 tests.
- Dans la liste des produits, une analyse IA du marché de référence peut être affichée pour un
  produit uniquement si son EPIC exact possède un binding explicite vers cet EPIC de référence.
  La mention « référence » et la provenance du binding sont visibles ; les dates, périmètres et
  risques restent contrôlés. Aucun binding n'est deviné et ce raccordement de présentation ne
  modifie pas le périmètre du Scanner ou l'exécution. Les EPIC DEMO `IX.D.CAC.OPTCALL.IP` et
  `IX.D.CAC.OPTPUT.IP` vus le 2026-11-06 ne sont pas les EPIC LIVE `...2.IP` configurés : ils
  restent non liés tant qu'une preuve explicite n'est pas obtenue. Validation Windows à grouper.
- La liste affiche désormais l'exposition haussière/baissière lorsque le nom d'une Barrière
  se termine explicitement par « Barrière(s) Achat/Vente ». Cette indication est déduite du nom,
  sans modification du modèle produit ou du sens du ticket ; le contexte utilisait déjà les mêmes
  mots. Le sens d'exposition et celui d'un ordre restent distincts. La logique préexistante du
  ticket reliant certains `ProductDirection` au sens d'ordre a été supprimée : au changement de
  produit, le ticket Paper propose Achat indépendamment de l'exposition et laisse le choix manuel.
  Un rafraîchissement du même produit préserve ce choix. Aucune capacité d'exécution IG n'est
  déduite de ce comportement Paper ; les dérivés restent non qualifiés pour exécution.
- Recherche IG ciblée manuelle depuis le filtre : une requête de recherche en lecture seule,
  aucun appel de détails par produit, ajout dédupliqué en mémoire pour la session seulement et
  refus du résultat si la connexion, le compte ou la génération du flux a changé. Les résultats
  temporaires sont retirés lors de l'invalidation de connexion ; aucun cache n'est réécrit. Cette
  recherche vise à investiguer les dérivés DEMO, sans prouver leur disponibilité ni leur capacité
  d'exécution. Validation humaine DEMO du 2026-11-06 : la recherche « France 40 » a fait passer
  la liste de 565 à 567 produits et montré deux produits nommés Barrières Achat/Vente. Leur statut
  et leur capacité de négociation DEMO n'ont pas été vérifiés par cette seule capture.
- La découverte DEMO en cache du 2026-11-06 contient 565 produits issus des catégories : 551
  CFD/actions, 14 inconnus et aucun dérivé reconnu. Trois ETF/ETP `SHARES` étaient classés à tort
  comme options à cause de leur nom ; la classification privilégie désormais le type IG exact,
  y compris à la lecture des anciens rapports sans les réécrire. Le cache LIVE contient toujours
  58 barrières et 599 options. Ces données ne prouvent pas l'indisponibilité des dérivés en DEMO :
  les chemins de découverte et les droits du compte peuvent différer.
- Recherche web OpenAI consultative manuelle : action Tools distincte, produit sélectionné,
  résultat en français avec liens HTTPS cités ; aucune transmission de compte ou d'ordre. Recherche
  et citations absentes ou réponse incomplète rendent le résultat indisponible. Les sources web
  sont reprises comme une synthèse secondaire, non vérifiée indépendamment, dans un
  `MarketContextSnapshot` consultatif pour le produit et le ruban ; aucun ordre n'est créé.
  Un test réel `gpt-6-luna` a produit une synthèse et six sources ; un premier essai
  avait retourné une réponse incomplète. L'utilisateur a confirmé sous Windows l'affichage de
  la recherche et du ruban AI sur France 40.
- Correction de la recherche web : un essai France 40 a reproduit `max_output_tokens`, avec
  réponse incomplète. Plafond porté à 6 000 tokens, raisonnement réduit pour GPT-6 et diagnostics
  distincts sans secrets ; test réel dans le worker Qt réussi avec sources affichées. La cause
  exacte de l'échec signalé par l'utilisateur n'était pas journalisée et reste donc non prouvée.
- Le résultat de la recherche déclenche une seconde analyse OpenAI explicitement annoncée dans
  la fenêtre ; le snapshot source expire après dix minutes et son périmètre est le produit choisi.
  En cas d'échec de l'analyse, une erreur est affichée et la recherche demeure consultable.
  Test réel Qt/OpenAI et affichage Windows validés. Cela n'établit pas
  que les actualités, leurs citations, leur interprétation ou le sentiment sont exacts.
- R08 est active hors ligne : gate AUTO default-deny, métriques replay, flux future-blind,
  orchestration signal-only et planification train/validation/test/walk-forward implémentés, sans
  activation ni liaison à l'exécution. Les capacités
  Barrières/Options/working orders, AUTO et exécution broker LIVE restent explicitement non
  supportés ; la connexion LIVE read-only n'accorde aucune capacité de mutation.
- R05-AI3 est validé humainement depuis le 2026-11-05 : le contexte consultatif Fed/BCE a été
  accepté avec `openai-responses:gpt-6-luna` et affiché séparément en état `unknown`, sans ticket ni
  ordre. Le contrat borne les citations aux IDs de sources exacts et expose un diagnostic sûr
  `AI_*` en cas de dégradation.
- R05-AI4 ajoute un consentement séparé, explicite et non persisté pour un rafraîchissement OpenAI
  toutes les 15 minutes après probe réussi. Le premier appel réel attend un intervalle complet ; un
  cycle sans preuve officielle ou pendant un appel actif est ignoré. Seuls le contexte normalisé et
  l'epic courant sont transmis. Compte, positions, ticket et ordre restent exclus.
- Les preuves news et la santé Fed/BCE expirent désormais à partir de leur collecte effective ; une
  reconstruction due au calendrier ne prolonge plus artificiellement une ancienne collecte. Les
  preuves futures/expirées sont exclues de l'appel IA, qui est ignoré sans preuve news active ;
  le contexte macro est recalculé au moment de la demande. Aucun nouvel appel réseau ni règle de
  durée de pertinence des titres n'a été ajouté. Au début d'un refresh Fed/BCE, le ruban recalcule
  aussi l'état des anciennes collectes avant toute attente réseau ; validation Windows groupée à
  effectuer.
- Les projections produit et le Scanner réévaluent les signaux macro périmés avant calcul. Une
  analyse IA future, expirée ou relative à un autre produit reste grise ; le ruban expire désormais
  localement le résultat et indique sa portée, sans déclencher d'appel OpenAI. Les bornes des
  catalyseurs expirés sont également exclusives. Tests hors ligne verts, validation GUI groupée à
  effectuer après redémarrage.
- R05-CTX2 projette désormais les événements macro normalisés explicitement `HIGH` en risque
  événementiel rouge dans des fenêtres pré/post obligatoirement fournies, avec lignée et droits
  conservés. Le fournisseur Trading Economics a été choisi et son adaptateur strict est validé
  hors ligne. Son onglet Settings, son probe/refresh non bloquant et sa composition avec les news
  sont implémentés ; `TRADING_ECONOMICS_API_KEY` est absente, donc le test réseau humain reste à
  faire. L'utilisateur a différé cette validation jusqu'à un éventuel abonnement.
- Le catalogue d'indicateurs R05 couvre désormais SMA, EMA, RSI, ATR, MACD, Bollinger,
  momentum/ROC, niveaux récents, volatilité réalisée et ratio de volume fourni. Les sorties
  multi-valeurs, paramètres, warmup/invalidité et provenance sont explicites.
- La Watchlist GUI V2 projette les EMA du signal sur le prix et propose un unique sous-graphe
  synchronisé `Aucun/RSI/ATR/MACD`, calculé uniquement sur la suite continue de bougies clôturées.
  MACD n'apparaît que si le signal atteste explicitement ses trois périodes ; aucune valeur par
  défaut n'est inventée. Le premier affichage privilégie un signal READY directionnel, le choix
  reste synchronisé avec la table technique et est mémorisé par marché et stratégie pendant la
  session, y compris lorsque le signal est réémis à la bougie suivante. Ce choix ne modifie ni
  signal, ni recommandation, ni ordre.
- L'onglet `Macro / IA > Analyses IA` sépare les extraits utilisés et le résultat dans deux zones
  verticales redimensionnables, sans changer le consentement explicite ni les données transmises.
- `TREND_FOLLOW`, `BREAKOUT` et `PULLBACK` sont implémentées comme moteurs techniques
  configurables sans défaut runtime : BUY/SELL/FLAT, niveaux ATR, exclusions, configuration
  complète et replay future-blind sont audités. `EVENT_DRIVEN` exige désormais événement HIGH à
  droits connus, contexte directionnel lié et réaction prix post-événement ; sinon elle reste FLAT.
- Un onglet `Scanner` provisoire analyse manuellement les trois stratégies techniques sur le
  préfixe de bougies clôturées, en excluant toujours la dernière bougie du graphique. Il affiche
  side/état/raisons/niveaux/validité, sans score partiel ni action de ticket/ordre. Validation
  visuelle Windows et acceptation des paramètres preview restent attendues. Depuis la décision
  humaine du 2026-11-05, le runtime GUI est temporairement `session-only` : aucun snapshot REST ni
  cache de bougies persistant n'est lu, et aucun rattrapage historique n'est tenté. Le flux souscrit
  toujours M1, conserve les observations de la session en mémoire pour BID/MID/ASK et reconstruit
  M5/M15/M30/H1 localement. Les révisions d'une même minute remplacent la version précédente ; un
  ancien intervalle incomplet est exclu. L'absence ou l'insuffisance de bougies reste explicitement
  `WARMING_UP`/dégradée sans bloquer le Paper indépendant. Le contexte macro/sentiment et l'IA
  restent consultatifs et ne remplacent pas les indicateurs déterministes.
- La découverte Barrières/Options projette maintenant, pour chaque ligne, un contexte agrégé
  directionnel (`index`/`gold`/régime), événementiel et IA applicable. L'état est relatif au sens
  du produit, traçable dans une infobulle et explicitement `INCONNU` si les entrées manquent. Ce
  libellé n'est ni une probabilité, ni un score de setup, ni une recommandation et n'ouvre aucun
  chemin ticket/ordre. Le même drapeau est affiché séparément sur les lignes du Scanner de
  l'instrument courant. Le score Scanner pondéré PRD reste à intégrer séparément.
  Le barème contexte validé le 2026-11-05 est : `CATALYSEUR=100` (vert foncé), `ALIGNÉ=75`
  (vert clair), `PRUDENCE=50` (jaune), `DÉFAVORABLE=0` (rouge), `INCONNU=indisponible`
  (gris). `CATALYSEUR` requiert un signal `EVENT_DRIVEN` qualifié, frais, concordant et confirmé
  par le prix ; le runtime ne le fabrique pas tant que ces preuves ne sont pas disponibles.
  La même échelle ordinale et la même palette sont désormais le contrat commun des six composantes
  Scanner. Les évaluateurs déterministes technique, R/R, coûts, qualité des données et risque
  marché sont codés selon les seuils validés, avec vetos et provenance. Le Scanner affiche les
  composantes actuellement calculables par stratégie et laisse le score total `INDISPONIBLE` tant
  que le risque marché complet ou les coûts manquent. Settings expose désormais quatre frais
  estimés globaux, par unité et par côté (`CFD/DFB`, `Barrière`, `Option`, `Inconnu`). Au premier
  affichage, un profil indicatif IG France daté du 2026-11-05 propose `0/0,1/0,1/vide` : zéro pour
  les CFD/DFB hors actions dont le spread est traité séparément, puis 0,1 unité de devise par côté
  pour Barrières et Options. Les champs restent modifiables/effaçables et un bouton restaure ce
  profil. Les CFD actions restent indisponibles car leurs commissions en pourcentage/minimum ne
  rentrent pas dans le modèle forfaitaire. Le composant coûts utilise le spread de
  session plus deux côtés de frais uniquement lorsque le produit coté et la source des niveaux
  techniques ont le même epic. Une barrière/option analysée via son sous-jacent reste donc grise
  plutôt que de comparer deux échelles de prix incompatibles. Le risque marché du Scanner consomme
  désormais le proxy événementiel normalisé du ruban : `HIGH=0` avec veto, `MEDIUM=50`, `LOW=75`
  et `UNKNOWN=indisponible`. Il reste indépendant du contexte directionnel : un catalyseur positif
  ne devient pas silencieusement un marché sans risque. Le niveau 100 n'est pas produit sans preuve
  dédiée de faible risque. Settings expose également les six poids globaux PRD
  (`30/15/20/15/10/10`) et les seuils globaux `Candidate=75`, `Watch=60`, `Reject<60`. Ils sont
  persistés et réellement consommés par le Scanner ; une composante inconnue conserve `NO_TRADE`,
  même si son poids est nul. Un score total reste indisponible si le risque ou les coûts sont
  inconnus.
- Un orchestrateur Scanner multi-marchés, sans dépendance Qt ni broker, accepte désormais plusieurs
  produits/séries/contextes, évalue chaque marché indépendamment, conserve tous les résultats par
  stratégie et produit un classement déterministe global. Un marché périmé ou invalide devient un
  échec local explicite sans masquer les marchés valides. Ce cœur n'est pas encore branché à la
  table GUI provisoire, conformément au report de la refonte visuelle.
- Le registre runtime n'est plus figé : chaque entrée du Scanner multi-marchés peut recevoir un
  profil de stratégies versionné, activer un sous-ensemble de `TREND_FOLLOW`, `BREAKOUT` et
  `PULLBACK`, et injecter leurs configurations déterministes complètes. Le profil par défaut
  reproduit les paramètres preview actuels et reste explicitement non validé pour AUTO.
- Les paramètres de ce profil peuvent maintenant être résolus, feuille par feuille, selon
  `global -> compte -> stratégie -> marché`. La source finale de chaque valeur est inspectable et
  une combinaison invalide est refusée atomiquement. Les patches sont maintenant persistés sans
  secret avec des valeurs typées et les clés validées : ID de compte IG, `StrategyId` et
  sous-jacent canonique. Leur rechargement et leur préservation lors d'un passage par Settings
  sont couverts. Le pont vers `InstrumentMappingRegistry` utilise exclusivement son
  `underlying_id` explicite et refuse un produit non mappé ; la GUI d'édition et l'alimentation du
  registre runtime restent à brancher.
- Le vocabulaire initial des sous-jacents Scanner est fermé et typé : `US_TECH_100`, `FRANCE_40`,
  `GERMANY_40`, `SPOT_GOLD`, `US_CRUDE`. Un alias, nom d'affichage ou EPIC ne peut pas être traité
  comme un sous-jacent canonique ; un mapping inconnu échoue explicitement.
- Le modèle de filiation produit suit désormais la navigation IG validée par l'utilisateur : un
  catalogue paresseux charge une seule page à la fois, conserve le fil d'Ariane exact des node IDs
  IG et ne parcourt pas tout l'arbre au démarrage. Sur le profil DEMO validé le 2026-11-05, les deux
  variantes de `marketnavigation` renvoient toutefois 404 ; le chemin réellement disponible est
  `/categories` puis `/categories/{code}/instruments`. Son schéma `{code, nonTradeable}` est
  désormais supporté et un second catalogue paresseux valide catégorie, `underlyingName` et EPIC
  de référence exacts. Les cinq références attendues ont été observées TRADEABLE en lecture seule.
  Aucun lien public dérivé→sous-jacent n'a été exposé : l'EPIC du produit reste donc distinct et
  son rattachement doit être explicite. Le runtime graphique ne classe plus les produits par nom
  et ne lance plus de recherche de marché pour deviner ce lien : il privilégie une clé d'override
  égale à l'EPIC exact du produit, puis reste sur l'EPIC sélectionné si le mapping manque. Les
  Barrières Achat/Vente US Tech, France 40, Allemagne 40 et Pétrole US observées disposent désormais
  d'un mapping exact vers leur référence validée ; les anciennes clés de configuration par nom
  restent seulement lisibles pour compatibilité. Un chemin absent ou ambigu échoue sans heuristique.
- Le batch Scanner multi-marchés accepte désormais, par marché, un profil résolu distinct pour
  chacune des stratégies techniques. Il évalue les profils sur les mêmes bougies clôturées,
  conserve leur provenance feuille par feuille, fusionne tous les signaux avant de reconstruire le
  consensus et refuse les sélections vides, dupliquées ou `EVENT_DRIVEN` dans ce moteur technique.
- Une frontière de préparation sans Qt joint maintenant un produit à sa série de session uniquement
  via un binding exact `EPIC produit -> sous-jacent canonique -> EPIC de référence`, avec provenance
  obligatoire. Elle projette le contexte, résout les profils compte/stratégie/marché puis construit
  l'entrée du Scanner multi-marchés. Un produit non mappé, une série d'un autre produit ou un EPIC
  de référence divergent sont refusés ; aucun nom ou motif d'EPIC n'est interprété. Cette frontière
  ne lance ni abonnement, ni analyse périodique, ni ticket, ni ordre.
- Un registre multi-marchés de bougies de session route également chaque update M1 vers tous les
  produits explicitement liés au même EPIC de référence. Il réutilise l'agrégation conservative
  M1→M5/M15/M30/H1, applique les révisions par timestamp et isole environnement, compte et EPIC.
  Une référence hors de l'univers explicite échoue ; les cinq références initiales approuvées
  peuvent s'accumuler avant qu'un produit leur soit lié. Ce service reste en mémoire uniquement :
  aucun historique REST ni cache persistant n'est lu ou écrit.
- L'adaptateur Lightstreamer sait maintenant regrouper plusieurs EPIC de référence dans une seule
  souscription graphique M1. Les doublons sont retirés, une souscription identique n'est pas
  recréée et chaque update est rattaché à l'item `CHART` exact ; une identité inattendue est rejetée
  avant d'atteindre les séries. Le runtime Qt branche désormais les cinq références initiales et
  ajoute en tête la source exacte du produit sélectionné si elle diffère, avec un plafond de six.
  Les flux de fond alimentent seulement les séries Scanner de session ; le graphique continue de
  rendre exclusivement la source sélectionnée.
  Le 2026-11-05, l'utilisateur a validé le fonctionnement DEMO et les journaux ont confirmé une
  session LIVE en lecture seule recevant les cinq références. Une reconnexion LIVE six secondes
  après fermeture a ensuite reçu de nouveaux tokens au login mais IG a rejeté le `GET /accounts`
  avec `client-token-invalid`; aucun retry automatique d'authentification n'a été ajouté.
  Une reconnexion LIVE ultérieure a authentifié le compte mais IG a refusé la souscription groupée
  avec `Insufficient permissions`. Le runtime effectue désormais un unique repli sur le graphique
  sélectionné : ses bougies peuvent continuer, tandis que le Scanner multi-marchés est signalé
  dégradé sans boucle de retry ni exploration d'autres marchés. Le 2026-11-06, l'utilisateur a
  relancé la connexion LIVE et les journaux ont confirmé la réception continue des bougies M1 de
  la source sélectionnée après ce repli ; aucun ordre n'a été tenté.
- Le repli d'un groupe CHART est limité à une erreur de permissions de ce groupe : une erreur PRICE
  ou une erreur d'un groupe de taille différente ne réinitialise plus les flux Scanner. Cette
  correction est couverte hors ligne et ne modifie pas la session DEMO actuellement ouverte.
- Le 2026-11-10, la GUI V2 a reproduit en LIVE Barrières/Options le refus
  `CHART:5-markets:1MINUTE: -1 Insufficient permissions` alors que REST, Lightstreamer et le flux
  `ACCOUNT` étaient actifs. Ce n'est donc pas une panne de connexion générale. La GUI V2 retente
  désormais une seule fois chaque référence CHART dans une souscription isolée : un refus propre à
  un marché le marque indisponible sans couper les autres cotations ni les données de compte. Une
  erreur PRICE demeure bloquante et aucun flux de référence n'est inventé. Ce repli est en lecture
  seule et n'ajoute aucun chemin d'ordre.
  La validation humaine qui a suivi confirme le résultat par marché : US Tech 100
  (`IX.D.NASDAQ.IFD.IP`) et Allemagne 40 (`IX.D.DAX.IFMM.IP`) reçoivent leurs bougies M1 ; France 40
  (`IX.D.CAC.IMF.IP`), Or Spot (`CS.D.CFEGOLD.CEF.IP`) et Pétrole US (`CC.D.CL.UEF.IP`) sont chacun
  refusés par IG avec `Insufficient permissions`. Les données ACCOUNT et les cotations PRICE
  autorisées continuent parallèlement. Ces trois absences ne doivent pas être remplacées par des
  bougies d'un instrument différent sans binding et provenance explicites.
  La validation a également révélé deux défauts de présentation corrigés : les références CHART
  autorisées n'existent pas nécessairement comme produits dans le catalogue LIVE Barrières, donc
  leur dernier Bid/Offer et leur variation sont maintenant projetés directement dans le Scanner
  avec provenance `LIVE_REFERENCE_CHART_QUOTE`. Si IG omet les champs de variation mais fournit
  `DAY_OPEN_MID`, ceux-ci sont calculés à partir du MID courant et de cette ouverture attestée.
  Enfin, toute connexion ou bascule de compte purge les bougies de la page Valeurs suivies : une
  série DEMO antérieure ne peut plus rester affichée sous une étiquette LIVE.
  Une seconde régression observée visuellement est aussi corrigée : la reconstruction du Scanner
  déclenchée par une cotation Catalogue sans rapport ne remet plus à `N/A` le Bid/Offer et la
  variation d'une référence CHART absente du catalogue Barrières. La dernière preuve
  `LIVE_REFERENCE_CHART_QUOTE` reste conservée jusqu'à une nouvelle cotation ou un changement de
  génération/session.
- Le 2026-11-10, la liste « Valeurs suivies » a été découplée des cinq références fixes du Scanner.
  Chaque environnement et compte IG possède désormais sa propre séquence persistée d'EPIC exacts,
  vide au premier usage. L'opérateur ajoute uniquement un produit présent dans le catalogue courant
  et peut le retirer depuis la watchlist ; aucun nom ni EPIC DEMO n'est traduit vers LIVE. Les
  produits suivis sont prioritaires dans le budget PRICE et leurs ticks construisent des bougies M1
  locales isolées par environnement/compte/produit. Ces bougies restent des données d'affichage du
  produit exact et ne sont jamais promues en bougies de référence du Scanner. Un binding explicite
  demeure obligatoire pour projeter une analyse existante ou préparer une simulation, et aucun
  chemin d'ordre IG n'a été ajouté.
- La validation LIVE France 40 du 2026-11-06 a ensuite montré une limite distincte : après le repli
  mono-graphique, IG refuse encore `CHART:IX.D.CAC.IMF.IP:1MINUTE` tout en continuant les cotations
  `PRICE` de la Barrière sélectionnée. Le runtime bascule désormais dans ce cas sur des bougies M1
  de session construites depuis ces cotations directes et affiche un état dégradé. Leur EPIC reste
  celui du produit : elles alimentent le graphique mais ne sont jamais présentées au Scanner comme
  bougies vérifiées du sous-jacent. Après redémarrage, l'utilisateur confirme l'affichage d'une
  bougie et plusieurs bougies successives. Le calcul MID du repli utilise maintenant les extrêmes
  des cotations observées plutôt que des extrêmes BID/ASK non simultanés ; les cotations arrivées
  hors ordre sont ignorées et l'horodatage PRICE IG est lu. Cette correction est testée hors ligne,
  et une session Windows démarrée après correction a reçu des cotations de la Barrière pendant
  environ dix minutes. Cela ne prouve ni l'exhaustivité des ticks ni l'exactitude OHLC face à une
  référence indépendante.
  L'accumulation des cotations de repli est isolée par environnement, compte et produit pour éviter
  de réutiliser une minute d'un autre compte après bascule ; correction vérifiée hors ligne.
  Le flux PRICE de la référence n'avait pas pu être diagnostiqué : la limite de 20 abonnements
  pouvait l'exclure derrière les produits visibles. Un essai de priorité a provoqué un refus
  `PRICE: 21 Invalid group` de la souscription groupée ; il a été annulé. La cause exacte du refus
  et l'accès PRICE de la référence restent à isoler. Après refus du CHART sélectionné, un essai
  PRICE à un seul item, séparé du flux produit, est désormais journalisé sans alimenter le Scanner ;
  il est testé hors ligne. Une session LIVE démarrée par l'utilisateur a reçu `21 Invalid group`
  pour cet essai isolé tandis que les cotations de la Barrière continuaient. La cause exacte et
  l'éventuelle disponibilité d'un autre type de flux ne sont pas établies. Un diagnostic isolé
  `MARKET` a aussi été essayé isolément après redémarrage : IG répond `21 Invalid group`. La
  documentation IG annonce son retrait le 2026-05-08 ; l'essai automatique a été désactivé.
  Le flux `PRICE` de référence demeure non résolu et le Scanner reste dégradé.
  Les références avaient été observées sur un compte CFD DEMO, tandis que le refus concernait le
  compte LIVE Barrières/Options : un écart de droits ou de compte est une hypothèse, pas une cause
  démontrée.
- Validation du 2026-11-06 : le compte CFD DEMO reçoit bien des mises à jour CHART pour
  `IX.D.CAC.IMF.IP`, contrairement à l'essai LIVE Barrières/Options. Ce CFD exact est désormais
  lié à lui-même pour le Scanner ; une capture Windows montre 26 bougies clôturées et trois lignes
  techniques. Contexte, risque et coûts restent inconnus, le score total indisponible. La grande
  mèche à 14:30 apparaît aussi dans les données CHART IG ; son exactitude n'est pas vérifiée. Une
  infobulle précise que le score qualité ne vérifie ni les prix indépendamment ni les valeurs
  aberrantes. Aucun droit ou flux LIVE n'a été modifié.
- Le 2026-11-06, l'utilisateur a signalé des variations douteuses sur des options pétrole. Le
  snapshot local contient déjà les mêmes valeurs `netChange` et `percentageChange` dans les
  champs bruts IG de plusieurs CALL/PUT différents ; la table les retranscrit. Leur signification
  produit/sous-jacent n'est pas établie : ne pas les qualifier de variation propre à l'option sans
  preuve supplémentaire. La table, le détail et l'en-tête du graphique quand sa source est l'option
  affichent désormais cette variation comme indisponible tant qu'elle n'est pas qualifiée ; les
  données brutes restent conservées et un graphique de sous-jacent distinct reste inchangé. Les lignes
  non actualisées peuvent en outre provenir du snapshot conservé.
- Les bindings exacts sont désormais persistés sans secret dans la configuration avec EPIC produit,
  sous-jacent canonique fermé, EPIC de référence et provenance. Les paires Barrières US Tech,
  France 40, Allemagne 40 et Pétrole US constituent les défauts de filiation explicites ; un
  binding ajouté est conservé par Settings. Cette filiation ne garantit pas que le compte IG
  possède l'autorisation `CHART` correspondante. Les deux paires Or indistinguables restent
  volontairement non liées. Une
  valeur canonique inconnue ou un produit dupliqué invalide la configuration au lieu d'être
  normalisé par son nom.
- Le rafraîchissement manuel du Scanner utilise désormais le véritable orchestrateur multi-marchés.
  Il assemble uniquement les produits découverts possédant un binding exact avec leurs bougies de
  session, contexte, profils hérités, spread disponible, frais configurés, poids et seuils. Les
  produits absents, en warmup ou périmés sont isolés ; un produit non lié reste utilisable en Paper
  mais ne reçoit aucun contexte Scanner inventé. L'interface provisoire continue d'afficher le
  détail du produit sélectionné ; la liste classée multi-marchés sera traitée avec la refonte GUI.
  Le 2026-11-06, l'utilisateur a validé sous Windows l'analyse LIVE de 44 bougies M1 sur la
  Barrière Achat US Tech : trois stratégies affichées, dont `trend_follow` BUY, avec contexte,
  risque et coûts explicitement inconnus plutôt que complétés artificiellement.
- La connexion ne demande plus à IG de basculer vers le compte déjà déclaré courant par la réponse
  d'authentification. Cette requête redondante provoquait en DEMO un HTTP 412
  `accountId-must-be-different`; une sélection réellement différente conserve la bascule et son
  contrôle strict de confirmation.
- Les changements de compte et de connexion invalident les anciennes cotations, l'évaluation Paper,
  le graphique et le résultat Scanner ; les messages d'une ancienne génération de flux sont
  ignorés. Si la bascule échoue, l'application se déconnecte et ne mémorise pas le compte demandé
  comme confirmé. Tests hors ligne réussis ; la session DEMO déjà ouverte n'a pas été interrompue.
  La fenêtre refuse aussi un identifiant retourné différent de celui demandé ; l'adaptateur actuel
  reconstruit toutefois cet identifiant après succès HTTP, ce contrôle n'est donc pas une preuve
  indépendante fournie par IG.
- Les nouveaux journaux de souscription masquent l'identifiant complet du compte dans les noms
  d'items ; les anciens journaux ne sont pas modifiés. Après filtrage de la liste des produits,
  la dernière cotation de session reste affichée sans rafraîchir son horodatage Paper ; une
  infobulle distingue valeur de session et snapshot sans garantir leur fraîcheur.
- Une cotation IG explicitement signalée différée ne peut plus valider un ticket Paper, déclencher
  ou clôturer manuellement une position Paper, fournir son mark ou le spread du Scanner. Les
  tests synthétiques couvrent également le retour à une cotation non différée. Un marqueur absent
  ou non reconnu reste inconnu et ne constitue pas une preuve de fraîcheur.
- Le spread Scanner et le mark/la clôture manuelle Paper exigent désormais une cotation de session
  reçue depuis au plus 30 secondes ; une date future est refusée. La restauration d'une ancienne
  cotation ou une déconnexion/bascule invalide le prix utilisable sans fermer de position. La vue
  Paper se recalcule à son ouverture, à réception de cotations et, tant que l'onglet reste ouvert,
  lorsque le prix ou P&L change de fraîcheur. La position et la saisie de stop sont conservées ;
  l'action de clôture revérifie l'âge du prix. L'utilisateur a confirmé sous Windows qu'une position Paper sauvegardée est
  restaurée après redémarrage et reprend ses mises à jour. Le délai de péremption, le filtrage et
  les cas de bascule restent à valider séparément en réel ou par leurs tests hors ligne existants.
  L'utilisateur confirme aussi la reprise des mises à jour Paper après déconnexion/reconnexion ;
  l'état du mark durant la coupure n'a pas été explicitement rapporté.
- Une directive d'analyse hors broker joint désormais un signal, son score Scanner, son consensus
  et, si la politique l'exige, une analyse IA alignée, fraîche, bien cadrée et suffisamment
  confiante. Tout désaccord, risque bloqué, expiration ou veto donne `NO_TRADE`. Même `READY`, cette
  directive ne contient ni compte, ni quantité, ni ticket, ni `OrderIntent`. Un service séparé
  peut maintenant la convertir en brouillon Paper avec compte, cotation et quantité explicites,
  uniquement si identité, expiration et zone d'entrée concordent. Il produit le `TicketDraft` et
  le `RiskRequest` associé, sans évaluer le risque, réserver l'exposition, ouvrir une position ou
  appeler IG. Une frontière supplémentaire peut maintenant soumettre ce brouillon à
  `RiskEngine.evaluate` et conserver la décision ainsi que l'origine des limites. Même
  `APPROVED`, cette revue ne réserve ni n'autorise rien et exige encore une action opérateur
  explicite. Une frontière locale distincte implémente maintenant cette action : confirmation
  obligatoire, expiration revérifiée, nouvelle décision/réservation atomique sur le snapshot
  courant, puis seulement autorisation et soumission au `PaperBroker`. L'appel est idempotent et
  n'est déclenché automatiquement par aucun runtime ; aucun adaptateur IG n'est accessible.

## Prochaine étape recommandée
- Résoudre la paire Barrière Or canonique avec une preuve IG plus forte ou un choix opérateur ; ne
  pas déduire ce lien des noms dupliqués. La future liste classée et la refonte visuelle restent
  regroupées dans le chantier GUI dédié. Aucun choix AUTO ne doit être déduit des valeurs preview
  ou activé par défaut.

## Modules principaux
- Contrats d'adaptateurs et mappings, modèles/services de risque, analyse/scanner, PaperBroker/pending/trade manager et journal, SQLite explicite, analytics P&L, adaptateurs IG REST/streaming, services de données de marché et UI PyQt5.

## Commandes utiles
```bash
python scripts/codex/generate_repo_map.py --write --root .
python scripts/codex/verify_codex_pack.py
pytest -q
```

## Tests disponibles
- Tests pytest hors ligne après le passage temporaire aux bougies de session M1 sans historique
  REST/cache, l'agrégation locale des timeframes et le warmup explicite du Scanner ; dernière bougie
  exclue, aucun score partiel ni ordre. Runtime Trading Economics différé, OpenAI consultatif manuel
  ou périodique sur consentement de session,
  gate AUTO default-deny, replay, PaperBroker/pending/trade manager, contexte,
  stockage/récupération, journal/P&L, workspace, comptes/risque et données inclus.

## Dette connue
- Ruff repository-wide et format-check restent rouges sur des fichiers préexistants/générés hors périmètre R01 ; `ruff check src tests` passe.

## Risques ouverts
- Connexion LIVE read-only ajoutée à la GUI V2 mais restant à valider manuellement avec le profil
  utilisateur ; bougies et cotation directe Barrière ont été validées séparément.
  R07 a validé une seule séquence CFD DEMO bornée, non réutilisable comme autorisation générale.
  Barrières/Options/working orders, AUTO et exécution broker LIVE restent non supportés. Fuseaux IANA non-UTC
  indisponibles dans ce Python Windows sans `tzdata` ; aucun fallback temporel silencieux.
- Le runtime GUI ne consomme plus le quota historique IG. Après chaque redémarrage, les indicateurs
  techniques doivent se réchauffer depuis le flux M1 de la nouvelle session ; M5/H1 nécessitent
  mécaniquement beaucoup plus de temps que M1. Une coupure laisse un trou explicite et aucune donnée
  n'est reconstruite. Un fournisseur historique fiable reste une amélioration future, non bloquante
  pour le Paper manuel.

## Notes d'environnement
- Venv : `E:\PLDesign\IG_trading\.venv`
- OS : Windows
- Dépendances natives : aucune nouvelle dépendance ajoutée
- Matériel externe nécessaire : aucun pour la baseline hors ligne

## Reprise documentaire — 2026-10-22

- Dépôt inspecté : C:\Projects\TradingIG ; branche chore/sr41-upgrade ; HEAD 512c16d59337d2b92bb475daecb96cc902eb00c0 ; consolidation PRD locale préexistante préservée.
- [PRD V1.2 reconstitué](prd/PRD.md) depuis la V1.1 locale, avec autorisation utilisateur. Le pack V1.2 original de la conversation n'a pas été récupéré.
- [Mémoire de consolidation](codex/tasks/2026-10-22_prd-consolidation/task_plan.md) et [vérifications](codex/tasks/2026-10-22_prd-consolidation/verification.md).
- Code existant observé : package src/trading_ig_assistant, fenêtre PyQt, services de bougies et adaptateurs IG. Les méthodes d'ordre conservent LiveTradingDisabledError. R00–R03 ont fiabilisé données, contrats et risque ; R04 remplace les placeholders journal/persistance/analytics sans initialisation automatique de base ; R05 fournit le cœur d'analyse hors ligne sans chemin broker.
- Aucun statut DONE historique n'est déduit de l'existence des classes. Les anciens champs « à compléter » ci-dessus restent non évalués.
- SR 4.1 installé depuis la source officielle v4.1.0 (`596a681742e664dc9fdbbdc26783d62bba3f77f0`) après prévisualisation et validation humaine ; post-check vert et seconde prévisualisation idempotente.
- D-013 : héritage validé `global -> compte -> stratégie -> marché` ; l'origine de chaque valeur résolue reste inspectable.
- RepoMap régénérée après les ajouts structurels R02–R05 ; les cartes restent des aides, pas une preuve d'exécution.
- R05-AI1 fournit un contrat `MarketContextSnapshot` versionné et un fournisseur IA interchangeable : sortie exacte validée, sources actives citées, identité modèle/prompt, timestamps, validité et confiance. Une absence ou erreur reste `UNAVAILABLE/UNKNOWN`. Aucun fournisseur macro/news/LLM réel n'est configuré et aucune formule de stratégie métier n'est inventée ; le registre extensible, le consensus, les états et le scoring sont prêts pour ces implémentations explicites.
- R05-CTX1 ajoute `MacroEvent`, `NewsItem` et `MarketContextFlag`, les protocoles news/calendrier et une conversion contrôlée vers `ContextSignal`. Les sources futures, dupliquées ou absentes sont refusées ; des droits inconnus donnent un signal gris sans score ni confiance. Les fixtures sont synthétiques et aucun fournisseur réel n'est encore choisi.
- R05-SRC1 connecte en lecture seule les RSS officiels de politique monétaire de la Fed et de presse BCE. Les réponses et liens sont limités à des hôtes HTTPS autorisés, les tailles/délais sont bornés et les pannes deviennent `UNAVAILABLE`. Le smoke réel du 2026-11-04 a collecté 15 métadonnées par source. Le BLS est exclu car son endpoint a refusé l'automatisation ; aucun contournement n'a été tenté.
- R05-SRC2 lance ces collectes dans un worker `QThread`, au démarrage, toutes les 15 minutes et via
  une action Outils. Le ruban affiche uniquement leur santé agrégée ; le score et la confiance
  restent absents et les agrégats régime/indices/or/événements restent `unknown`.
- R05-AI2 ajoute un adaptateur OpenAI Responses optionnel : endpoint HTTPS officiel épinglé,
  secret injecté/redacté, modèle obligatoire sans valeur par défaut, stockage désactivé, taille et
  délai bornés, sortie JSON Schema stricte et refus/erreurs dégradés. Il n'est ni configuré ni
  appelé par le runtime ; un probe séparé exige modèle, plafond de sortie, clé d'environnement et
  accusé explicite. Le premier appel réel reste un gate humain coût/confidentialité.
- Le même probe est maintenant accessible dans Settings > OpenAI via un worker `QThread`. La GUI
  n'affiche que la présence de la clé, exige un modèle et un consentement explicites, et n'envoie
  qu'un contexte synthétique. Cette visibilité n'active ni le scanner, ni un outil web, ni IG.
- R05-AI3 projette au plus 20 titres officiels autorisés en `ai_evidence` grises, sans score ni
  confiance déterministe. Après un probe réussi dans la même session, une action Outils explicite
  lance l'analyse dans un second worker et affiche biais/risque/confiance/sources/expiration dans un
  chip IA séparé. R05-AI4 peut désormais relancer ce même worker toutes les 15 minutes, uniquement
  après un second consentement de session non persisté. Aucune recherche web, ticket ou chemin
  broker n'est ajouté.
- R06 simule coûts, spread, slippage, gap/KO et confirmations selon des hypothèses déclarées ; ces résultats ne prouvent pas le comportement IG. `PaperBroker` n'importe ni n'appelle l'adaptateur IG et les protections `LiveTradingDisabledError` restent couvertes.
- R08-2 agrège les positions Paper closes avec P&L net enregistré, risque initial, métriques R et drawdown ; l'enveloppe temporelle explicite bloque le look-ahead. Les fixtures synthétiques ne prouvent ni rentabilité, ni réalisme broker, ni aptitude AUTO.
- R08-3 convertit une série déjà chargée en dataset versionné puis expose les préfixes clos dans
  l'ordre ; une borne UTC explicite exclut la bougie courante/non close. Aucun signal ni trade n'est
  produit par ce flux générique.
- R08-4 évalue une stratégie injectée sur chaque préfixe et conserve la preuve source → signal ;
  identités, version, instrument, warmup et chronologie sont contrôlés. Aucune stratégie concrète,
  notation, intention ou exécution n'est ajoutée.
- R08-5 produit une empreinte SHA-256 canonique du dataset et des plans explicites
  train/validation/test ou walk-forward glissant ; aucun ratio implicite, accès aux partitions,
  optimisation ou résultat de performance n'est produit.
- La session GUI Paper reste en mémoire par défaut. Une action visible peut écrire un checkpoint complet dans SQLite v2 et une autre restaurer le dernier checkpoint ; aucune I/O base n'a lieu à l'import ou au démarrage, et une session active n'est jamais remplacée sans confirmation. Les positions ouvertes peuvent être resserrées ou clôturées explicitement dans cette seule session locale ; les vues Ordres et Journal restent des projections d'audit.
- Une devise produit absente d'IG peut être confirmée manuellement dans le ticket Paper ; elle n'est jamais déduite silencieusement. Une confirmation erronée reste un risque humain explicite.
- Les contrôles GUI actuels sont fonctionnels et provisoires ; la refonte visuelle globale est différée jusqu'à stabilisation des fonctions métier.
- TIG-INTEL-007 enrichit désormais au plus cinq actualités après consentement : extrait Tavily
  Search prioritaire, puis Extract Basic borné si nécessaire. L'interface affiche volume/coût
  estimés, extraits utilisés et liens sources. Les extraits restent en mémoire ; SQLite v3 ne
  conserve que les analyses, faits structurés, timestamps et références. GDELT dispose d'un
  circuit breaker Retry-After et ne bloque pas Tavily ni les sources officielles.
