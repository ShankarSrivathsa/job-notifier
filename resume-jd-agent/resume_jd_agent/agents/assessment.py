
"""Conditional resume-JD assessment pipeline."""

import json
import logging
import os

from collections.abc import AsyncGenerator
from contextlib import aclosing

import requests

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
from resume_jd_agent.services.eligibility_rules import (
    get_ineligibility_reason,
)
from resume_jd_agent.services.jd_retriever import retrieve_jd
from resume_jd_agent.services.profile_manager import load_candidate_profile


logger = logging.getLogger(__name__)


def get_candidate_profile(tool_context: ToolContext) -> dict:
    """Load and store the candidate profile in temporary session state."""
    profile = load_candidate_profile()
    tool_context.state["temp:candidate_profile"] = profile

    return {
        "status": "success",
        "message": "Candidate profile loaded.",
    }


def get_job_description(
    url: str,
    tool_context: ToolContext,
    fallback_description: str = "",
) -> dict:
    """Retrieve a job description or accept a pasted description."""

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

        if not jd or not jd.strip():
            raise ValueError("The retrieved job description was empty.")

        tool_context.state["temp:job_description"] = jd

        return {
            "status": "success",
            "message": "Job description loaded.",
        }

    except (ValueError, requests.RequestException) as exc:
        tool_context.state["temp:job_description"] = None

        return {
            "status": "retrieval_failed",
            "message": str(exc),
            "instruction": (
                "Ask the user to paste the complete job description."
            ),
        }


MODEL = os.getenv("ADK_MODEL", "groq/openai/gpt-oss-120b")


