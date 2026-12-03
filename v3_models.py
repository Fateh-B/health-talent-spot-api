from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from catalog import normalized
from locations import WILAYAS, canonical_commune
import unicodedata
from datetime import date

Short = Annotated[str, Field(min_length=1, max_length=120)]
Ids = Annotated[list[Short], Field(max_length=60)]
Contract = Literal["CDI", "CDD", "REMPLACEMENT_PONCTUEL", "STAGE"]


def professional_text(value):
    if isinstance(value, str):
        if any(
            (
                unicodedata.category(c).startswith("L")
                and "LATIN" not in unicodedata.name(c, "")
            )
            or "ARABIC" in unicodedata.name(c, "")
            or unicodedata.category(c) == "Cf"
            or (unicodedata.category(c) == "Cc" and c not in "\n\r\t")
            for c in value
        ):
            raise ValueError(
                "Veuillez saisir les informations professionnelles en caractères latins (français)"
            )
        return value.strip()
    if isinstance(value, dict):
        return {k: professional_text(v) for k, v in value.items()}
    if isinstance(value, list):
        return [professional_text(v) for v in value]
    return value


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def latin_information(cls, values):
        return professional_text(values)

    @model_validator(mode="after")
    def commune_in_wilaya(self):
        if getattr(self, "professionId", None) == "medecin" and not getattr(
            self, "specialtyId", ""
        ):
            raise ValueError(
                "Sélectionnez une spécialité médicale, ou Médecine générale"
            )
        if hasattr(self, "commune") and hasattr(self, "location"):
            self.commune = canonical_commune(
                self.location,
                self.commune,
                type(self).__name__ in ("Establishment", "Job", "Experience"),
            )
        return self

    @field_validator("location", check_fields=False)
    @classmethod
    def valid_location(cls, value):
        choices = {normalized(w): w for w in WILAYAS}
        if normalized(value) not in choices:
            raise ValueError("Choisissez une wilaya algérienne")
        return choices[normalized(value)]

    @field_validator("name", "title", check_fields=False)
    @classmethod
    def not_blank(cls, value):
        if len(value.strip()) < 2:
            raise ValueError("Deux caractères minimum")
        return value.strip()


class Experience(Model):
    position: str = Field(min_length=2, max_length=120)
    company: str = Field(min_length=2, max_length=120)
    location: str = Field(min_length=2, max_length=100)
    commune: str = Field(min_length=2, max_length=100)
    address: str = Field(min_length=5, max_length=300)
    establishmentProfileId: str = Field(default="", max_length=24)
    startDate: str
    endDate: str = ""
    current: bool = False
    period: str = Field(default="", max_length=100)
    description: str = Field(min_length=10, max_length=1000)

    @model_validator(mode="after")
    def dates(self):
        start = date.fromisoformat(self.startDate)
        if start > date.today():
            raise ValueError("La date de début d’expérience ne peut être future")
        if self.current:
            self.endDate = ""
        elif (
            not self.endDate
            or date.fromisoformat(self.endDate) < start
            or date.fromisoformat(self.endDate) > date.today()
        ):
            raise ValueError("Dates de l’expérience invalides")
        self.period = (
            self.startDate + " — " + ("À ce jour" if self.current else self.endDate)
        )
        return self


def capitalize_names(value):
    return " ".join(word[:1].upper() + word[1:] for word in value.split())


