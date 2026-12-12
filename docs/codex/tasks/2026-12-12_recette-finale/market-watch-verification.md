# Veille mondiale et comparaison au consensus

## Couverture et délai

- **Utile / lus** compte les événements officiels pertinents pour les marchés suivis et les événements uniques du dernier relevé. La fenêtre couvre les publications et révisions depuis sept jours, les échéances des trente prochains jours et la dernière enquête SPF lorsqu’elle est récente. La liste des marchés figure dans l’infobulle.
- **Retard médian** mesure la première réception locale des publications officielles dont l’heure est attestée. L’infobulle indique le nombre de mesures et l’heure du dernier échantillon. Les révisions, les dates seules et les estimations de date du fournisseur sont écartées du calcul. Les mesures persistent à la relance.
- Le NBS Chine apporte les publications en anglais sur l’inflation et l’activité. Les dates du sommaire officiel sont affichées à leur précision d’origine. Elles ajoutent du contexte aux indices français et allemand. [Publications du NBS](https://www.stats.gov.cn/english/PressRelease/)

## Comparaison du PIB américain

La veille relève la médiane de croissance du PIB réel trimestriel annualisé pour le trimestre courant dans l’enquête des prévisionnistes professionnels de la Fed de Philadelphie. Le chiffre de première estimation du BEA doit correspondre au trimestre et à l’unité, et la réception locale de l’enquête doit précéder strictement la publication du chiffre. La comparaison affiche le chiffre publié, la médiane de l’enquête et l’écart en points. L’infobulle affiche la source de l’enquête et ses dates. Le replay conserve les deux provenances à partir de la réception du chiffre. La différence sert de contexte, sans contribution signée. [Enquête SPF](https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/survey-of-professional-forecasters) · [Définition de la croissance SPF](https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/spf-faqs) · [Première estimation du BEA](https://www.bea.gov/help/glossary/advance-estimate)

Le scénario hors ligne donne un écart de **+0,5 point** pour une première estimation fictive de 2,8 % comparée à une médiane de 2,3 % déjà journalisée. Le même scénario avec une réception postérieure affiche le chiffre seul. Une seconde estimation reste distincte. Un agrégateur sous licence peut apporter un consensus de marché plus proche de la publication si son historique prouve la disponibilité antérieure. [Documentation Trading Economics](https://docs.tradingeconomics.com/economic_calendar/point-in-time/)

## Publications sociales

Le suivi direct optionnel des publications X de `@realDonaldTrump` et
`@elonmusk` nécessite un projet développeur et un jeton Bearer autorisé
dans `TRADINGIG_X_BEARER_TOKEN`. Il se sélectionne avec
`gui --ui v2 --enable-x-watch` puis la case de découverte dans la veille.
La limite est d’une page de dix publications toutes les cinq minutes,
avec douze tentatives maximum par lancement. Seules les publications
originales à auteur et date attestés sont conservées. Les requêtes
X sont facturables à l’usage. La recette X utilise des réponses fictives.
[Contrat X Recent Search](https://docs.x.com/x-api/posts/search-recent-posts.md) · [Tarification X](https://docs.x.com/x-api/getting-started/pricing)

La découverte via Tavily conserve la cadence horaire et ses liens
d’origine. Une collecte directe sur Truth Social demanderait une
autorisation de la plateforme.
[Conditions Truth Social](https://help.truthsocial.com/legal/terms-of-service/)
