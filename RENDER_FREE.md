# MedHire V3 en préproduction

Configuration proposée sur develop/medhire-v3. Aucun déploiement. Les limites des offres sont à reconfirmer dans les consoles. La documentation Render a renvoyé HTTP 403 depuis cet environnement.

## Render Web Service Python 3.12

Installer avec `pip install -r requirements.txt`. Démarrer avec `uvicorn main:app --host 0.0.0.0 --port $PORT --workers 1`. Utiliser /health qui vérifie MongoDB uniquement. Le Dockerfile existant écoute sur 3100. Les noms ci-dessous sont ceux du processus Python, sans préfixe STAGING_. Remplacer les valeurs entre chevrons hors Git.

```dotenv
APP_ENV=staging
MONGODB_URI=<URI SRV Atlas avec identifiants encodés et TLS>
MONGODB_DB=medhire_v3_staging
SESSION_SECRET=<secret indépendant aléatoire de 32 octets minimum encodé en hex>
FRONTEND_ORIGINS=https://<site>.netlify.app
PUBLIC_FRONTEND_URL=https://<site>.netlify.app
COOKIE_SECURE=true
COOKIE_SAMESITE=lax
MAIL_MODE=brevo
MAIL_FROM=<adresse expéditrice validée>
BREVO_API_KEY=<clé API transactionnelle>
EMAIL_WORKER_ENABLED=true
SCAN_URL=https://<hôte dédié>/scan
SCAN_TOKEN=<secret aléatoire indépendant partagé avec la passerelle>
```

- Atlas Free doit autoriser les plages de sortie de la région Render. Réserver un compte readWrite à cette seule base, y compris pour la création des index. Ne pas ouvrir à Internet entier. Surveiller le stockage des PDF, des index et des notifications. À 512 Mo de stockage, 256 fichiers de 2 Mio suffiraient à eux seuls à saturer la base. Le disque Render est éphémère.
- Avec 512 Mo de RAM, limiter la concurrence et mesurer les pics pendant l’analyse PDF et les connexions. Aucun test de charge ici. La veille après inactivité peut retarder la file et le réveil peut dépasser le délai du proxy. Vérifier /health puis réessayer depuis le site. Aucun traitement périodique garanti pendant la veille.
- Brevo utilise HTTPS 443, sans SMTP sortant 25/465/587. Vérifier domaine, expéditeur et quota. Désactiver le suivi des clics pour les liens personnels. Une acceptation API ne garantit pas la livraison. Les liens de compte expirent après 30 minutes. En cas de 503 à l’inscription le compte peut déjà exister. Se connecter puis demander un renvoi. La file de notifications conserve cinq tentatives.

## Staging sans serveur antivirus

Avec `APP_ENV=staging`, ajouter `STAGING_DISABLE_UPLOADS=true`. Omettre alors SCAN_URL, SCAN_TOKEN et CLAMAV_HOST. Conserver les réglages MongoDB, HTTPS, cookies et emails. Aucun réglage Netlify supplémentaire.

Les POST de CV et diplômes sont refusés avant traitement multipart (403 pour une requête ordinaire). Le profil peut contenir des qualifications déclarées sans pièces. Une candidature avec consentement et email vérifié reste possible. L’administration ne peut pas certifier les qualifications sans preuve. Les documents déjà stockés gardent leurs contrôles d’accès.

Le blocage reste prioritaire même si un scanner est renseigné. Pour rétablir les dépôts, configurer et vérifier le scanner, retirer la variable puis redémarrer. Toute analyse absente ou non concluante entraîne un refus. La valeur true interdit le démarrage en production.

## Antivirus séparé

Sur une machine de confiance existante disposant de RAM suffisante, installer clamd et freshclam, limiter clamd au réseau local de la machine, maintenir les signatures et activer AlertExceedsMax. Installer les dépendances Python de l’API et copier antivirus.py et scan_gateway.py. Définir CLAMAV_HOST=127.0.0.1, CLAMAV_PORT=3310 et le même SCAN_TOKEN. Exécuter `uvicorn scan_gateway:app --host 127.0.0.1 --port 8100` derrière un proxy HTTPS avec certificat valide, limitation de débit et corps limité à 2 Mio. Interdire la journalisation des corps et des en-têtes sensibles. Ne jamais exposer 3310 publiquement.

La passerelle accepte POST /scan, application/pdf et Authorization Bearer. Seule une réponse 200 avec verdict clean et empreinte SHA-256 exacte autorise la poursuite. Panne, détection et réponse ambiguë bloquent le dépôt (422 côté API). Les autres contrôles PDF restent actifs. Ne pas transmettre de CV à un scanner public. Sans machine existante ou service compatible, le budget zéro avec antivirus actif reste incertain. Pour une installation avec clamd en réseau privé, omettre SCAN_URL et SCAN_TOKEN et garder CLAMAV_HOST et CLAMAV_PORT sur l’API.

## Netlify

Définir RENDER_API_ORIGIN=https://<service>.onrender.com sans slash final, laisser VITE_API_URL absent ou vide, VITE_DEMO_MODE=false et éventuellement VITE_SUPPORT_EMAIL (public). Node 24, commande du netlify.toml, sortie dist. Aucun secret côté client. Le garde-fou ignore reste actif pour les builds Git. Le script génère dist/_redirects avant la publication, prioritaire sur le fallback SPA.

Le navigateur utilise /api sur le site Netlify. Vérifier la transmission de Set-Cookie, Cookie, Origin, X-CSRF-Token et Cache-Control no-store, puis connexion, rechargement, mutation et déconnexion. Contrôler aussi les limites par IP car request.client.host peut être celui du proxy. Ne pas accepter aveuglément X-Forwarded-For. Tester depuis deux réseaux. En accès direct, omettre RENDER_API_ORIGIN et définir VITE_API_URL sur l’origine Render avec COOKIE_SAMESITE=none et Secure. Les navigateurs bloquant les cookies tiers peuvent encore refuser la session. Garder les origines HTTPS exactes et les protections CSRF dans les deux cas.

Avant validation, relancer pytest avec une instance MongoDB locale jetable sur 27019 et les scénarios Playwright avec les fixtures V3. Contrôler les quotas et la concurrence sur un vrai moteur. Vérifier la réception des liens et le refus des PDF si le scanner est arrêté dans un environnement autorisé.

Références à consulter [Render Free](https://render.com/docs/free), [Netlify](https://docs.netlify.com/manage/routing/redirects/rewrites-proxies/), [Atlas](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/), [Brevo](https://developers.brevo.com/reference/sendtransacemail).
