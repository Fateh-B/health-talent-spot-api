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

## Diagnostic de démarrage à usage unique

Désactivé par défaut. Après autorisation, sur le **seul** service Render de test,
vérifier APP_ENV=staging, MONGODB_DB=medhire_v3_staging,
STAGING_DISABLE_UPLOADS=true, SCAN_PROVIDER=cloudmersive, la présence de la clé
serveur et le budget mensuel. Conserver Auto-Deploy désactivé. Ajouter uniquement
CLOUDMERSIVE_DIAGNOSTIC_ONCE=true avec **Save only**. Utiliser ensuite
**Manual Deploy → Deploy a specific commit** pour le commit validé.
Ne pas effectuer de deuxième déploiement.

Chercher MEDHIRE_AV_ONCE dans les journaux. Le succès exige status=accepted,
http=200, verdict=clean, found=null ou empty (libellés), et count positif.
count est le total mensuel local après réservation, pas la facture du fournisseur.
Ne jamais journaliser la réponse brute. Aucune route supplémentaire. Le PDF
vierge passe directement au connecteur, sans appel aux routes de stockage.

L'insertion de cloudmersive-staging-once-v1 dans internal_diagnostics exige
un acquittement majoritaire. Aucun TTL ni réarmement. Un arrêt entre la réservation
et la réponse peut consommer le droit au test sans résultat. already_reserved
n'est pas une preuve de réussite. En cas d'incertitude, ne pas relancer.
La garantie suppose que la même base et son marqueur sont conservés.
Après le test retirer le drapeau avec Save only. Ne jamais effacer le marqueur.
Pour retirer le diagnostic du code, révertir le commit dédié lors d'une livraison
ultérieure autorisée. Ne pas utiliser un déploiement supplémentaire pour le retrait.
