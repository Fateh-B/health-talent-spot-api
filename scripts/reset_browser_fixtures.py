"""Réinitialise exclusivement la base jetable littérale V3 du navigateur."""

import os
import runpy
from pymongo import MongoClient

uri = "mongodb://127.0.0.1:27019"
name = "medhire_v3_test_browser"
db = MongoClient(uri)[name]
# Base réservée aux tests automatisés, jamais une configuration utilisateur.
for collection in db.list_collection_names():
    db[collection].delete_many({})
os.environ.update(
    APP_ENV="test",
    MONGODB_URI=uri,
    MONGODB_DB=name,
    SESSION_SECRET="browser-test-only-" + ("x" * 48),
    MAIL_MODE="local",
    FRONTEND_ORIGINS="http://127.0.0.1:3000",
    PUBLIC_FRONTEND_URL="http://127.0.0.1:3000",
    COOKIE_SECURE="false",
)
runpy.run_path(
    __file__.replace("reset_browser_fixtures.py", "seed_demo.py"), run_name="__main__"
)
