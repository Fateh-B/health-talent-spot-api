"""Catalogue initial non destructif ; toutes les lignes sont administrables dans MongoDB."""

import unicodedata


def normalized(value):
    return (
        "".join(
            c
            for c in unicodedata.normalize(
                "NFD", str(value or "").replace("’", "'").replace("_", " ")
            )
            if not unicodedata.combining(c)
        )
        .casefold()
        .strip()
    )


def defaults():
    establishments = [
        ("OFFICINE", "Pharmacie d’officine"),
        ("CABINET_MEDICAL", "Cabinet médical"),
        ("CABINET_DENTAIRE", "Cabinet dentaire"),
        ("CABINET_KINESITHERAPIE", "Cabinet de kinésithérapie"),
        ("LABORATOIRE_ANALYSES", "Laboratoire d’analyses médicales"),
        ("LABORATOIRE_ANATOMOPATHOLOGIE", "Laboratoire d’anatomopathologie"),
        ("CENTRE_IMAGERIE", "Centre d’imagerie médicale"),
        ("CLINIQUE", "Clinique"),
        ("CENTRE_SOINS", "Centre de soins"),
        ("AUTRE_SANTE", "Autre structure de santé"),
    ]
    result = [
        {"id": i, "kind": "establishment", "label": label}
        for i, label in establishments
    ]
    qualifications = [
        ("doctorat-medecine", "Doctorat en médecine"),
        ("doctorat-pharmacie", "Doctorat en pharmacie"),
        ("doctorat-dentaire", "Doctorat en chirurgie dentaire"),
        ("autorisation-exercice", "Autorisation professionnelle d’exercice"),
        ("diplome-infirmier", "Diplôme d’infirmier"),
        ("diplome-sage-femme", "Diplôme de sage-femme"),
        ("diplome-laboratoire", "Diplôme de technicien de laboratoire"),
        ("diplome-aide-soignant", "Diplôme d’aide-soignant"),
        ("diplome-kinesitherapie", "Diplôme de kinésithérapie"),
        ("diplome-preparateur", "Diplôme de préparateur en pharmacie"),
        ("diplome-biologie", "Diplôme habilitant à la biologie médicale"),
        ("diplome-imagerie", "Diplôme de manipulation en imagerie médicale"),
    ]
    result += [
        {"id": i, "kind": "qualification", "label": label}
        for i, label in qualifications
    ]
    professions = [
        (
            "medecin",
            "Médecin",
            [
                "CABINET_MEDICAL",
                "CLINIQUE",
                "CENTRE_SOINS",
                "CENTRE_IMAGERIE",
                "LABORATOIRE_ANATOMOPATHOLOGIE",
            ],
            ["doctorat-medecine", "autorisation-exercice"],
        ),
        (
            "pharmacien",
            "Pharmacien",
            ["OFFICINE", "CLINIQUE"],
            ["doctorat-pharmacie", "autorisation-exercice"],
        ),
        (
            "chirurgien-dentiste",
            "Chirurgien-dentiste",
            ["CABINET_DENTAIRE", "CLINIQUE"],
            ["doctorat-dentaire", "autorisation-exercice"],
        ),
        (
            "biologiste",
            "Biologiste",
            ["LABORATOIRE_ANALYSES", "LABORATOIRE_ANATOMOPATHOLOGIE", "CLINIQUE"],
            ["diplome-biologie", "autorisation-exercice"],
        ),
        (
            "infirmier",
            "Infirmier",
            ["CLINIQUE", "CABINET_MEDICAL", "CENTRE_SOINS"],
            ["diplome-infirmier", "autorisation-exercice"],
        ),
        (
            "kinesitherapeute",
            "Kinésithérapeute",
            ["CABINET_KINESITHERAPIE", "CLINIQUE", "CENTRE_SOINS"],
            ["diplome-kinesitherapie", "autorisation-exercice"],
        ),
        (
            "preparateur",
            "Préparateur en pharmacie",
            ["OFFICINE", "CLINIQUE"],
            ["diplome-preparateur"],
        ),
        ("vendeur-pharmacie", "Vendeur en pharmacie", ["OFFICINE"], []),
        ("secretaire-medical", "Secrétaire médical", [], []),
        (
            "technicien-laboratoire",
            "Technicien de laboratoire",
            ["LABORATOIRE_ANALYSES", "LABORATOIRE_ANATOMOPATHOLOGIE", "CLINIQUE"],
            ["diplome-laboratoire"],
        ),
        (
            "manipulateur-imagerie",
            "Manipulateur en imagerie médicale",
            ["CENTRE_IMAGERIE", "CLINIQUE"],
            ["diplome-imagerie", "autorisation-exercice"],
        ),
        (
            "aide-soignant",
            "Aide-soignant",
            ["CLINIQUE", "CENTRE_SOINS"],
            ["diplome-aide-soignant"],
        ),
        (
            "assistant-dentaire",
            "Assistant dentaire",
            ["CABINET_DENTAIRE", "CLINIQUE"],
            [],
        ),
        (
            "sage-femme",
            "Sage-femme",
            ["CLINIQUE", "CENTRE_SOINS"],
            ["diplome-sage-femme", "autorisation-exercice"],
        ),
        ("accueil", "Agent d’accueil", [], []),
        ("gestionnaire", "Gestionnaire", [], []),
        ("entretien", "Agent d’entretien", [], []),
        ("technicien-biomedical", "Technicien biomédical", [], []),
        (
            "orthophoniste",
            "Orthophoniste",
            ["CABINET_MEDICAL", "CENTRE_SOINS", "CLINIQUE"],
            [],
        ),
        (
            "psychologue",
            "Psychologue",
            ["CABINET_MEDICAL", "CENTRE_SOINS", "CLINIQUE"],
            [],
        ),
    ]
    result += [
        {
            "id": i,
            "kind": "profession",
            "label": label,
            "establishmentIds": est,
            "requiredQualificationIds": q,
        }
        for i, label, est, q in professions
    ]
    specialties = [
        ("cardiologie", "Cardiologie", ["medecin"]),
        ("dermatologie", "Dermatologie", ["medecin"]),
        ("pediatrie", "Pédiatrie", ["medecin"]),
        ("medecine-generale", "Médecine générale", ["medecin"]),
        (
            "anatomopathologie",
            "Anatomopathologie",
            ["medecin", "biologiste", "technicien-laboratoire"],
        ),
        (
            "hematologie",
            "Hématologie",
            ["medecin", "biologiste", "technicien-laboratoire"],
        ),
        ("radiologie", "Radiologie", ["medecin", "manipulateur-imagerie"]),
        ("orthodontie", "Orthodontie", ["chirurgien-dentiste"]),
        (
            "pharmacie-officine",
            "Pharmacie d’officine",
            ["pharmacien", "preparateur", "vendeur-pharmacie"],
        ),
        ("microbiologie", "Microbiologie", ["biologiste", "technicien-laboratoire"]),
        (
            "kinesitherapie-respiratoire",
            "Kinésithérapie respiratoire",
            ["kinesitherapeute"],
        ),
        ("soins-generaux", "Soins généraux", ["infirmier", "aide-soignant"]),
    ]
    specialties += [
        ("pneumo-phtisiologie", "Pneumo-phtisiologie", ["medecin"]),
        ("endocrinologie", "Endocrinologie", ["medecin"]),
        ("gastro-enterologie", "Gastro-entérologie", ["medecin"]),
        ("diabetologie", "Diabétologie", ["medecin"]),
        ("traumatologie", "Traumatologie", ["medecin"]),
        ("allergologie", "Allergologie", ["medecin"]),
        ("anesthesie-reanimation", "Anesthésie-réanimation", ["medecin"]),
        ("biochimie", "Biochimie", ["medecin"]),
        ("chirurgie-generale", "Chirurgie générale", ["medecin"]),
        ("chirurgie-cardiaque", "Chirurgie cardiaque", ["medecin"]),
        ("chirurgie-pediatrique", "Chirurgie pédiatrique", ["medecin"]),
        ("chirurgie-plastique", "Chirurgie plastique et réparatrice", ["medecin"]),
        ("chirurgie-thoracique", "Chirurgie thoracique", ["medecin"]),
        ("chirurgie-vasculaire", "Chirurgie vasculaire", ["medecin"]),
        ("chirurgie-maxillo-faciale", "Chirurgie maxillo-faciale", ["medecin"]),
        ("epidemiologie", "Épidémiologie et médecine préventive", ["medecin"]),
        ("genetique", "Génétique médicale", ["medecin"]),
        ("geriatrie", "Gériatrie", ["medecin"]),
        ("gynecologie-obstetrique", "Gynécologie-obstétrique", ["medecin"]),
        ("immunologie", "Immunologie", ["medecin"]),
        ("infectiologie", "Maladies infectieuses", ["medecin"]),
        ("medecine-interne", "Médecine interne", ["medecin"]),
        ("medecine-legale", "Médecine légale", ["medecin"]),
        ("medecine-nucleaire", "Médecine nucléaire", ["medecin"]),
        ("medecine-physique", "Médecine physique et réadaptation", ["medecin"]),
        ("medecine-travail", "Médecine du travail", ["medecin"]),
        ("medecine-sport", "Médecine du sport", ["medecin"]),
        ("nephrologie", "Néphrologie", ["medecin"]),
        ("neurologie", "Neurologie", ["medecin"]),
        ("neurochirurgie", "Neurochirurgie", ["medecin"]),
        ("oncologie", "Oncologie médicale", ["medecin"]),
        ("ophtalmologie", "Ophtalmologie", ["medecin"]),
        ("orl", "Oto-rhino-laryngologie", ["medecin"]),
        ("orthopedie", "Orthopédie", ["medecin"]),
        ("parasitologie", "Parasitologie et mycologie", ["medecin"]),
        ("pedopsychiatrie", "Pédopsychiatrie", ["medecin"]),
        ("physiologie", "Physiologie", ["medecin"]),
        ("psychiatrie", "Psychiatrie", ["medecin"]),
        ("radiotherapie", "Radiothérapie", ["medecin"]),
        ("rhumatologie", "Rhumatologie", ["medecin"]),
        ("toxicologie", "Toxicologie", ["medecin"]),
        ("urgences", "Médecine d’urgence", ["medecin"]),
        ("urologie", "Urologie", ["medecin"]),
        ("virologie", "Virologie", ["medecin"]),
        ("reanimation-medicale", "Réanimation médicale", ["medecin"]),
        ("pharmacologie", "Pharmacologie", ["medecin"]),
    ]
    specialties += [
        ("anatomie", "Anatomie", ["medecin"]),
        (
            "histologie-embryologie",
            "Histologie et embryologie",
            ["medecin", "biologiste"],
        ),
        ("biophysique", "Biophysique", ["medecin", "pharmacien", "biologiste"]),
        (
            "bacteriologie",
            "Bactériologie",
            ["medecin", "pharmacien", "biologiste", "technicien-laboratoire"],
        ),
        ("nutrition", "Nutrition médicale", ["medecin"]),
        (
            "hygiene-hospitaliere",
            "Hygiène hospitalière",
            ["medecin", "pharmacien", "infirmier"],
        ),
        ("pharmacie-hospitaliere", "Pharmacie hospitalière", ["pharmacien"]),
        ("pharmacie-clinique", "Pharmacie clinique", ["pharmacien"]),
        ("pharmacie-galenique", "Pharmacie galénique", ["pharmacien"]),
        ("pharmacognosie", "Pharmacognosie", ["pharmacien"]),
        ("pedodontie", "Pédodontie", ["chirurgien-dentiste"]),
        ("parodontologie", "Parodontologie", ["chirurgien-dentiste"]),
        (
            "endodontie",
            "Odontologie conservatrice et endodontie",
            ["chirurgien-dentiste"],
        ),
        ("prothese-dentaire", "Prothèse dentaire", ["chirurgien-dentiste"]),
        (
            "chirurgie-buccale",
            "Pathologie et chirurgie buccales",
            ["chirurgien-dentiste"],
        ),
        ("reeducation-neurologique", "Rééducation neurologique", ["kinesitherapeute"]),
        ("reeducation-sportive", "Rééducation sportive", ["kinesitherapeute"]),
    ]
    result += [
        {"id": i, "kind": "specialty", "label": label, "professionIds": profs}
        for i, label, profs in specialties
    ]
    return [{**row, "active": True} for row in result]
