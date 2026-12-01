"""Matching hybride explicable : contraintes professionnelles + TF-IDF local.
Le score est un indice de rapprochement, jamais une probabilité ni une décision RH.
Aucun champ d'âge, genre, origine ou autre attribut protégé n'est utilisé.
"""

import math
import re
from collections import Counter
from catalog import normalized

STOP = {
    "de",
    "des",
    "du",
    "le",
    "la",
    "les",
    "et",
    "en",
    "un",
    "une",
    "pour",
    "avec",
    "au",
    "aux",
    "dans",
    "sur",
    "par",
    "a",
    "d",
    "l",
}


def tokens(text):
    return [
        t
        for t in re.findall(r"[a-z0-9]+", normalized(text))
        if len(t) > 2 and t not in STOP
    ]


def tfidf_similarity(left, right, corpus):
    docs = [set(tokens(t)) for t in [*corpus, left, right]]
    size = len(docs)

    def vector(text):
        counts = Counter(tokens(text))
        return {
            token: (1 + math.log(count))
            * (math.log((1 + size) / (1 + sum(token in doc for doc in docs))) + 1)
            for token, count in counts.items()
        }

    a, b = vector(left), vector(right)
    denominator = math.sqrt(
        sum(v * v for v in a.values()) * sum(v * v for v in b.values())
    )
    return (
        sum(v * b.get(t, 0) for t, v in a.items()) / denominator if denominator else 0
    )


def compare(profile, job, corpus=()):
    compatible = []
    differences = []
    blockers = []
    components = []
    if profile.get("professionId") != job.get("professionId"):
        blockers.append("Profession différente")
    if (
        profile.get("establishmentIds")
        and job.get("establishmentId") not in profile["establishmentIds"]
    ):
        blockers.append("Type d’établissement hors des préférences déclarées")
    required = set(job.get("qualificationIds", []))
    declared = set(profile.get("qualificationIds", []))
    verified = set(profile.get("verifiedQualificationIds", []))
    if required - declared:
        blockers.append("Qualification obligatoire non déclarée")
    if required - verified:
        blockers.append("Qualification obligatoire non vérifiée")
    if blockers:
        return {
            "eligible": False,
            "score": None,
            "compatible": [],
            "differences": blockers,
            "components": [],
            "method": "Règles professionnelles + TF-IDF local",
            "decision": "Vérification humaine nécessaire ; aucune candidature refusée automatiquement",
        }
    compatible.extend(
        ["Profession compatible", "Qualifications obligatoires vérifiées"]
        if required
        else ["Profession compatible"]
    )

    def criterion(label, weight, value, note):
        value = max(0, min(1, value))
        components.append(
            {
                "criterion": label,
                "weight": weight,
                "value": round(value, 4),
                "points": round(weight * value, 2),
            }
        )
        (compatible if value >= 0.99 else differences).append(note)

    criterion("Profession", 30, 1, "Même profession")
    if job.get("specialtyId"):
        criterion(
            "Spécialité",
            15,
            int(profile.get("specialtyId") == job["specialtyId"]),
            "Spécialité compatible"
            if profile.get("specialtyId") == job["specialtyId"]
            else "Spécialité différente ou non renseignée",
        )
    skills = " ".join(profile.get("skills", []))
    keywords = job.get("requiredSkills", "")
    if keywords.strip():
        similarity = tfidf_similarity(skills, keywords, corpus)
        common = sorted(set(tokens(skills)) & set(tokens(keywords)))
        criterion(
            "Compétences — similarité TF-IDF",
            20,
            similarity,
            "Compétences textuelles communes : "
            + (", ".join(common) or "aucune identifiée"),
        )
    minimum = job.get("minimumExperience", 0)
    if minimum:
        criterion(
            "Expérience",
            10,
            min(profile.get("experienceYears", 0) / minimum, 1),
            "Expérience suffisante"
            if profile.get("experienceYears", 0) >= minimum
            else "Expérience inférieure au niveau demandé",
        )
    local = profile.get("location") == job.get("location")
    mobile = profile.get("nationalMobility") or job.get("location") in profile.get(
        "mobileWilayas", []
    )
    criterion(
        "Localisation et mobilité",
        15,
        int(local or mobile),
        "Localisation ou mobilité compatible"
        if local or mobile
        else "Mobilité vers cette wilaya non déclarée",
    )
    contracts = profile.get("contracts", [])
    if contracts:
        criterion(
            "Contrat",
            5,
            int(job.get("contractType") in contracts),
            "Contrat souhaité"
            if job.get("contractType") in contracts
            else "Contrat différent des préférences",
        )
    if job.get("startDate"):
        start = profile.get("availableFrom")
        criterion(
            "Disponibilité",
            5,
            int(bool(start) and start <= job["startDate"]),
            "Disponibilité compatible"
            if start and start <= job["startDate"]
            else "Disponibilité à confirmer ou plus tardive",
        )
    if (
        profile.get("salaryExpectation") is not None
        and job.get("salaryPeriod") == "MOIS"
    ):
        expected = profile["salaryExpectation"]
        criterion(
            "Salaire",
            5,
            int(job.get("salary", 0) >= expected),
            "Salaire compatible"
            if job.get("salary", 0) >= expected
            else "Salaire inférieur aux attentes déclarées",
        )
    total = sum(c["weight"] for c in components)
    return {
        "eligible": True,
        "score": round(100 * sum(c["points"] for c in components) / total, 1)
        if total
        else 0,
        "compatible": compatible,
        "differences": differences,
        "components": components,
        "method": "Règles professionnelles + TF-IDF local",
        "decision": "Indice de rapprochement, pas une probabilité de réussite. Décision humaine uniquement.",
    }
