// Création initiale uniquement. Aucun effacement, aucune migration d'une base existante.
const database = db.getSiblingDB('medhire_v3_staging');
const password = process.env.STAGING_DB_PASSWORD;
if (!password) throw new Error('STAGING_DB_PASSWORD requis pour initialiser le compte applicatif');
database.createUser({user:'medhire_v3_app',pwd:password,roles:[{role:'readWrite',db:'medhire_v3_staging'}]});
