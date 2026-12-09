# Cause observée

Windows a enregistré un événement AppHangTransient le 9 décembre à 12 h 02,
heure de Paris. La fenêtre TradingIG V2 restait ouverte et ne traitait plus
les événements. Le journal de l’application ne contenait pas d’exception
Python liée à cette tentative.

Une lecture des piles Python du processus déjà bloqué a localisé
le thread UI dans l’appel explicite à unpolish de l’en-tête du compte.
La pile remonte de la carte de montant jusqu’à l’événement de réussite
de la connexion IG. Le résultat REST est donc disponible au moment
du blocage, avant l’activation du flux et la fin de la transition UI.
[Documentation de l’outil de lecture des piles](https://github.com/benfred/py-spy#dump)
