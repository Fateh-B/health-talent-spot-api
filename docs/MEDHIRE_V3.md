# Architecture, règles métier et confidentialité V3

## Isolation

V3 provient de V2 dans les deux dépôts. Les quatre références historiques sont
conservées ; aucun push vers elles n’est autorisé par cette mission.
Les noms de base doivent commencer par `medhire_v3_test`, `medhire_v3_dev`,
`medhire_v3_staging` ou `medhire_v3_prod` selon APP_ENV. Une ancienne base Officine
est refusée. Aucun script ne migre les utilisateurs, fichiers ou messages V2.
Le cookie de session porte désormais le nom `medhire_v3_session`.

## Modules

`main.py` : authentification, sessions révocables, origine+CSRF, récupération,
validation email, TOTP admin, PDF et antivirus, notifications, fermeture.
`medhire_v3.py` : catalogue, profils, établissements, offres, candidatures, avis,
modération et API de matching. `v3_models.py` : schémas stricts et validations.
`catalog.py` : valeurs initiales non destructives. `matching.py` : règles+TF-IDF.
`email_delivery.py` : file durable et livraison SMTP/boîte locale.

## Catalogue

Types d’établissements → professions → spécialités, plus qualifications.
Les professions transversales ont une liste d’établissements vide (tous).
Les spécialités possèdent des professions compatibles. Libellés triés en français
et normalisés pour éviter doublons accents/casse ; identifiants stables.
L’administration crée, modifie et désactive les entrées. Désactiver ne supprime
ni profils ni offres historiques. Les nouvelles saisies doivent utiliser des
entrées actives et des associations compatibles. L’identifiant et la catégorie
d’une entrée existante restent stables. Des changements d’exigences doivent être
accompagnés d’une revue des offres existantes : les exigences des offres sont
figées au moment de leur enregistrement, pas modifiées silencieusement.

Les diplômes saisis par le candidat restent **déclarés**. Seul l’administrateur
peut enregistrer leur vérification avec une référence documentaire. Le référentiel
initial et la preuve d’habilitation doivent être validés humainement avant usage
public ; un contrôle dans MedHire n’accorde aucune autorisation légale d’exercice.

## Visibilité et candidatures

- PRIVATE par défaut : propriétaire et administration seulement.
- ANONYMOUS : recruteur vérifié, uniquement critères professionnels structurés.
  Pas de nom, coordonnées, formation libre, expériences détaillées, CV ou avis.
- VERIFIED : recruteur vérifié, profil professionnel ; CV et coordonnées seulement
  si les réglages séparés l’autorisent.
- Postuler exige un accord explicite pour transmettre le profil/CV au recruteur
  de l’offre. Cet accord est distinct de la présence dans la CVthèque. Retirer la
  candidature révoque cet accord. Les coordonnées restent accessibles si un autre
  consentement valide les autorise, par exemple un profil VERIFIED avec contact.
- Retirer une validation d’établissement bloque les accès aux profils et aux
  candidatures ; modifier l’établissement retire sa validation et suspend ses offres.
- Les champs libres d’un profil visible peuvent contenir des informations que le
  candidat a lui-même saisies. L’anonymat retire ces champs entièrement.

La candidature ne fournit jamais de CV ou de coordonnées dans l’email. Le lien
ouvre un espace nécessitant une session autorisée. Un lien transféré ne donne
aucune permission supplémentaire. Les profils privés ne sont pas dans les
recommandations des recruteurs. Aucun endpoint de messagerie interne n’est actif.
Les anciennes données de messagerie ne sont pas lues ni supprimées.

## Matching : ce que mesure le score

Contraintes initiales : même profession, établissement recherché compatible,
qualifications obligatoires de l’offre déclarées **et vérifiées**. Si une contrainte
échoue : score nul au sens absent (`null`), candidat non recommandé ; aucune
candidature n’est automatiquement rejetée.

Ensuite, indice pondéré normalisé sur les critères renseignés : profession 30,
spécialité 15, compétences TF-IDF 20, expérience 10, localisation/mobilité 15,
contrat 5, disponibilité 5, salaire mensuel 5. Chaque contribution et différence
est affichée. Les critères non applicables ne créent pas un faux désaccord.
La similarité TF-IDF est calculée réellement sur les mots des compétences et un
corpus local d’offres ; aucun envoi à une IA externe, aucun score aléatoire,
aucune probabilité de réussite. Ce premier moteur de recherche textuelle ne
comprend pas tous les synonymes et n’est pas un modèle clinique ou juridique.
Âge, genre, origine, photo, nom, coordonnées et notes d’avis ne sont pas utilisés.

Recommandations bidirectionnelles : au plus 50 suggestions, calculées sur au plus
500 offres/profils par requête pour cette première version. Pour un catalogue
important, prévoir filtrage préalable, index de recherche et traitements en
arrière-plan avant montée en charge. La recherche d’offres et la CVthèque utilisent
leurs propres filtres/pagination côté serveur.

## Emails et alertes

Insertion de la candidature avant création des notifications. File MongoDB à clé
unique, réservation atomique et bail de reprise, 5 essais et relance administrative.
Les alertes de nouvelles offres ne concernent que les candidats consentants et
éligibles, indice au moins 65 ; l’urgence apparaît dans le message et le filtre.
Le consentement et l’ouverture de l’offre sont revérifiés avant livraison d’une
alerte en attente. Un compte désactivé ne reçoit plus de notification en file.
Les emails d’authentification utilisent des jetons hachés, limités dans le temps
et à usage unique ; leurs envois sont synchrones, avec renvoi possible depuis les
paramètres. Le SMTP réel est à valider séparément de la boîte de test.

## Avis

Candidature retenue puis confirmation par les deux participants. Un avis par
auteur et relation, modération obligatoire avant publication. Les moyennes
n’utilisent que les avis approuvés. Signalement unique par auteur/avis ;
contestation par la personne concernée retire l’avis de la moyenne jusqu’à
nouvelle décision. L’administration motive ses décisions ; journal d’audit.
La confirmation réciproque ne suffit pas à prouver une collaboration réelle :
la modération doit contrôler les éléments avant publication.

## Fermeture, effacement et conservation

La fermeture demande le mot de passe, désactive immédiatement le compte, révoque
les sessions, masque le profil et clôture les offres. L’administration examine
la demande et les obligations de conservation avant effacement définitif.
Le formulaire exige une confirmation explicite et un motif. Le traitement retire
coordonnées, identifiants d’accès, CV, textes personnels, avis et contenus email.
Les identifiants techniques, dates et références de candidature sont conservés
sans coordonnées pour cohérence ; un compte désactivé ne peut être restauré après
effacement. Le traitement peut être relancé après interruption.

Les consentements sont enregistrés avec leur version. Sessions, jetons et limites
de fréquence expirent par TTL MongoDB et contrôles applicatifs. Aucune purge
automatique des profils/candidatures n’est appliquée : l’exploitant doit approuver
les délais de conservation, la politique des sauvegardes et les demandes ayant
une obligation de conservation avant ouverture publique. Les sauvegardes et
journaux externes doivent être traités par la même politique. Aucun effacement
réel n’a été exécuté pendant le développement ; tests fictifs exclusivement.
