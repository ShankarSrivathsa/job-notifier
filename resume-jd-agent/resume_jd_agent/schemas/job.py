from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field


class JobPosting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    company: str
    location: str = "Not specified"
    is_remote: bool = False
    url: str = ""
    description: str = Field(min_length=1)
    source: str
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExperienceRequirement(BaseModel):
    minimum_years: float | None = None
    maximum_years: float | None = None
    description: str | None = None
    is_mandatory: bool = False


class JobRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_title: str
    company: str | None = None
    role_category: str
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    education_requirements: list[str] = Field(default_factory=list)
    experience: list[ExperienceRequirement] = Field(default_factory=list)
    graduation_years: list[int] = Field(default_factory=list)
    location: str | None = None
    work_mode: str | None = None
    mandatory_conditions: list[str] = Field(default_factory=list)
    preferred_conditions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    source_evidence: list[str] = Field(default_factory=list)
