# Configurer les profils IG dans TradingIG

Lancer la GUI V2 depuis le dossier du projet.

```powershell
.\.venv\Scripts\trading-ig-assistant.exe gui --ui v2
```

1. Ouvrir **Paramètres → API fournisseurs de données → IG DEMO**. Saisir
   l'identifiant API, le mot de passe et la clé correspondant au profil DEMO.
2. Cliquer sur **Enregistrer / remplacer**. Le profil passe à **Configuré**.
   Avec le même identifiant, un champ secret laissé vide conserve sa valeur.
   Un autre identifiant exige ses deux secrets.
3. Cliquer sur **Tester en lecture seule** pendant que l'application est
   déconnectée d'IG. Le test ouvre une session temporaire, lit les comptes
   accessibles puis ferme la session. Le résultat et la date locale du dernier
   succès figurent sous le formulaire. Le test utilise les valeurs enregistrées.
4. Répéter pour **IG LIVE** avec les identifiants LIVE. La liste du bandeau de
   connexion sélectionne ensuite le profil à utiliser.
5. Pour vérifier le masquage, afficher une clé enregistrée. Elle est masquée
   après huit secondes ou dès qu'un autre secret est affiché, que le profil ou la
   page change, ou que la fenêtre perd le focus. Pendant une édition, le bouton
   peut afficher la saisie en cours. Elle devient la valeur de connexion après
   enregistrement.

**Supprimer** demande une confirmation pour le profil sélectionné. Prévoir de
ressaisir ses identifiants si l'action est confirmée. Pour un contrôle sans
modification du coffre, cliquer sur **Non**.

## Stockage et reprise

- Les profils IG utilisent des entrées keyring séparées par environnement.
  La connexion, l'affichage des valeurs enregistrées et le test lisent le même
  profil. Le JSON local conserve l'identifiant de connexion, la sélection de
  compte et les métadonnées de test. Les mots de passe et clés sont dans le coffre.
- Les anciennes paires keyring identifiées DEMO ou LIVE sont lues dans leur
  profil. Lors d'un remplacement, une entrée groupée devient la source
  prioritaire pour ce profil. La suppression confirmée retire aussi ses anciennes
  entrées portant le même environnement.
- Les anciennes entrées indexées par le seul nom d'utilisateur et la clé IG
  générique restent dans le coffre. Leur environnement est indéterminé.
  Ressaisir la clé correspondant à chaque profil si ces entrées étaient les
  seules disponibles. Une variable `IG_API_KEY` globale est ignorée dans la GUI V2.
- OpenAI, Tavily et les autres fournisseurs conservent leurs entrées distinctes.
  L'affichage révélé est limité à un secret à la fois sur la page de paramètres.
- Le test de profil vérifie l'authentification et l'accès REST aux comptes.
  Il ne démarre pas le streaming. La vérification du flux passe par une
  connexion explicite depuis le bandeau.
