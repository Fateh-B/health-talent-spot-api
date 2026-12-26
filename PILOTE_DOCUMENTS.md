# Pilote fermé des PDF MedHire V3

## Préparation sans activation

1. Vérifier la branche develop/medhire-v3 des deux dépôts, conserver les déploiements automatiques désactivés et ne pas lancer de déploiement.
2. Préparer hors ligne un inventaire de comptes candidats exclusivement fictifs dans medhire_v3_staging. Utiliser des adresses de test maîtrisées et vérifier les emails. Exclure les comptes réels et réserver un candidat témoin hors liste. Ne pas copier de données de production. Vérifier que le compte de test n'a pas accès à des annonces, messages ou utilisateurs réels.
3. Relever les identifiants MongoDB des comptes utilisateurs (users._id), pas ceux des profils. Faire contrôler la sélection par l'opérateur. La liste constitue l'attestation que les comptes sont fictifs. L’API ne peut pas inférer cette propriété d'un PDF ou d'une identité.
4. Préparer les paramètres suivants, sans changement distant. Si une préparation est ultérieurement autorisée dans Render, utiliser uniquement le service API et Save only. Ne changer aucune clé, ne pas rétablir le diagnostic.

| Paramètre | Valeur de préparation |
|---|---|
| APP_ENV | staging |
| MONGODB_DB | medhire_v3_staging |
| STAGING_DISABLE_UPLOADS | true |
| STAGING_UPLOAD_PILOT | false |
| STAGING_UPLOAD_ALLOWED_USER_IDS | omettre tant que la liste n'est pas validée |
| UPLOAD_USER_MIB | 8 |
| STAGING_UPLOAD_TOTAL_MIB | 100 |
| SCAN_PROVIDER | cloudmersive |
| CLOUDMERSIVE_MONTHLY_LIMIT | 100 |

La liste validée contient de 1 à 10 identifiants distincts de 24 caractères hexadécimaux minuscules, séparés par des virgules sans espaces. Aucun joker, adresse, séparateur final ou doublon. Aucune variable correspondante côté Netlify. Les plafonds optionnels peuvent seulement être abaissés (entiers de 1 à 8 et de 1 à 100 Mio). Un Mio vaut 1 048 576 octets. Les plafonds concernent les octets PDF et ne couvrent pas les autres données ou index Atlas.

## Garanties et limites

Le blocage global prévaut. En staging, une autorisation explicite du pilote, une levée explicite du blocage et une entrée valide dans la liste sont toutes nécessaires. Tout compte exclu garde le parcours sans dépôt, y compris pour la sauvegarde du profil. Les suppressions individuelles suivent le même verrou. Les droits de consultation existants restent distincts. La configuration du pilote n'est pas un mode d'ouverture en production.

Les fichiers présents dans files et diplomas sont comptés avec $binarySize avant analyse et avant écriture. Un remplacement déduit le seul ancien CV du propriétaire. La vérification finale utilise une transaction MongoDB et une révision commune pour sérialiser les allocations concurrentes. Le scanner ne s’exécute pas dans la transaction. Un conflit tardif peut consommer un appel. Le serveur hébergé exige les transactions MongoDB. Le verrou de processus de secours est réservé aux bases locales de test ou de développement autonomes, hors staging. Avant le pilote, tester la compatibilité des transactions avec la configuration Atlas et contrôler l'espace libre réel.

La suppression du CV cible la version présentée au candidat. Le CV généré à partir du profil est indépendant. La suppression d'un diplôme lié invalide la validation du profil et les vérifications, mais conserve les qualifications déclarées. Réexaminer les preuves restantes. Une suppression ne retire ni les copies téléchargées ni d'éventuelles sauvegardes. Avant tout document réel, valider le traitement tiers, la conservation et le chiffrement, les accès administratifs, la purge des documents abandonnés et les limites sous charge.

Aucun essai hébergé, changement de verrou ou déploiement sans autorisation séparée. Ne jamais lever le blocage sur l'ancienne version qui ne connaît pas la liste.
