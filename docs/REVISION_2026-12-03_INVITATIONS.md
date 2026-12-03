# Offres, confidentialité et contact anonyme — 3 décembre 2026

Travail sur les branches existantes develop/medhire-v3 des deux dépôts. Aucun déploiement public ni accès à la production. Les références main et maintenance/officine-v2-clean sont conservées.

## Interface

- L’expérience est représentée par une valise professionnelle, dans les cartes et le haut du détail d’offre.
- Carte d’offre : le calendrier est suivi directement de la date de début souhaitée, sans libellé visible supplémentaire ; une description reste accessible aux lecteurs d’écran.
- Haut du détail : calendrier, libellé Début souhaité et date ; publication relative séparée (aujourd’hui / il y a X jours), basée en priorité sur publishedAt.
- Niveaux de confidentialité nommés Privé, Anonyme et Ouvert, avec les descriptions et les icônes conservées. Les valeurs techniques et les choix enregistrés ne changent pas.

## Publication

Les créations et modifications d’offres exigent déjà le modèle complet. La publication ou réouverture d’une ancienne offre par changement de statut vérifie désormais également tous les champs obligatoires avant toute réservation de quota ou de points. Une offre incomplète doit être complétée dans le formulaire ; aucune donnée existante n’est supprimée.

## Contact d’un candidat anonyme

1. Un recruteur avec email confirmé et établissement validé consulte le profil anonyme et choisit une de ses offres publiées et complètes.
2. Il envoie une invitation standard, sans message libre ni coordonnées du candidat. Le candidat doit avoir confirmé son email.
3. Le candidat reçoit une notification dans son espace et un email. Dans la démonstration locale, les emails restent simulés et consultables dans le suivi existant.
4. Il peut refuser l’invitation, ou consulter l’offre puis choisir de postuler. Le consentement habituel de candidature reste obligatoire.
5. Seule cette candidature autorisée donne au recruteur concerné l’accès au profil identifié et aux coordonnées permises. Le profil reste anonyme pour les autres recruteurs. Les justificatifs restent privés ; aucune permission de CV n’est donnée par l’invitation ou la nouvelle candidature.
6. Les deux espaces affichent le suivi : attente, refus, candidature envoyée ou candidature retirée. Une offre fermée n’a plus de lien d’action pour postuler depuis l’invitation. Les invitations sont actualisées périodiquement.

Les profils privés ne peuvent pas recevoir de nouvelles invitations. Un refus ne révèle aucune identité. L’accès issu d’une candidature retirée est révoqué selon les autres consentements encore actifs. Le passage immédiat en privé reste disponible sans imposer de nouveaux justificatifs.

## Protection

Contrôles des rôles et des propriétaires, protection CSRF, unicité candidat/offre et réservation atomique des limites quotidiennes : 20 envois par recruteur et 5 invitations reçues par candidat. Les doublons ne déclenchent pas plusieurs emails. Les réponses de suivi ne contiennent ni nom, email, téléphone, genre, identité détaillée ou justificatif du candidat. Ce module est une invitation à une offre, pas une messagerie interne.

Les conditions et la politique de confidentialité décrivent ce fonctionnement et les trois niveaux.

## Vérification

47 tests API réussis, avec MongoDB local et comptes fictifs isolés. Le parcours de contact a été exécuté dans le navigateur : invitation, maintien de l’anonymat, consultation de l’offre, accord explicite, candidature et accès autorisé au seul recruteur concerné. La suite complète de 19 tests navigateur a réussi. Le démarrage Docker a réussi, avec API et MongoDB sains et frontend accessible. TypeScript, ESLint, Ruff et compilation Vite contrôlés.

La copie sur le PC Windows ne se met pas automatiquement à jour : les deux dossiers du site et de l’API doivent être actualisés depuis les branches V3 avant de relancer le lanceur local. Les volumes et configurations personnelles sont conservés.
