# Constats

- Le pilote R07 a établi sur IG DEMO un cycle BUY, resserrement du stop et clôture. Il fournit la base pour l’instrument et la méthode de clôture. Comme il ne couvre pas SELL ni le ticket GUI, ces scénarios restent à valider sur IG après les simulations.
- Le compte actif s’atteste auprès d’IG immédiatement avant chaque écriture. La cotation PRICE exacte utilise l’horodatage et le drapeau de délai du flux. Le risque du jour s’appuie sur les transactions du jour et le solde d’un compte plat.
- La concurrence entre deux instances SQLite et l’expiration de la cotation pendant l’attestation de session font l’objet de tests distincts. Le contrôle final s’exécute après l’attestation de compte et avant tout ordre.
