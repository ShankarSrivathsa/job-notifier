import os
from google.adk.agents import Agent
from resume_jd_agent.agents.assessment import job_assessment_pipeline

root_agent = Agent(
    name="resume_jd_agent",
    model=os.getenv("ADK_MODEL", "gemini-2.5-flash"),
    description="Resume-aware job eligibility and matching assessment workflow.",
    instruction=(
        "You are the entry point for a resume-to-job assessment system. "
        "When asked to assess a job, delegate to job_assessment_pipeline. "
        "The pipeline loads the local candidate profile, retrieves the JD, "
        "extracts requirements, assesses eligibility, and evaluates fit. "
        "Do not invent candidate facts. Ask for a job URL or pasted JD if missing. "
        "Explain that assessments are decision support, not guarantees."
    ),
    sub_agents=[job_assessment_pipeline],
)
