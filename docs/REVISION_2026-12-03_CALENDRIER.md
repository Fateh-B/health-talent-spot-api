# Calendrier de publication et anciennes offres fictives — 3 décembre 2026

Le calendrier de publication est rétabli dans le haut du détail, avec « Publié le » et la date réelle de publication. Le début souhaité est affiché séparément juste dessous, même si sa date manque. Le calendrier de publication ne dépend plus de startDate. La carte conserve la date de début près de son calendrier ; la ligne « Publié aujourd’hui / il y a X jours » retrouve une petite icône de calendrier.

La capture montrait une ancienne offre fictive sans date de début. Le démarrage de la démonstration complète uniquement ce champ manquant sur les offres de seed identifiées par leur compte fictif, établissement, titre, description, profession et salaire attendus. Le script reste réservé aux bases locales littérales de démonstration et de test. Aucune date déjà renseignée n’est remplacée, aucun historique de publication ou identifiant n’est modifié, aucune donnée réelle n’est supprimée.

Vérification : 3 tests Playwright ciblés réussis, avec contrôle des deux dates distinctes, du calendrier malgré une date de début absente, de la réparation de l’offre fictive et de la conservation d’une date saisie. Contrôles de disposition sur ordinateur et mobile. TypeScript, ESLint, Ruff et compilation réussis.

Changements enregistrés uniquement sur develop/medhire-v3. main et maintenance/officine-v2-clean conservées. Pour voir la correction sur Windows, actualiser les deux dossiers du site et de l’API puis relancer le lanceur Docker habituel, sans supprimer les volumes.