intake_agent = LlmAgent(
    name="intake_agent",
    model=MODEL,
    description=(
        "Loads the candidate profile and retrieves the job description."
    ),
    instruction=(
        "Prepare the assessment inputs.\n\n"
        "1. Load the candidate profile using get_candidate_profile.\n"
        "2. Accept either a job posting URL or a pasted job description.\n"
        "3. If a URL is provided, call get_job_description with that URL.\n"
        "4. If a JD is pasted, pass it as fallback_description and use an empty URL.\n"
        "5. If retrieval fails, ask the user to paste the JD.\n"
        "6. Do not perform eligibility or resume matching.\n"
        "7. Confirm when both inputs are loaded."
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


eligibility_agent = LlmAgent(
    name="eligibility_agent",
    model=MODEL,
    description=(
        "Extracts job requirements and assesses candidate eligibility."
    ),
    instruction=(
        "Analyze the supplied job description and candidate profile.\n\n"
        "JOB DESCRIPTION:\n"
        "{temp:job_description}\n\n"
        "CANDIDATE PROFILE:\n"
        "{temp:candidate_profile}\n\n"
        "TASK 1 — JOB REQUIREMENTS\n"
        "Extract the following information from the job description:\n"
        "- Job title and company, if available.\n"
        "- Role category.\n"
        "- Required skills.\n"
        "- Preferred skills.\n"
        "- Education requirements.\n"
        "- Minimum and maximum experience requirements.\n"
        "- Graduation year restrictions.\n"
        "- CGPA or academic requirements.\n"
        "- Backlog restrictions.\n"
        "- Location and work mode.\n"
        "- Mandatory conditions.\n"
        "- Preferred conditions.\n"
        "- Ambiguities and missing information.\n"
        "- Supporting evidence from the JD.\n\n"
        "Do not invent requirements or infer unstated restrictions.\n"
        "Distinguish mandatory requirements from preferred requirements.\n\n"
        "TASK 2 — CANDIDATE ELIGIBILITY\n"
        "Compare the candidate profile against the mandatory requirements.\n\n"
        "Return exactly one eligibility status:\n"
        "- eligible\n"
        "- ineligible\n"
        "- uncertain\n\n"
        "DECISION RULES\n"
        "- Every decision must be supported by evidence.\n"
        "- Missing candidate facts are unknown, not failures.\n"
        "- Never invent CGPA, backlog status, graduation year, experience, "
        "or placement restrictions.\n"
        "- Do not assume a missing CGPA means the candidate is ineligible.\n"
        "- Do not treat preferred requirements as mandatory.\n"
        "- Skill similarity cannot override mandatory eligibility conditions.\n"
        "- If an important mandatory condition cannot be verified, use uncertain.\n"
        "- Mark ineligible only when the candidate clearly fails a mandatory condition.\n"
        "- If the supplied JD is an excerpt, do not assume omitted requirements "
        "are absent.\n\n"
        "Return the extracted requirements and eligibility assessment "
        "using the required structured output schema."
    ),
    output_schema=JDEligibilityAnalysis,
    output_key="jd_eligibility_analysis",
    generate_content_config=genai_types.GenerateContentConfig(
        max_output_tokens=4096,
        temperature=0.2,
    ),
)


matching_agent = LlmAgent(
    name="matching_agent",
    model=MODEL,
    description=(
        "Evaluates candidate skills and projects against job requirements."
    ),
    instruction=(
        "Evaluate the candidate profile against the extracted job requirements.\n\n"
        "CANDIDATE PROFILE:\n"
        "{temp:candidate_profile}\n\n"
        "JOB REQUIREMENTS:\n"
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
        "Do not claim skills merely because they appear in the JD.\n"
        "Do not invent work experience or project experience.\n\n"
        "Give a reasoned match score from 0 to 100.\n"
        "Explain the scoring. This score is not a hiring probability.\n"
        "Keep the explanation concise and evidence-based.\n\n"
        "Return only the requested structured output."
    ),
    output_schema=MatchAssessment,
    output_key="match_assessment",
    generate_content_config=genai_types.GenerateContentConfig(
        max_output_tokens=4096,
        temperature=0.2,
    ),
)


def normalize_structured_output(value) -> dict:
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
            "Expected structured output as a dictionary; "
            f"received {type(value).__name__}."
        )

    return value


class ConditionalAssessmentAgent(BaseAgent):
    """Runs intake if needed, then eligibility and conditional matching."""

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        has_profile = bool(state.get("temp:candidate_profile"))
        has_jd = bool(state.get("temp:job_description"))

        # Automated notifier runs already supply both inputs.
        # Manual runs use the intake agent.
        if not (has_profile and has_jd):
            async with aclosing(
                self.sub_agents[0].run_async(ctx)
            ) as agen:
                async for event in agen:
                    yield event

                    if ctx.should_pause_invocation(event):
                        return

        state = ctx.session.state

        if not state.get("temp:candidate_profile"):
            raise ValueError(
                "Candidate profile is missing after intake."
            )

        if not state.get("temp:job_description"):
            raise ValueError(
                "Job description is missing after intake."
            )

        # Stage 0: Apply deterministic eligibility rules before LLM calls.
        deterministic_reason = get_ineligibility_reason(
            title=str(state.get("temp:job_title", "")),
            description=str(state["temp:job_description"]),
        )

        if deterministic_reason:
            rejected_assessment = EligibilityAssessment(
                status="ineligible",
                failed_conditions=[deterministic_reason],
                reasoning=(
                    "Rejected by deterministic eligibility rules: "
                    f"{deterministic_reason}"
                ),
            )

            state["eligibility_assessment"] = (
                rejected_assessment.model_dump()
            )

            logger.info(
                "Deterministically rejected job: %s",
                deterministic_reason,
            )

            return

        # Stage 1: Extract requirements and assess eligibility.
        async with aclosing(
            self.sub_agents[1].run_async(ctx)
        ) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return

        state = ctx.session.state

        raw_result = state.get("jd_eligibility_analysis")

        if raw_result is None:
            raise ValueError(
                "Eligibility agent completed without storing "
                "'jd_eligibility_analysis'."
            )

        result = normalize_structured_output(raw_result)

        requirements = result.get("requirements")

        if hasattr(requirements, "model_dump"):
            requirements = requirements.model_dump()

        if not isinstance(requirements, dict):
            raise ValueError(
                "Combined JD analysis did not contain valid requirements."
            )

        eligibility_data = {
            key: value
            for key, value in result.items()
            if key != "requirements"
        }

        validated_eligibility = EligibilityAssessment.model_validate(
            eligibility_data
        )

        status = validated_eligibility.status

        # Store the extracted requirements and normalized eligibility result.
        state["job_requirements"] = requirements
        state["eligibility_assessment"] = (
            validated_eligibility.model_dump()
        )

        logger.info(
            "Eligibility assessment completed with status: %s",
            status,
        )

        # Do not spend another model call on an ineligible candidate.
        if status == "ineligible":
            return

        # Stage 2: Perform resume-JD matching for eligible/uncertain candidates.
        async with aclosing(
            self.sub_agents[2].run_async(ctx)
        ) as agen:
            async for event in agen:
                yield event

                if ctx.should_pause_invocation(event):
                    return


job_assessment_pipeline = ConditionalAssessmentAgent(
    name="job_assessment_pipeline",
    description=(
        "Loads candidate and job information, extracts JD requirements, "
        "assesses eligibility, and performs resume matching only when "
        "the candidate is eligible or uncertain."
    ),
    sub_agents=[
        intake_agent,
        eligibility_agent,
        matching_agent,
    ],
)
