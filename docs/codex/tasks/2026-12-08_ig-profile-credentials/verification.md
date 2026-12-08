# Vérification

## Campagne ciblée

- Profils GUI V2, contrôleur de connexion, gestionnaire d'API, coffre et
  configuration. 61 tests réussis en 9,74 s.
- Les valeurs fictives démontrent la relecture, les modifications partielles,
  l'isolation avec un identifiant identique, la suppression confirmée et
  l'identité entre la valeur affichée, celle du test et celle du login. La
  régression conserve les entrées génériques OpenAI, Tavily et l'ancienne IG.
- Le test Qt vérifie le masquage manuel, le délai de huit secondes et le
  masquage lors des changements de profil, d'onglet et de focus.

## Régression Windows

- Campagne unitaire principale : 794 réussis en 51,00 s.
- GUI/Lightstreamer isolé : 25 réussis en 1,18 s.
- Replay/intégration : 1 réussi en 0,03 s.
- Ruff, compileall, pip check, git diff --check et cohérence SR 4.1 réussis.

## Interface et validation humaine

- Rendu Qt Windows des paramètres contrôlé en français et en anglais avec un
  coffre simulé vide. Les captures n'ont été ni ajoutées au dépôt ni partagées.
- Test authentifié DEMO et LIVE réservé à l'utilisateur. Aucun appel réel à
  IG ni aux fournisseurs dans la campagne de vérification.
- La procédure manuelle figure dans [Profils IG](../../IG_CREDENTIALS.md).
