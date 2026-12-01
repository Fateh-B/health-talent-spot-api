"""Référentiel géographique local, versionné et attribué dans docs/GEOGRAPHY.md."""

import json
from pathlib import Path
from catalog import normalized

GEOGRAPHY = json.loads(Path(__file__).with_name("geography.json").read_text())[
    "wilayas"
]
WILAYAS = [w["name"] for w in GEOGRAPHY]


def canonical_commune(location, commune, required=False):
    if not commune and not required:
        return ""
    row = next(
        (w for w in GEOGRAPHY if normalized(w["name"]) == normalized(location)), None
    )
    found = (
        next(
            (
                c["name"]
                for c in row["communes"]
                if normalized(c["name"]) == normalized(commune)
            ),
            None,
        )
        if row
        else None
    )
    if not found:
        raise ValueError("Sélectionnez une commune de la wilaya choisie")
    return found
