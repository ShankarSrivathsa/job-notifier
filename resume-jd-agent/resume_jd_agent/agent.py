import os
from google.adk.agents import Agent
from resume_jd_agent.agents.assessment import job_assessment_pipeline

root_agent = Agent(
    name="resume_jd_agent",
    model=os.getenv("ADK_MODEL", "groq/openai/gpt-oss-120b"),
    description="Resume-aware job eligibility and matching assessment workflow.",
    instruction=(
        "You are the entry point for a resume-to-job assessment system. "
        "When a user requests a job assessment, first obtain a job URL or "
        "a pasted job description if neither has been provided. "
        "Do not launch the assessment pipeline until the job information "
        "is available. Once available, delegate to job_assessment_pipeline. "
        "The pipeline loads the local candidate profile, retrieves the JD, "
        "extracts requirements, assesses eligibility, and evaluates fit. "
        "Do not invent candidate facts or job requirements. "
        "Explain that assessments are decision support, not guarantees."
    ),
    sub_agents=[job_assessment_pipeline],
)
