> Ce bilan décrit la livraison initiale. Voir [la révision suivant les retours utilisateur](docs/REVISION_2026-12-01.md) pour le comportement actuel et les nouveaux tests.

# MedHire V3 — bilan de validation du 1 décembre 2026

Version développée et testée localement. Aucune mise en production.
Deux branches **develop/medhire-v3** créées à partir de V2 ; aucune modification
ou fusion de `main` / `maintenance/officine-v2-clean`. Aucune donnée réelle utilisée.

## Fonctions implémentées

| Fonction | Résultat et limites |
|---|---|
| Identité MedHire | Logo bleu/vert, image et structure d’accueil, navigation, filtres, cartes et onglets conservés ; pages adaptatives |
| Catalogue santé | Types d’établissements, professions, spécialités et qualifications ; recherche, dépendances, tri et administration |
| Compte candidat | Inscription, connexion, vérification email, récupération et changement de mot de passe, profil détaillé, formation/expériences, CV PDF |
| Confidentialité | Privé par défaut, anonyme ou recruteurs vérifiés ; autorisations CV/contact séparées ; accord par candidature et retrait |
| Recherche | Offres publiques, filtres serveur, pagination, urgence, expérience/localisation/commune et contrats ; CVthèque réservée |
| Candidatures | Favoris, candidature enregistrée, confirmation et notification, suivi/statuts/retrait, lien sécurisé et contact email ; pas de messagerie |
| Recruteur | Profil d’établissement, validation administrative, offres, modification, brouillon, publication/suspension/clôture, candidatures |
| Recommandations | Moteur local règles + similarité TF-IDF réellement calculée ; qualifications vérifiées éliminatoires, classement bidirectionnel expliqué |
| Avis | Après acceptation et confirmation réciproque, unicité, modération, étoiles réelles, signalement/contestation |
| Administration | TOTP, permissions serveur, comptes, établissements, catalogue/qualifications, offres/avis/signalements, suivi et relance email |
| Fermeture et effacement | Désactivation immédiate puis traitement administratif confirmé ; retrait des informations personnelles et CV, références techniques conservées |
| Préparation hébergement | Images Docker, pile locale complète, gabarit staging sécurisé, guide Windows et déploiement |

## Contrôles réellement exécutés

- Installation : npm ci, environnement Python et requirements-dev.
- TypeScript, ESLint, compilation de production : réussis.
- Ruff et pip check : réussis.
- **25 tests Python/API : réussis**, sur MongoDB 8 locale dans une base aléatoire
  `medhire_v3_test_*`, remise à zéro exclusivement dans ce périmètre fictif.
- **9 tests de parcours Chromium : réussis**. Base jetable
  distincte `medhire_v3_test_browser` sur 127.0.0.1:27019. Le setup crée des comptes
  fictifs, les emails restent dans une boîte simulée.
- Construction des deux images Docker : réussie. Pile conteneurisée réellement
  démarrée ; MongoDB et API saines, frontal accessible, routes React, catalogue,
  recherche, santé et connexion à travers Nginx vérifiés.
- Gabarit de préproduction : validation `docker compose config --quiet` réussie
  avec valeurs fictives, sans démarrer de serveur SMTP ni d’hébergement externe.
- npm audit --omit=dev : **0 vulnérabilité signalée** au moment du contrôle.
  Ce résultat ne constitue pas un audit de sécurité indépendant.

Les tests API couvrent permissions, CSRF/origines, révocation/expiration des
sessions et jetons, compatibilité mots de passe anciens et nouveau hachage,
PDF invalides/actifs et accès CV, confidentialité privée/anonyme, qualifications,
matching et champs protégés, workflows, unicité, avis/modération, renvoi email,
retrait du consentement avant une alerte en attente, échecs SMTP/reprise,
effacement fictif et refus d’une ancienne base de données.

Les parcours navigateur couvrent accueil/offres/filtres, candidat/favoris/
candidature/contact/statuts/avis confirmé, confidentialité/CVthèque, brouillon/
publication/suspension/clôture, mot de passe oublié, responsive à 390 px,
inscription/validation email, administration TOTP/modération et retour à l’offre
après connexion avec filtre urgent. Contrôle mobile supplémentaire des espaces connectés candidat/recruteur ;
les boutons du tableau de bord recruteur se replient désormais sur petit écran.
Desktop Chromium et mobile simulé seulement.

Un avertissement de dépréciation non bloquant de Starlette/httpx reste visible.
Les tests Windows, Safari, Firefox et appareils réels n’ont pas été exécutés.

## À configurer ou à valider avant ouverture publique

- Hébergement compatible Python/MongoDB ou VPS Docker, HTTPS et secrets propres.
- SMTP réel et délivrabilité ; aucun email réel n’a été envoyé pendant ces tests.
- ClamAV opérationnel/signatures à jour, surveillance et contrôle antivirus réel.
  Les vérifications locales PDF ne remplacent pas ce contrôle externe.
- Coordonnées de l’exploitant/support, mentions légales et politique de conservation,
  sauvegardes chiffrées et essai réel de restauration.
- Validation métier des qualifications réglementaires du catalogue initial et des
  justificatifs des comptes ; confirmation d’une collaboration avant publication d’avis.
- Essai de charge et revue sécurité indépendante avant accès public.

Le premier matching utilise un plafond de 500 profils/offres et 50 suggestions.
Il ne comprend pas tous les synonymes et ne prend aucune décision de recrutement.
Les délais de conservation ne déclenchent pas de purge générale automatique :
ils doivent être approuvés par l’exploitant. Les identifiants techniques de comptes
effacés restent présents pour la cohérence des références. Aucune migration V2.

## Références historiques vérifiées

| Dépôt | main | V2 |
|---|---|---|
| health-talent-spot | b0e5e0b9854b35435aa8cab0c0039299c4fc350a | d4489bcb64e563e983321932e4d7b1097d7d95e5 |
| health-talent-spot-api | 1354474fad1d36f3c1d2375887af10771881a9b4 | 0f953006c9c60ce58409d968c53e89051766c43e |

Ces quatre références ont été comparées à GitHub après le développement.
