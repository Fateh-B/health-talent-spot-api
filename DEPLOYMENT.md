# Préparer une préproduction MedHire V3

Aucun déploiement public ou de production n’est exécuté automatiquement.
Le compose de démonstration Windows reste local et utilise des secrets connus.

## Hébergement

MedHire contient un site React, un programme Python et MongoDB. Un hébergement
Hostinger limité aux pages statiques/PHP ne suffit pas à lui seul. Un **VPS avec
Docker** peut accueillir la pile ; l’autre possibilité est un hébergement Python
séparé et MongoDB Atlas. Vérifier l’offre Hostinger avant d’acheter un domaine.
Une préproduction HTTPS peut utiliser un sous-domaine déjà disponible chez
l’hébergeur ; sa disponibilité dépend de l’offre. Aucun domaine n’est nécessaire
pour la démonstration locale.

## Configuration avant démarrage

1. Cloner les deux branches `develop/medhire-v3` côte à côte. Épingler les deux
   commits validés ensemble. Ne jamais copier une base réelle dans les tests.
2. Créer une base vierge **medhire_v3_staging** avec un compte applicatif limité à
   celle-ci. Le script `deploy/init-mongo.js` initialise ce compte sur un nouveau
   volume uniquement, sans migration ni effacement. Pour Atlas, créer le compte
   dans Atlas et adapter l’URI (TLS et liste réseau limitée).
3. Fournir les variables ci-dessous dans un fichier de secrets hors Git.
4. Installer le frontal HTTPS (Caddy, Nginx ou service de l’hébergeur) vers
   **127.0.0.1:8090**. Ne pas exposer MongoDB, ClamAV ou l’API directement.
5. Configurer un vrai prestataire SMTP avec STARTTLS, domaine expéditeur et
   SPF/DKIM/DMARC. Vérifier les emails dans une boîte de préproduction autorisée.
6. Prévoir ClamAV avec signatures à jour, surveillance et espace disque suffisant.
   Sans antivirus disponible, les CV sont refusés en préproduction/production.

Variables du compose `compose.staging.yml` :

| Variable | Contenu |
|---|---|
| MONGO_ROOT_USER / MONGO_ROOT_PASSWORD | Compte d’initialisation, secret fort |
| STAGING_DB_PASSWORD | Secret du compte `medhire_v3_app` |
| STAGING_MONGODB_URI | URI vers **medhire_v3_staging**, avec compte applicatif et authSource correct |
| SESSION_SECRET | Aléatoire, 32 caractères minimum, stable entre redémarrages |
| STAGING_ORIGIN | URL HTTPS exacte de la préproduction |
| SMTP_HOST / SMTP_PORT / SMTP_FROM | Prestataire SMTP, port 587 par défaut |
| SMTP_USER / SMTP_PASSWORD | Identifiants du prestataire si requis |

Avec le Mongo du compose, une URI ressemble à
`mongodb://medhire_v3_app:MOT_DE_PASSE_ENCODE@mongo:27017/medhire_v3_staging?authSource=medhire_v3_staging`.
Encoder les caractères spéciaux du mot de passe dans l’URI.
Ne pas utiliser les comptes de démonstration. La préproduction ne lance pas le seed.

```sh
docker compose --env-file .env.staging -p medhire-v3-staging -f compose.staging.yml config --quiet
docker compose --env-file .env.staging -p medhire-v3-staging -f compose.staging.yml up --build -d
docker compose --env-file .env.staging -p medhire-v3-staging -f compose.staging.yml exec api python scripts/create_admin.py
```

Le serveur refuse de démarrer en staging/production sans cookies sécurisés,
origines HTTPS, URL HTTPS, secret, SMTP et antivirus configurés.
Pour le contact public, transmettre `VITE_SUPPORT_EMAIL` comme argument de
construction du frontend. Renseigner également l’identité de l’exploitant,
les mentions légales et les durées de conservation approuvées avant ouverture.

## Validation avant autorisation de production

Tester réellement en HTTPS : inscription, vérification, récupération du mot de
passe, cookies, candidature et réception SMTP, antivirus disponible/indisponible,
permissions, rôles, téléchargement CV, mobile et restauration de sauvegarde.
Valider le catalogue des habilitations avec un professionnel du secteur : le
catalogue initial constitue une base éditable et non une certification juridique.
Le matching ne remplace jamais le contrôle des diplômes avant embauche.

Les tests locaux et les constructions Docker ne prouvent pas la délivrabilité
réelle du SMTP, l’état des signatures antivirus ni la disponibilité de Hostinger.
Faire un essai de charge, un contrôle sécurité indépendant et valider les
obligations locales de traitement des données avant ouverture publique.

## Exploitation et retour arrière

- Surveiller `/health`, les erreurs API, espace disque, sauvegardes et ClamAV.
- Contrôler la file email dans Administration. Jusqu’à 5 tentatives avec reprise
  après interruption ; les échecs peuvent être relancés. Le Message-ID reste stable.
  La livraison SMTP est au moins une fois : une coupure après acceptation SMTP
  peut créer un doublon ; le code ne prétend pas garantir exactement un email.
- Sauvegardes chiffrées de **la base V3 choisie seulement**, accès limité et
  procédure de restauration testée vers une nouvelle base isolée autorisée.
  Ne jamais restaurer par-dessus `main`, V2 ou une base réelle pendant les tests.
- Sauvegarder la liste des deux commits et les secrets hors Git avant mise à jour.
  Pour revenir en arrière, redéployer les deux images précédentes V3 ensemble,
  sans supprimer le volume. Ne pas lancer `down -v` sur un environnement réel.
- Les journaux du frontal ne contiennent pas les paramètres des liens de
  vérification/réinitialisation. Limiter leur conservation côté hébergeur.
- Aucune migration des données V2 n’est incluse ou exécutée. Une éventuelle
  migration sera un projet séparé, sauvegardé et explicitement autorisé.
