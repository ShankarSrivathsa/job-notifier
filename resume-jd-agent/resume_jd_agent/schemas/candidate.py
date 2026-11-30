from pydantic import BaseModel, ConfigDict, Field


class Education(BaseModel):
    degree: str | None = None
    specialization: str | None = None
    institution: str | None = None
    graduation_year: int | None = None
    cgpa: float | None = None


class Project(BaseModel):
    name: str
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)


class Experience(BaseModel):
    title: str
    organization: str | None = None
    description: str | None = None
    duration_months: int | None = None

class LeadershipActivity(BaseModel):
    title: str
    organization: str | None = None
    description: str | None = None
    duration_months: int | None = None


class CandidateProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = "local_candidate"
    education: list[Education] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    leadership_and_activities: list[LeadershipActivity] = Field(default_factory=list)

    # Maintain these manually; they may not appear in the resume.
    active_backlogs: int | None = None
    placement_restrictions: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    additional_notes: list[str] = Field(default_factory=list)

    resume_filename: str | None = None
    resume_sha256: str | None = None

class ResumeProfileExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    education: list[Education] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    leadership_and_activities: list[LeadershipActivity] = Field(default_factory=list)