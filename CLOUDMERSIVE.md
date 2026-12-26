# MedHire V3 — recette antivirus

Conserver STAGING_DISABLE_UPLOADS=true. Cette configuration interdit les deux POST avant lecture multipart, même si une clé existe. Aucun secret dans Git ou Netlify. Les exemples ci-dessous décrivent une configuration future, après autorisation.

- SCAN_PROVIDER=cloudmersive sélectionne uniquement le scan standard HTTPS. Sans cette variable, le chemin historique ClamAV ou passerelle reste inchangé.
- CLOUDMERSIVE_API_KEY doit être un secret serveur dédié à cette application.
- CLOUDMERSIVE_MONTHLY_LIMIT est obligatoire pour ce fournisseur, de 1 à 800. 800 est une borne logicielle, pas une garantie du forfait. Confirmer le nombre de crédits par appel, le plafond gratuit, la date de remise à zéro et les conditions de confidentialité avant toute activation. Réserver une marge et interdire la facturation hors forfait chez le fournisseur. Ne pas configurer SCAN_URL ou CLAMAV_HOST en parallèle.

Les deux routes partagent rate_limits, document cloudmersive:AAAA-MM, champ count. Réservation atomique avant chaque appel, y compris les échecs. Mois civil UTC, expiration après 95 jours via l’index TTL existant. Ce compteur ne mesure ni les autres applications ni les crédits réels du fournisseur. Fenêtres fixes de 15 minutes, six tentatives par candidat vérifié et trente par adresse vue par FastAPI. Un proxy peut mutualiser cette adresse. Une analyse à la fois par processus. Conserver un seul worker sur Render Free.

Seul un HTTP 200 JSON contenant exactement `CleanResult: true` et `FoundViruses: null` ou `FoundViruses: []` permet de poursuivre les contrôles PDF. Tout champ manquant, dupliqué ou supplémentaire bloque le dépôt. Le [Swagger 2.0](https://github.com/Cloudmersive/Cloudmersive.APIClient.Java.VirusScan/blob/8e301690fcfc0b8097cfaa89881bf941079c11a5/virus-api-swagger.json) définit le verdict et l’hôte HTTPS api.cloudmersive.com. Le [modèle Java officiel](https://github.com/Cloudmersive/Cloudmersive.APIClient.Java.VirusScan/blob/8e301690fcfc0b8097cfaa89881bf941079c11a5/client/src/main/java/com/cloudmersive/virusscan/model/VirusScanResult.java#L92-L107) accepte une liste nulle. Vérifier le connecteur sur cet hôte avec un PDF fictif avant activation.

Le flux HTTPS transmet les mêmes octets immuables que ceux contrôlés puis enregistrés, sans nom original. Le service standard ne fournit pas de preuve SHA-256 indépendante. La passerelle historique conserve sa vérification SHA-256.

Le fichier privé reste dans MongoDB. Le téléchargement recruteur reste le CV généré selon les règles de visibilité. Sur Atlas Free, surveiller la taille cumulée des données et index. Le quota antivirus ne limite pas le stockage. Avant un pilote réel, valider la capacité disponible, la politique de suppression, le traitement externe et le comportement sous charge.

Tests locaux avec MongoDB 8 sur la boucle locale au port 27019 et requirements-dev.txt : pytest -q. Le transport Cloudmersive est simulé. Le frontend dispose de trois contrôles isolés avec npx playwright test -c playwright.cv.config.ts.
