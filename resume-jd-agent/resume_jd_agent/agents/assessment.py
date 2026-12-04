import os
import json

from collections.abc import AsyncGenerator
from contextlib import aclosing

from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.adk.tools import ToolContext

from resume_jd_agent.schemas.assessment import (
    EligibilityAssessment,
    JDEligibilityAnalysis,
    MatchAssessment,
)

from resume_jd_agent.services.jd_retriever import retrieve_jd
from resume_jd_agent.services.profile_manager import load_candidate_profile


# ---------------------------------------------------------
# Assessment input tools
# ---------------------------------------------------------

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
    """Use supplied JD text unless it appears truncated; then try the URL."""

    fallback = (fallback_description or "").strip()
    job_url = (url or "").strip()

    looks_truncated = bool(
        fallback and (
            fallback.endswith(("…", "..."))
            or "[description truncated]" in fallback.lower()
        )
    )

    warning = ""

    try:
        if fallback and not looks_truncated:
            jd = fallback
            source = "provided_description"

        elif job_url:
            try:
                jd = retrieve_jd(job_url)
                source = "job_url"

            except ValueError as exc:
                if not fallback:
                    raise

                jd = fallback
                source = "truncated_fallback"

                warning = (
                    "The supplied job-board description appears truncated, "
                    "and full-page retrieval failed. Assess only requirements "
                    "explicitly visible in the available text; treat omitted "
                    f"details as unknown. Retrieval error: {exc}"
                )

        elif fallback:
            jd = fallback
            source = "provided_description"

            if looks_truncated:
                warning = (
                    "The supplied job description appears truncated and no URL "
                    "was available to retrieve the complete posting. Treat "
                    "requirements not visible in the text as unknown."
                )

        else:
            return {
                "status": "missing_input",
                "message": "Provide a job URL or paste the job description.",
            }

        tool_context.state["temp:job_description"] = jd
        tool_context.state["temp:job_description_warning"] = warning

        return {
            "status": "success",
            "source": source,
            "job_description": jd,
            "warning": warning or None,
        }

    except ValueError as exc:
        tool_context.state["temp:job_description"] = None
        tool_context.state["temp:job_description_warning"] = str(exc)

        return {
            "status": "retrieval_failed",
            "message": str(exc),
            "instruction": "Ask for the complete job description.",
        }


# ---------------------------------------------------------
# Model configuration
# ---------------------------------------------------------

MODEL = os.getenv(
    "ADK_MODEL",
    "groq/openai/gpt-oss-120b",
)


# ---------------------------------------------------------
# Agent 1: Intake
# ---------------------------------------------------------

intake_agent = LlmAgent(
    name="intake_agent",
    model=MODEL,
    description=(
        "Loads the candidate profile and retrieves "
        "the job description."
    ),
    instruction=(
        "Prepare the assessment inputs.\n\n"

        "1. Load the candidate profile using "
        "get_candidate_profile.\n\n"

        "2. Accept either:\n"
        "- A job posting URL, or\n"
        "- A complete job description pasted directly "
        "by the user.\n\n"

        "3. If both a job URL and description text are provided:\n"
        "- Call get_job_description with the actual URL and the "
        "description as fallback_description.\n"
        "- The tool will use the supplied text unless it appears "
        "truncated, in which case it will try the URL.\n\n"

        "4. If only a job URL is provided:\n"
        "- Call get_job_description with the URL.\n"
        "- If retrieval fails, ask for the complete JD.\n\n"

        "5. If only JD text is provided:\n"
        "- Pass it as fallback_description and use an empty URL.\n\n"

        "6. Do not perform eligibility or matching assessments.\n\n"
        "7. Confirm when both assessment inputs are loaded."
    ),
    tools=[
        get_candidate_profile,
        get_job_description,
    ],
    output_key="intake_confirmation",
)


# ---------------------------------------------------------
# Agent 2: Combined JD analysis + eligibility
# ---------------------------------------------------------

