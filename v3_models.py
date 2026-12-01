from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from catalog import normalized
from locations import WILAYAS

Short = Annotated[str, Field(min_length=1, max_length=120)]
Ids = Annotated[list[Short], Field(max_length=60)]
Contract = Literal[
    "CDI", "CDD", "REMPLACEMENT_PONCTUEL", "TEMPS_PARTIEL", "VACATION", "STAGE"
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")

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
    position: str = Field(max_length=120)
    company: str = Field(max_length=120)
    period: str = Field(max_length=100)
    description: str = Field(default="", max_length=1000)


class Profile(Model):
    name: str = Field(min_length=2, max_length=120)
    professionId: Short
    specialtyId: str = Field(default="", max_length=120)
    establishmentIds: Ids = []
    qualificationIds: Ids = []
    location: str = Field(min_length=2, max_length=100)
    commune: str = Field(default="", max_length=100)
    mobileWilayas: list[Short] = Field(default=[], max_length=58)
    nationalMobility: bool = False
    experienceYears: float = Field(default=0, ge=0, le=70)
    experience: str = Field(default="", max_length=120)
    availability: str = Field(default="", max_length=120)
    availableFrom: str = Field(default="", max_length=10)
    contracts: list[Contract] = Field(default=[], max_length=6)
    salaryExpectation: int | None = Field(default=None, ge=0, le=10000000)
    phone: str = Field(default="", max_length=30)
    about: str = Field(default="", max_length=4000)
    skills: Ids = []
    education: str = Field(default="", max_length=2000)
    languages: str = Field(default="", max_length=200)
    professionalExperiences: list[Experience] = Field(default=[], max_length=20)
    visibility: Literal["PRIVATE", "ANONYMOUS", "VERIFIED"] = "PRIVATE"
    allowCV: bool = False
    allowContact: bool = False
    emailAlerts: bool = False
    country: Literal["DZ"] = "DZ"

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
    about: str = Field(default="", max_length=4000)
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
    salaryPeriod: Literal["MOIS", "JOUR", "HEURE"] = "MOIS"
    experienceLevel: Literal["DEBUTANT", "INTERMEDIAIRE", "EXPERIMENTE"] = "DEBUTANT"
    minimumExperience: float = Field(default=0, ge=0, le=70)
    startDate: str = Field(default="", max_length=10)
    description: str = Field(min_length=30, max_length=10000)
    requiredSkills: str = Field(default="", max_length=3000)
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
