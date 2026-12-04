"""Conditional resume-JD assessment pipeline."""

import json
import os

from collections.abc import AsyncGenerator
from contextlib import aclosing

from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.adk.tools import ToolContext
from google.genai import types as genai_types

from resume_jd_agent.schemas.assessment import (
    EligibilityAssessment,
    JDEligibilityAnalysis,
    MatchAssessment,
)

from resume_jd_agent.services.jd_retriever import retrieve_jd
from resume_jd_agent.services.profile_manager import load_candidate_profile


# ---------------------------------------------------------------------------
# Assessment input tools
# ---------------------------------------------------------------------------

def get_candidate_profile(
    tool_context: ToolContext,
) -> dict:
    """Load and store the candidate profile."""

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
                "message": (
                    "Provide a job URL or paste the job description."
                ),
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
            "instruction": (
                "Ask the user to paste the complete job description."
            ),
        }


# ---------------------------------------------------------------------------
# Model configuration
# ---------------------------------------------------------------------------

MODEL = os.getenv(
    "ADK_MODEL",
    "groq/openai/gpt-oss-120b",
)


# ---------------------------------------------------------------------------
# Agent 1: Intake
# Used for interactive/manual assessments.
# Automated notifier runs bypass this agent because their inputs
# are already loaded into session state.
# ---------------------------------------------------------------------------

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

        "2. Accept either a job posting URL or a "
        "job description pasted directly by the user.\n\n"

        "3. If the user provides a URL, call "
        "get_job_description with that URL.\n\n"

        "4. If the user pastes a job description, pass "
        "it as fallback_description and use an empty URL.\n\n"

        "5. Do not perform eligibility or resume matching.\n\n"

        "6. Confirm when both inputs are loaded."
    ),
    tools=[
        get_candidate_profile,
        get_job_description,
    ],
    output_key="intake_confirmation",
    generate_content_config=genai_types.GenerateContentConfig(
        max_output_tokens=200,
        temperature=0.1,
    ),
)


# ---------------------------------------------------------------------------
# Agent 2: Combined JD analysis + eligibility
# ---------------------------------------------------------------------------

eligibility_agent = LlmAgent(
    name="eligibility_agent",
    model=MODEL,
    description=(
        "Extracts job requirements and assesses "
        "candidate eligibility in one analysis."
    ),
    instruction=(
        "Analyze the retrieved job description and candidate profile.\n\n"

        "JOB DESCRIPTION:\n"
        "{temp:job_description}\n\n"

        "CANDIDATE PROFILE:\n"
        "{temp:candidate_profile}\n\n"

        "TASK 1 — JOB REQUIREMENTS\n"
        "Extract these details from the job description:\n"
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
        "Compare the candidate profile against mandatory "
        "job requirements.\n\n"

        "Return one status:\n"
        "- eligible\n"
        "- ineligible\n"
        "- uncertain\n\n"

        "DECISION RULES\n"
        "- Every decision must be supported by evidence.\n"
        "- Missing candidate facts are unknown, not failures.\n"
        "- Never invent CGPA, backlog status, graduation year, "
        "experience, or placement restrictions.\n"
        "- Skill similarity cannot override mandatory conditions.\n"
        "- Distinguish mandatory requirements from preferred ones.\n"
        "- If an important mandatory condition cannot be verified, "
        "use uncertain.\n"
        "- Mark ineligible only when the candidate clearly fails "
        "a mandatory condition.\n"
        "- If the supplied JD is an excerpt, do not assume that "
        "omitted requirements are absent.\n\n"

        "Return the extracted requirements and eligibility "
        "assessment in the requested structured output."
    ),
    output_schema=JDEligibilityAnalysis,

    # Persistent state key: the custom pipeline reads this
    # after the agent completes.
    output_key="jd_eligibility_analysis",

    generate_content_config=genai_types.GenerateContentConfig(
        max_output_tokens=1200,
        temperature=0.1,
    ),
)