eligibility_agent = LlmAgent(
    name="eligibility_agent",
    model=MODEL,
    description=(
        "Extracts job requirements and assesses "
        "candidate eligibility in one analysis."
    ),
    instruction=(
        "Analyze the retrieved job description and "
        "candidate profile.\n\n"

        "JOB DESCRIPTION:\n"
        "{temp:job_description}\n\n"

        "JOB DESCRIPTION RETRIEVAL NOTE:\n"
        "{temp:job_description_warning}\n\n"

        "CANDIDATE PROFILE:\n"
        "{temp:candidate_profile}\n\n"

        "TASK 1 — JOB REQUIREMENTS\n"
        "Extract the following from the job description:\n"
        "- Job title and company.\n"
        "- Role category.\n"
        "- Required skills.\n"
        "- Preferred skills.\n"
        "- Education requirements.\n"
        "- Minimum and maximum experience requirements.\n"
        "- Graduation year restrictions.\n"
        "- Location and work mode.\n"
        "- Mandatory conditions.\n"
        "- Preferred conditions.\n"
        "- Ambiguities and missing information.\n"
        "- Supporting evidence from the JD.\n\n"

        "Do not invent requirements or infer restrictions "
        "that are not explicitly stated.\n\n"

        "TASK 2 — CANDIDATE ELIGIBILITY\n"
        "Compare the candidate profile against the "
        "mandatory job requirements.\n\n"

        "Return one of these statuses:\n"
        "- eligible\n"
        "- ineligible\n"
        "- uncertain\n\n"

        "DECISION RULES:\n"
        "- Every decision must be supported by evidence.\n"
        "- Missing candidate facts are unknown, not failures.\n"
        "- If the retrieval note says the JD may be incomplete, do not "
        "treat omitted requirements as satisfied or failed; use uncertain "
        "when an important mandatory condition cannot be verified.\n"
        "- Never invent CGPA, backlog status, graduation year, "
        "experience, or placement restrictions.\n"
        "- Skill similarity cannot override mandatory "
        "eligibility conditions.\n"
        "- Distinguish mandatory requirements from "
        "preferred qualifications.\n"
        "- If an important mandatory condition cannot "
        "be verified, use uncertain.\n"
        "- Mark ineligible only when the candidate "
        "clearly fails a mandatory condition.\n\n"

        "Return both the extracted requirements and "
        "eligibility assessment in the requested "
        "structured output."
    ),
    output_schema=JDEligibilityAnalysis,
    output_key="jd_eligibility_analysis",
)


# ---------------------------------------------------------
# Agent 3: Resume-JD matching
# ---------------------------------------------------------

matching_agent = LlmAgent(
    name="matching_agent",
    model=MODEL,
    description=(
        "Evaluates candidate skills and projects "
        "against the extracted job requirements."
    ),
    instruction=(
        "Evaluate this candidate profile:\n"
        "{temp:candidate_profile}\n\n"

        "Compare it against these extracted job requirements:\n"
        "{job_requirements}\n\n"

        "Evaluate:\n"
        "- Matched skills.\n"
        "- Missing required skills.\n"
        "- Missing preferred skills.\n"
        "- Transferable skills.\n"
        "- Relevant projects.\n"
        "- Experience alignment.\n"
        "- Strengths and weaknesses.\n\n"

        "Use only evidence from the candidate profile.\n"
        "Distinguish direct matches from transferable skills.\n"
        "Do not claim skills merely because they appear "
        "in the job description.\n\n"

        "Give a reasoned match score from 0 to 100.\n"
        "Explain the scoring. This score is not a hiring "
        "probability.\n\n"

        "Return only the requested structured output."
    ),
    output_schema=MatchAssessment,
    output_key="match_assessment",
)


# ---------------------------------------------------------
# Conditional assessment pipeline
# ---------------------------------------------------------

class ConditionalAssessmentAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        # Stage 1: Intake
        intake = self.sub_agents[0]

        async with aclosing(intake.run_async(ctx)) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return

        # Stop if the JD was not retrieved.
        if not ctx.session.state.get("temp:job_description"):
            return

        # Stage 2: Combined JD analysis and eligibility.
        eligibility = self.sub_agents[1]

        async with aclosing(eligibility.run_async(ctx)) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return

        # Read the combined structured output.
        result = ctx.session.state.get(
            "jd_eligibility_analysis"
        )

        if isinstance(result, str):
            result = json.loads(result)

        if hasattr(result, "model_dump"):
            result = result.model_dump()

        if not isinstance(result, dict):
            raise ValueError(
                "Invalid combined JD analysis output."
            )

        # Extract requirements and eligibility separately.
        requirements = result.get("requirements")

        if hasattr(requirements, "model_dump"):
            requirements = requirements.model_dump()

        if not isinstance(requirements, dict):
            raise ValueError(
                "Missing or invalid job requirements."
            )

        eligibility_data = {
            key: value
            for key, value in result.items()
            if key != "requirements"
        }

        # Validate eligibility structure.
        validated_eligibility = (
            EligibilityAssessment.model_validate(
                eligibility_data
            )
        )

        status = validated_eligibility.status

        # Store results using persistent session-state keys.
        ctx.session.state[
            "job_requirements"
        ] = requirements

        ctx.session.state[
            "eligibility_assessment"
        ] = validated_eligibility.model_dump()

        # Ineligible candidates do not need matching.
        if status == "ineligible":
            return

        # Stage 3: Conditional matching.
        matching = self.sub_agents[2]

        async with aclosing(matching.run_async(ctx)) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return


# ---------------------------------------------------------
# Root assessment pipeline
# ---------------------------------------------------------

job_assessment_pipeline = ConditionalAssessmentAgent(
    name="job_assessment_pipeline",
    description=(
        "Loads candidate and job information, combines "
        "JD requirement extraction with eligibility "
        "assessment, and performs resume matching only "
        "when the candidate is eligible or uncertain."
    ),
    sub_agents=[
        intake_agent,
        eligibility_agent,
        matching_agent,
    ],
)