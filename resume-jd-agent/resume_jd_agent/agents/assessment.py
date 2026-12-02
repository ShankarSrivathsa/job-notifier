import os
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from google.adk.models import LiteLlm
from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event

from resume_jd_agent.schemas.job import JobRequirements
from resume_jd_agent.schemas.assessment import EligibilityAssessment, MatchAssessment
from resume_jd_agent.services.jd_retriever import retrieve_jd
from resume_jd_agent.services.profile_manager import load_candidate_profile
from google.adk.tools import ToolContext

def get_candidate_profile(tool_context: ToolContext) -> dict:
    """Load and store the candidate profile for this assessment."""
    profile = load_candidate_profile()

    tool_context.state["temp:candidate_profile"] = profile

    return {
        "status": "success",
        "candidate_profile": profile,
    }


def get_job_description(
    url: str,
    tool_context: ToolContext,
    fallback_description: str = "",
) -> dict:
    """Retrieve or accept and store the job description."""

    try:
        if fallback_description.strip():
            jd = fallback_description.strip()

        elif url.strip():
            jd = retrieve_jd(url)

        else:
            return {
                "status": "missing_input",
                "message": "Provide a job URL or paste the job description."
            }

        tool_context.state["temp:job_description"] = jd

        return {
            "status": "success",
            "job_description": jd,
        }

    except ValueError as exc:
        tool_context.state["temp:job_description"] = None

        return {
            "status": "retrieval_failed",
            "message": str(exc),
            "instruction": "Ask the user to paste the complete job description."
        }


MODEL = os.getenv("ADK_MODEL", "groq/openai/gpt-oss-120b")

intake_agent = LlmAgent(
    name="intake_agent",
    model=MODEL,
    description="Loads the candidate profile and retrieves the job description.",
    instruction=(
        "Prepare the assessment inputs."

        "Load the candidate profile using get_candidate_profile."

        "2. Accept either:"
        "- A job posting URL, or"
        "- A complete job description pasted directly by the user."

        "3. If the user provides a URL:"
        "- Call get_job_description with the URL."
        "- If retrieval fails, ask the user to paste the full JD."

        "4. If the user directly pastes a JD:"
        "- Do not ask for a URL."
        "- Pass the pasted text as fallback_description to get_job_description."
        "- Pass an empty string for url."

        "5. Do not perform eligibility or matching assessments."
        "6. Confirm when both assessment inputs are loaded."
    ),
    tools=[get_candidate_profile, get_job_description],
    output_key="intake_confirmation",
)

jd_analyst = LlmAgent(
    name="jd_analyst",
    model=MODEL,
    description="Extracts structured requirements from the retrieved JD.",
    instruction=(
        "Analyze this retrieved job description: {temp:job_description}. "
        "Extract required versus preferred qualifications. "
        "Do not infer restrictions unless stated. Put ambiguous or missing "
        "information in uncertainties. Preserve source evidence. "
        "Return only the requested structured output."
    ),
    output_schema=JobRequirements,
    output_key="temp:job_requirements",
)

eligibility_agent = LlmAgent(
    name="eligibility_agent",
    model=MODEL,
    description="Assesses candidate eligibility against mandatory JD requirements.",
    instruction=(
        "Assess the candidate using this candidate profile: "
        "{temp:candidate_profile}. Compare it against these job requirements: "
        "{temp:job_requirements}. Return eligible, ineligible, or uncertain. "
        "Every decision needs evidence. Missing candidate facts are unknown, "
        "not failures. Never invent CGPA, backlog status, graduation year, "
        "experience, or restrictions. Skill similarity cannot override a "
        "mandatory eligibility condition. Return only the requested "
        "structured output."
    ),
    output_schema=EligibilityAssessment,
    output_key="temp:eligibility_assessment",
)

matching_agent = LlmAgent(
    name="matching_agent",
    model=MODEL,
    description="Evaluates candidate skills and projects against the JD.",
    instruction=(
        "Evaluate this candidate profile: {temp:candidate_profile}. "
        "Compare skills, projects, education, and experience against these "
        "job requirements: {temp:job_requirements}. Use only profile evidence. "
        "Distinguish direct matches from transferable skills. Do not claim "
        "skills merely because they appear in the JD. Give a reasoned 0-100 "
        "fit score; explain the scoring. This is not a hiring probability. "
        "Return only the requested structured output."
    ),
    output_schema=MatchAssessment,
    output_key="match_assessment",
)


class ConditionalAssessmentAgent(BaseAgent):
    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:

        # Run intake first.
        intake_agent = self.sub_agents[0]

        async with aclosing(intake_agent.run_async(ctx)) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return

        # Stop if JD retrieval failed.
        if not ctx.session.state.get("temp:job_description"):
            return

        # Continue with JD analysis and eligibility assessment.
        for sub_agent in self.sub_agents[1:3]:
            async with aclosing(sub_agent.run_async(ctx)) as agen:
                async for event in agen:
                    yield event

                    if ctx.should_pause_invocation(event):
                        return

        # Read the structured eligibility result.
        result = ctx.session.state.get("temp:eligibility_assessment")

        if isinstance(result, str):
            result = json.loads(result)

        if not isinstance(result, dict):
            raise ValueError("Invalid eligibility assessment output.")

        status = result.get("status")

        if status not in {"eligible", "ineligible", "uncertain"}:
            raise ValueError(f"Unexpected eligibility status: {status}")

        # Skip matching only when the candidate is ineligible.
        if status == "ineligible":
            return

        # Run matching for eligible or uncertain candidates.
        matching_agent = self.sub_agents[3]

        async with aclosing(matching_agent.run_async(ctx)) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return


job_assessment_pipeline = ConditionalAssessmentAgent(
    name="job_assessment_pipeline",
    description=(
        "Runs JD analysis and eligibility assessment, then performs "
        "resume matching only when the candidate is eligible or uncertain."
    ),
    sub_agents=[
        intake_agent,
        jd_analyst,
        eligibility_agent,
        matching_agent,
    ],
)
