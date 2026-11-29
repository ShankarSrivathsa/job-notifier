import os
from google.adk.agents import LlmAgent, SequentialAgent

from resume_jd_agent.schemas.job import JobRequirements
from resume_jd_agent.schemas.assessment import EligibilityAssessment, MatchAssessment
from resume_jd_agent.services.jd_retriever import retrieve_jd
from resume_jd_agent.services.profile_manager import load_candidate_profile


def get_candidate_profile() -> dict:
    return load_candidate_profile()


def get_job_description(url: str, fallback_description: str = "") -> dict:
    return retrieve_jd(url, fallback_description or None)


MODEL = os.getenv("ADK_MODEL", "gemini-2.5-flash")

intake_agent = LlmAgent(
    name="intake_agent",
    model=MODEL,
    description="Loads the candidate profile and retrieves the job description.",
    instruction=(
        "Prepare assessment inputs. Call get_candidate_profile to load the local "
        "candidate profile. Ask for a job URL if missing. Call get_job_description "
        "with the URL. If the user pasted a complete JD, pass it as "
        "fallback_description. Do not assess eligibility or matching. Never invent "
        "candidate facts or JD content. Confirm when intake is complete."
    ),
    tools=[get_candidate_profile, get_job_description],
    output_key="intake_confirmation",
)

jd_analyst = LlmAgent(
    name="jd_analyst",
    model=MODEL,
    description="Extracts structured requirements from the retrieved JD.",
    instruction=(
        "Analyze the job description retrieved during intake. Intake details: "
        "{intake_confirmation}. Extract required versus preferred qualifications. "
        "Do not infer restrictions unless stated. Put ambiguous or missing "
        "information in uncertainties. Preserve source evidence. Return only "
        "the requested structured output."
    ),
    output_schema=JobRequirements,
    output_key="job_requirements",
)

eligibility_agent = LlmAgent(
    name="eligibility_agent",
    model=MODEL,
    description="Assesses candidate eligibility against mandatory JD requirements.",
    instruction=(
        "Assess the candidate against these extracted job requirements: "
        "{job_requirements}. The candidate profile was loaded during intake: "
        "{intake_confirmation}. Return eligible, ineligible, or "
        "uncertain. Every decision needs evidence. Missing candidate facts are "
        "unknown, not failures. Never invent CGPA, backlog status, graduation year, "
        "experience, or restrictions. Skill similarity cannot override a mandatory "
        "eligibility condition. Return only the requested structured output."
    ),
    output_schema=EligibilityAssessment,
    output_key="eligibility_assessment",
)

matching_agent = LlmAgent(
    name="matching_agent",
    model=MODEL,
    description="Evaluates candidate skills and projects against the JD.",
    instruction=(
        "Evaluate candidate skills, projects, education, and experience against "
        "these job requirements: {job_requirements}. The candidate profile was "
        "loaded during intake: {intake_confirmation}. Use only profile evidence. "
        "Distinguish direct matches "
        "from transferable skills. Do not claim skills merely because they appear "
        "in the JD. Give a reasoned 0-100 fit score; explain the scoring. This is "
        "not a hiring probability. Return only the requested structured output."
    ),
    output_schema=MatchAssessment,
    output_key="match_assessment",
)

job_assessment_pipeline = SequentialAgent(
    name="job_assessment_pipeline",
    description="Sequential JD analysis, eligibility assessment, and resume matching.",
    sub_agents=[intake_agent, jd_analyst, eligibility_agent, matching_agent],
)
