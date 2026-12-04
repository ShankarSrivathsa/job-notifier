
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from resume_jd_agent.schemas.job import JobRequirements


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement: str
    candidate_evidence: str | None = None
    source: Literal[
        "resume",
        "candidate_profile",
        "job_description",
        "not_found",
    ]
    assessment: Literal[
        "satisfied",
        "not_satisfied",
        "uncertain",
    ]


class EligibilityAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["eligible", "ineligible", "uncertain"]
    satisfied_conditions: list[str] = Field(default_factory=list)
    failed_conditions: list[str] = Field(default_factory=list)
    unknown_conditions: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    reasoning: str


class JDEligibilityAnalysis(EligibilityAssessment):
    """
    Combined output containing extracted job requirements
    and the candidate's eligibility assessment.
    """

    requirements: JobRequirements


class MatchAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    matched_skills: list[str] = Field(default_factory=list)
    missing_required_skills: list[str] = Field(default_factory=list)
    missing_preferred_skills: list[str] = Field(default_factory=list)
    transferable_skills: list[str] = Field(default_factory=list)
    relevant_projects: list[str] = Field(default_factory=list)
    experience_alignment: str
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    match_score: float = Field(ge=0, le=100)
    score_explanation: str
    evidence: list[str] = Field(default_factory=list)


class JobAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    eligibility: EligibilityAssessment
    matching: MatchAssessment | None = None
    recommendation: Literal[
        "strong_match",
        "potential_match",
        "weak_match",
        "not_eligible",
        "needs_review",
    ]

    @model_validator(mode="after")
    def check_recommendation(self):
        if (
            self.eligibility.status == "ineligible"
            and self.recommendation != "not_eligible"
        ):
            raise ValueError(
                "Ineligible candidates must receive not_eligible."
            )
        return self
