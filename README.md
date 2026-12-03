> Dernière révision : [offres, confidentialité et contact anonyme](docs/REVISION_2026-12-03_INVITATIONS.md).

> Validation du 3 décembre 2026 : voir [docs/REVISION_2026-12-03.md](docs/REVISION_2026-12-03.md) pour la finalisation des champs d’identité, des justificatifs et les tests.

# MedHire V3 — API de recrutement santé

Branche de travail : **develop/medhire-v3**, issue de **maintenance/officine-v2-clean**.
Ne modifier ni `main`, ni V2. Aucun import de données existantes n’est automatique.

## Démonstration complète

Placer frontend et API côte à côte. Docker Desktop ou Docker Compose :

```sh
docker compose -p medhire-v3-demo -f compose.dev.yml up --build -d
```

Ouvrir http://127.0.0.1:3000 sur ce même ordinateur. La base, le réseau et le volume
sont distincts des anciennes versions. MongoDB n’est pas exposée. Comptes fictifs
`candidat@example.test`, `officine@example.test`, `clinique@example.test`, mot de
passe `DemoMedHire42!`. Les emails restent dans MongoDB, collection `mail_outbox`.

Arrêt sans effacement : `docker compose -p medhire-v3-demo -f compose.dev.yml stop`.
Ne jamais utiliser ce compose de démonstration sur un hébergement public.

## Développement manuel

Python 3.12, MongoDB 8 locale sur 127.0.0.1:27019 exclusivement pour V3 :

```sh
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
docker run -d --name medhire-v3-mongo -p 127.0.0.1:27019:27017 -v medhire_v3_dev_data:/data/db mongo:8.0
cp .env.example .env
.venv/bin/python -c 'import secrets; print(secrets.token_hex(32))'
```

Remplacer le marqueur SESSION_SECRET dans `.env` par la valeur générée, puis :

```sh
.venv/bin/python scripts/seed_demo.py
.venv/bin/uvicorn main:app --host 127.0.0.1 --port 3100
```

`.env` reste hors Git. Le seed n’efface rien et refuse toute autre base que les
bases fictives V3 autorisées. Les tests utilisent une autre base aléatoire :

```sh
.venv/bin/ruff check .
.venv/bin/pytest -q
.venv/bin/pip check
```

## Administration

Production/préproduction : `python scripts/create_admin.py` dans l’environnement
API configuré. Mot de passe d’au moins 16 caractères et application TOTP requis.
L’inscription publique refuse le rôle administrateur. Ne jamais réutiliser les
identifiants de démonstration en préproduction.

Compte admin fictif local : `admin@example.test` / `DemoMedHire42!`.
Secret TOTP fictif **JBSWY3DPEHPK3PXP**, à ajouter dans une application de codes
pour tester **Accès administrateur**. Il n’existe que dans les bases de démo/test.

Voir [déploiement](DEPLOYMENT.md), [architecture/confidentialité](docs/MEDHIRE_V3.md)
et [validation](VALIDATION.md). L’audit Officine V2 conservé est historique.

## Révision après retours

Voir [les règles et la validation de la révision](docs/REVISION_2026-12-01.md). Les profils professionnels sont plus complets, le CV est généré depuis le profil et les publications sont soumises au quota/points. Ne pas importer de base réelle pour les essais.