# ---------------------------------------------------------------------------
# Agent 3: Resume-JD matching
# ---------------------------------------------------------------------------

matching_agent = LlmAgent(
    name="matching_agent",
    model=MODEL,
    description=(
        "Evaluates candidate skills and projects "
        "against extracted job requirements."
    ),
    instruction=(
        "Evaluate the candidate profile:\n"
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
        "Explain the scoring. This score is not a hiring probability.\n\n"

        "Keep the explanation concise and evidence-based.\n"
        "Return only the requested structured output."
    ),
    output_schema=MatchAssessment,
    output_key="match_assessment",
    generate_content_config=genai_types.GenerateContentConfig(
        max_output_tokens=900,
        temperature=0.1,
    ),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def normalize_structured_output(value):
    """Convert ADK/Pydantic structured output into a dictionary."""

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(
                "ADK returned invalid JSON structured output."
            ) from exc

    if hasattr(value, "model_dump"):
        value = value.model_dump()

    if not isinstance(value, dict):
        raise ValueError(
            "ADK returned an invalid structured output."
        )

    return value


# ---------------------------------------------------------------------------
# Conditional assessment pipeline
# ---------------------------------------------------------------------------

class ConditionalAssessmentAgent(BaseAgent):
    """Runs intake when needed, then eligibility and conditional matching."""

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        # -----------------------------------------------------
        # Stage 1: Intake only when inputs are not preloaded.
        # The automated notifier preloads both inputs and skips
        # the intake LLM call entirely.
        # -----------------------------------------------------

        has_profile = bool(
            ctx.session.state.get("temp:candidate_profile")
        )

        has_jd = bool(
            ctx.session.state.get("temp:job_description")
        )

        if not (has_profile and has_jd):
            intake = self.sub_agents[0]

            async with aclosing(
                intake.run_async(ctx)
            ) as agen:
                async for event in agen:
                    yield event

                    if ctx.should_pause_invocation(event):
                        return

        # Stop if either input is unavailable.
        if not ctx.session.state.get("temp:candidate_profile"):
            return

        if not ctx.session.state.get("temp:job_description"):
            return

        # -----------------------------------------------------
        # Stage 2: Combined JD analysis and eligibility.
        # -----------------------------------------------------

        eligibility_agent_instance = self.sub_agents[1]

        async with aclosing(
            eligibility_agent_instance.run_async(ctx)
        ) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return

        result = ctx.session.state.get(
            "jd_eligibility_analysis"
        )

        result = normalize_structured_output(result)

        # -----------------------------------------------------
        # Extract job requirements.
        # -----------------------------------------------------

        requirements = result.get("requirements")

        if hasattr(requirements, "model_dump"):
            requirements = requirements.model_dump()

        if not isinstance(requirements, dict):
            raise ValueError(
                "Missing or invalid job requirements "
                "in combined JD analysis."
            )

        # -----------------------------------------------------
        # Extract and validate eligibility.
        # -----------------------------------------------------

        eligibility_data = {
            key: value
            for key, value in result.items()
            if key != "requirements"
        }

        validated_eligibility = (
            EligibilityAssessment.model_validate(
                eligibility_data
            )
        )

        status = validated_eligibility.status

        # Use persistent state keys for results that the
        # notifier needs to retrieve after the invocation.
        ctx.session.state["job_requirements"] = requirements

        ctx.session.state["eligibility_assessment"] = (
            validated_eligibility.model_dump()
        )

        # -----------------------------------------------------
        # Ineligible candidates do not need resume matching.
        # -----------------------------------------------------

        if status == "ineligible":
            return

        # -----------------------------------------------------
        # Stage 3: Conditional resume-JD matching.
        # -----------------------------------------------------

        matching = self.sub_agents[2]

        async with aclosing(
            matching.run_async(ctx)
        ) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return


# ---------------------------------------------------------------------------
# Root assessment pipeline
# ---------------------------------------------------------------------------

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