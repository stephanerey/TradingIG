# Positions IG DEMO dans le tableau de bord

## Objet

Après une ouverture confirmée sur le compte IG DEMO, rendre la position
visible dans le tableau de bord de la GUI V2. Réutiliser les données de
positions attestées et le tableau du pilote. Le nouvel onglet « IG DEMO »
est consultatif et se met à jour à partir du contrôleur existant.

Une première consultation peut déclencher la lecture déjà disponible si
le compte admissible n’a pas encore de positions relues. Les données
du compte précédent sont retirées immédiatement. Les actions d’ordre,
l’historique courtier et le journal de simulation gardent leurs vues.

## SR Method 4.1

Routes mutation, diagnostic, interface, mémoire et vérification. Guide
`aurora-ui-visual-qa` et compétence projet `codex-tradingig-supervised-demo-gate`.
Le travail porte sur la présentation et la lecture. Il n’autorise ni
mutation courtier, ni connexion authentifiée de vérification, ni nouvel
endpoint.

## Vérification

Contrôler le retour d’une position déjà ouverte après relance, la mise à
jour après ouverture, changement du stop et clôture sur un transport
simulé, l’invalidation à la déconnexion ou en LIVE et l’absence de lecture
répétée quand le résultat est déjà présent. Vérifier la lisibilité en Qt
Windows et les tests de protection d’ordre existants.