class Profile(Model):
    birthName: str = Field(min_length=1, max_length=80)
    usageName: str = Field(default="", max_length=80)
    givenNames: str = Field(min_length=1, max_length=80)
    gender: Literal["HOMME", "FEMME"]
    otherQualification: str = Field(default="", max_length=200)
    diplomaIds: list[str] = Field(min_length=1, max_length=20)

    @field_validator("birthName", "usageName", "givenNames")
    @classmethod
    def capitalized_names(cls, value):
        return capitalize_names(value)

    name: str = Field(default="Profil", min_length=2, max_length=120)
    professionId: Short
    specialtyId: str = Field(default="", max_length=120)
    establishmentIds: Ids = []
    qualificationIds: Ids = []
    location: str = Field(min_length=2, max_length=100)
    commune: str = Field(default="", max_length=100)
    mobileWilayas: list[Short] = Field(default=[], max_length=69)
    nationalMobility: bool = False
    experienceYears: float = Field(default=0, ge=0, le=70)
    experience: str = Field(min_length=2, max_length=120)
    availability: str = Field(default="", max_length=120)
    availableFrom: str = Field(min_length=10, max_length=10)
    contracts: list[Contract] = Field(default=[], max_length=6)
    salaryExpectation: int = Field(gt=0, le=10000000)
    phone: str = Field(min_length=8, max_length=30)
    about: str = Field(default="", max_length=4000)
    skills: Ids = []
    education: str = Field(default="", max_length=2000)
    languages: str = Field(default="", max_length=200)
    professionalExperiences: list[Experience] = Field(default=[], max_length=20)
    visibility: Literal["PRIVATE", "ANONYMOUS", "VERIFIED"] = "PRIVATE"
    publicPreview: bool = False
    allowCV: bool = False
    allowContact: bool = False
    emailAlerts: bool = False
    country: Literal["DZ"] = "DZ"

    @model_validator(mode="after")
    def complete(self):
        self.name = f"{self.givenNames} {self.usageName or self.birthName}"
        if len(self.name) > 120:
            raise ValueError(
                "Le nom d’affichage doit contenir au maximum 120 caractères"
            )
        if not self.qualificationIds:
            raise ValueError(
                "Sélectionnez au moins un diplôme ou une autorisation, ou Autre"
            )
        if (
            "OTHER" in self.qualificationIds
            and len(self.otherQualification.strip()) < 2
        ):
            raise ValueError("Précisez le diplôme Autre")
        if self.publicPreview and self.visibility == "PRIVATE":
            raise ValueError(
                "Un profil privé ne peut pas avoir d’aperçu public ; choisissez une visibilité anonyme ou identifiée si vous souhaitez cet aperçu"
            )
        if not self.establishmentIds or not self.contracts or not self.skills:
            raise ValueError(
                "Renseignez les établissements recherchés, contrats et compétences"
            )
        if self.experienceYears > 0 and not self.professionalExperiences:
            raise ValueError("Ajoutez au moins une expérience professionnelle")
        return self

    @field_validator("availableFrom")
    @classmethod
    def date_value(cls, value):
        if value:
            from datetime import date

            date.fromisoformat(value)
        return value

    @field_validator("mobileWilayas")
    @classmethod
    def wilayas(cls, values):
        if any(v not in WILAYAS for v in values):
            raise ValueError("Wilaya de mobilité invalide")
        return list(dict.fromkeys(values))


class Establishment(Model):
    name: str = Field(min_length=2, max_length=120)
    establishmentId: Short
    location: str = Field(min_length=2, max_length=100)
    commune: str = Field(min_length=2, max_length=100)
    address: str = Field(min_length=5, max_length=300)
    phone: str = Field(min_length=8, max_length=30)
    registrationNumber: str = Field(min_length=3, max_length=100)
    about: str = Field(min_length=10, max_length=4000)
    country: Literal["DZ"] = "DZ"


class Job(Model):
    title: str = Field(min_length=2, max_length=160)
    establishmentId: Short
    professionId: Short
    specialtyId: str = Field(default="", max_length=120)
    qualificationIds: Ids = []
    location: str = Field(min_length=2, max_length=100)
    commune: str = Field(min_length=2, max_length=100)
    contractType: Contract
    salary: int = Field(gt=0, le=10000000)
    salaryPeriod: Literal["MOIS", "JOUR", "HEURE", "NUIT"]
    experienceLevel: Literal["DEBUTANT", "INTERMEDIAIRE", "EXPERIMENTE"]
    minimumExperience: float = Field(default=0, ge=0, le=70)
    startDate: str = Field(min_length=10, max_length=10)
    description: str = Field(min_length=30, max_length=10000)
    requiredSkills: str = Field(min_length=5, max_length=3000)
    urgent: bool = False
    status: Literal["DRAFT", "OPEN"] = "OPEN"
    country: Literal["DZ"] = "DZ"

    @field_validator("startDate")
    @classmethod
    def date_value(cls, value):
        if value:
            from datetime import date

            date.fromisoformat(value)
        return value


class ContactInvitation(Model):
    jobId: str = Field(pattern=r"^[0-9a-fA-F]{24}$")


class Application(Model):
    message: str = Field(default="", max_length=3000)
    consentToShare: bool


class ApplicationStatus(Model):
    status: Literal["EN_REVUE", "ENTRETIEN", "ACCEPTEE", "REFUSEE"]


class JobStatus(Model):
    status: Literal["OPEN", "SUSPENDED", "CLOSED", "DRAFT"]


class Review(Model):
    rating: int = Field(ge=1, le=5)
    body: str = Field(min_length=10, max_length=2000)


class Moderation(Model):
    status: Literal["APPROVED", "REJECTED"]
    reason: str = Field(min_length=5, max_length=1000)


class Report(Model):
    reason: str = Field(min_length=10, max_length=2000)


class Approval(Model):
    approved: bool


class QualificationVerification(Model):
    qualificationIds: Ids
    evidence: str = Field(min_length=10, max_length=1000)


class CatalogRow(Model):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{2,100}$")
    kind: Literal["establishment", "profession", "specialty", "qualification"]
    label: str = Field(min_length=2, max_length=120)
    establishmentIds: Ids = []
    professionIds: Ids = []
    requiredQualificationIds: Ids = []
    active: bool = True


class Erasure(Model):
    reason: str = Field(min_length=10, max_length=1000)
    confirm: Literal[True]
