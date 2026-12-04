
"""Job notifier integrated with the Google ADK resume-JD pipeline."""

import asyncio
import html
import json
import logging
import os
import re
import smtplib
import ssl
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
import requests
import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parent / "resume-jd-agent"),
)
from resume_jd_agent.services.eligibility_rules import (
    get_ineligibility_reason,
)

load_dotenv()

# The ADK project is nested inside the notifier repository.
ROOT = Path(__file__).resolve().parent
ADK_DIR = ROOT / "resume-jd-agent"

if str(ADK_DIR) not in sys.path:
    sys.path.insert(0, str(ADK_DIR))

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from resume_jd_agent.agents.assessment import (
    job_assessment_pipeline,
)
from resume_jd_agent.services.profile_manager import (
    load_candidate_profile,
)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MAX_JOBS_PER_RUN = 1

# Retry only rate-limit failures. Each retry starts a fresh ADK session.
MAX_RATE_LIMIT_RETRIES = 3
DEFAULT_RATE_LIMIT_WAIT = 20
MAX_RATE_LIMIT_WAIT = 60

# Limit the amount of source description passed to the LLM.
MAX_JD_CHARS = 5000

SEARCH_KEYWORDS = [
    "Machine Learning Engineer Associate",
    "ML Engineer Fresher",
    "Associate Machine Learning Engineer",
    "Junior Machine Learning Engineer",
    "Machine Learning Engineer - New Grad",
    "AI/ML Engineer Trainee",
    "Graduate Engineer Trainee AI ML",
    "AI Engineer Fresher",
    "Applied ML Engineer Associate",
    "ML Ops Engineer Fresher",
    "AI/ML Developer Entry Level",
    "Machine Learning Intern",
    "AI Research Associate",
    "Data Science Intern",
    "Associate Data Scientist",
    "Junior Data Scientist",
]

ROLE_PATTERN = re.compile(
    r"\b(machine learning|ai|ml)\b",
    re.IGNORECASE,
)

INDIA_SIGNALS = [
    "india",
    "bengaluru",
    "bangalore",
    "hyderabad",
    "pune",
    "mumbai",
    "delhi",
    "gurugram",
    "gurgaon",
    "noida",
    "chennai",
    "kolkata",
    "ahmedabad",
    "remote - india",
    "remote (india)",
    "remote, india",
]

ADZUNA_COUNTRY = "in"

SEEN_JOBS_FILE = ROOT / "seen_jobs.json"

PROFILE_PATH = Path(
    os.getenv(
        "PROFILE_PATH",
        "data/candidate_profile.json",
    )
)

# Align with the app name inferred from the ADK project directory.
APP_NAME = "agents"
USER_ID = "job_notifier"


# ---------------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------------

def contains_role_keyword(text: str) -> bool:
    return bool(ROLE_PATTERN.search(text or ""))


def is_india_job(
    location: str,
    description: str = "",
) -> bool:
    text = f"{location} {description}".lower()

    return any(
        signal in text
        for signal in INDIA_SIGNALS
    )


def detect_job_type(job: dict) -> str:
    text = (
        f"{job.get('title', '')} "
        f"{job.get('description', '')}"
    ).lower()

    if re.search(r"\bintern(ship)?\b", text):
        return "Internship"

    if re.search(r"\bpart[- ]time\b", text):
        return "Part-time"

    return "Full-time"


def detect_work_mode(job: dict) -> str:
    text = (
        f"{job.get('title', '')} "
        f"{job.get('description', '')} "
        f"{job.get('location', '')}"
    ).lower()

    if job.get("is_remote") or re.search(r"\bremote\b", text):
        return "Remote"

    if re.search(r"\bhybrid\b", text):
        return "Hybrid"

    return "On-site"


def clean_text(
    value: str,
    max_len: int | None = None,
) -> str:
    text = html.unescape(
        re.sub(r"<[^>]+>", " ", value or "")
    )

    text = re.sub(r"\s+", " ", text).strip()

    if max_len and len(text) > max_len:
        text = (
            text[:max_len].rsplit(" ", 1)[0]
            + "..."
        )

    return text


def as_dict(value) -> dict:
    if isinstance(value, dict):
        return value

    if hasattr(value, "model_dump"):
        return value.model_dump()

    if isinstance(value, str):
        try:
            parsed = json.loads(value)

            return (
                parsed
                if isinstance(parsed, dict)
                else {}
            )

        except json.JSONDecodeError:
            return {}

    return {}


def unique_items(values) -> list[str]:
    output = []

    for value in values or []:
        value = (
            str(value).strip()
            if value is not None
            else ""
        )

        if value and value not in output:
            output.append(value)

    return output


def html_list(
    label: str,
    values,
) -> str:
    values = unique_items(values)

    if not values:
        return ""

    return (
        f"<p><b>{html.escape(label)}:</b></p><ul>"
        + "".join(
            f"<li>{html.escape(value)}</li>"
            for value in values
        )
        + "</ul>"
    )


def job_link(url: str) -> str:
    parsed = urlparse(url or "")

    if (
        parsed.scheme in {"http", "https"}
        and parsed.netloc
    ):
        return (
            f'<a href="{html.escape(url, quote=True)}">'
            "View job posting</a>"
        )

    return "Link unavailable"


# ---------------------------------------------------------------------------
# Rate-limit handling
# ---------------------------------------------------------------------------

def is_rate_limit_error(exc: Exception) -> bool:
    """Identify Groq/LiteLLM rate-limit errors."""

    message = str(exc).lower()

    indicators = [
        "429",
        "rate_limit",
        "rate limit",
        "too many requests",
        "tokens per minute",
        "tpm",
    ]

    return any(
        indicator in message
        for indicator in indicators
    )


def get_retry_delay(
    exc: Exception,
    attempt: int,
) -> int:
    """Extract Groq's suggested retry delay when available."""

    message = str(exc)

    match = re.search(
        r"try again in\s+([\d.]+)\s*s",
        message,
        re.IGNORECASE,
    )

    if match:
        delay = int(float(match.group(1))) + 2
    else:
        delay = DEFAULT_RATE_LIMIT_WAIT * (2 ** attempt)

    return min(
        max(delay, 5),
        MAX_RATE_LIMIT_WAIT,
    )


# ---------------------------------------------------------------------------
# Job sources
# ---------------------------------------------------------------------------

def fetch_adzuna_jobs() -> list[dict]:
    app_id = os.getenv("ADZUNA_APP_ID")
    app_key = os.getenv("ADZUNA_APP_KEY")

    if not app_id or not app_key:
        logging.warning(
            "Adzuna credentials not set; skipping Adzuna."
        )
        return []

    jobs = []

    for keyword in SEARCH_KEYWORDS:
        url = (
            "https://api.adzuna.com/v1/api/jobs/"
            f"{ADZUNA_COUNTRY}/search/1"
        )

        params = {
            "app_id": app_id,
            "app_key": app_key,
            "what": keyword,
            "results_per_page": 20,
            "content-type": "application/json",
        }

        try:
            response = requests.get(
                url,
                params=params,
                timeout=20,
            )

            response.raise_for_status()

            for item in response.json().get(
                "results",
                [],
            ):
                jobs.append({
                    "id": f"adzuna_{item['id']}",
                    "title": item.get(
                        "title",
                        "",
                    ).strip(),
                    "company": item.get(
                        "company",
                        {},
                    ).get(
                        "display_name",
                        "Unknown",
                    ),
                    "location": item.get(
                        "location",
                        {},
                    ).get(
                        "display_name",
                        "",
                    ),
                    "is_remote": False,
                    "url": item.get(
                        "redirect_url",
                        "",
                    ),
                    "description": item.get(
                        "description",
                        "",
                    ),
                    "source": "Adzuna",
                })

        except requests.RequestException as exc:
            logging.warning(
                "Adzuna search failed for %r: %s",
                keyword,
                exc,
            )

    return jobs


def fetch_arbeitnow_jobs() -> list[dict]:
    jobs = []

    try:
        response = requests.get(
            "https://www.arbeitnow.com/api/job-board-api",
            timeout=20,
        )

        response.raise_for_status()

        for item in response.json().get("data", []):
            title = item.get("title", "")

            tags = " ".join(
                item.get("tags", [])
                + item.get("job_types", [])
            )

            if not contains_role_keyword(
                f"{title} {tags}"
            ):
                continue

            jobs.append({
                "id": f"arbeitnow_{item.get('slug')}",
                "title": title,
                "company": item.get(
                    "company_name",
                    "Unknown",
                ),
                "location": item.get(
                    "location",
                    "",
                ) or "Not specified",
                "is_remote": bool(
                    item.get("remote")
                ),
                "url": item.get("url", ""),
                "description": item.get(
                    "description",
                    "",
                ),
                "source": "Arbeitnow",
            })

    except requests.RequestException as exc:
        logging.warning(
            "Arbeitnow search failed: %s",
            exc,
        )

    return jobs


# ---------------------------------------------------------------------------
# ADK integration
# ---------------------------------------------------------------------------

def create_assessment_runner() -> Runner:
    if not os.getenv("GROQ_API_KEY"):
        raise EnvironmentError(
            "GROQ_API_KEY is required for ADK/LiteLLM assessment."
        )

    profile_path = (
        PROFILE_PATH
        if PROFILE_PATH.is_absolute()
        else ROOT / PROFILE_PATH
    )

    if not profile_path.exists():
        raise FileNotFoundError(
            f"Candidate profile not found: {profile_path}"
        )

    os.environ["PROFILE_PATH"] = str(profile_path)

    return Runner(
        agent=job_assessment_pipeline,
        app_name=APP_NAME,
        session_service=InMemorySessionService(),
    )


async def run_assessment_once(
    runner: Runner,
    job: dict,
    candidate_profile: dict,
) -> dict:
    """
    Run one assessment.

    Inputs are loaded directly into session state. This bypasses
    the intake LLM agent for automated notifier runs.
    """

    jd = clean_text(
        job.get("description", ""),
        MAX_JD_CHARS,
    )

    if not jd:
        raise ValueError(
            "The job source did not provide a description."
        )

    initial_state = {
        "temp:candidate_profile": candidate_profile,
        "temp:job_description": jd,
        "temp:job_title": job.get("title", ""),
    }

    session = await runner.session_service.create_session(
        app_name=APP_NAME,
        user_id=USER_ID,
    )

    prompt = (
        "Assess the supplied job using the candidate profile "
        "and job description already loaded into session state. "
        "Do not ask questions or attempt to retrieve the JD again. "
        "The supplied description may be an excerpt, so do not "
        "assume omitted requirements are absent. If a mandatory "
        "condition cannot be verified, use uncertain. "
        "Complete eligibility assessment and perform resume "
        "matching only when eligible or uncertain.\n\n"
        f"JOB TITLE: {job.get('title', '')}\n"
        f"COMPANY: {job.get('company', '')}\n"
        f"LOCATION: {job.get('location', '')}\n"
        f"SOURCE: {job.get('source', '')}"
    )

    message = types.Content(
        role="user",
        parts=[
            types.Part(text=prompt),
        ],
    )

    async for _event in runner.run_async(
        user_id=USER_ID,
        session_id=session.id,
        new_message=message,
        state_delta=initial_state,
    ):
        # Do not log full event contents. They may contain
        # candidate information or model-generated reasoning.
        pass

    completed = await runner.session_service.get_session(
        app_name=APP_NAME,
        user_id=USER_ID,
        session_id=session.id,
    )

    if completed is None:
        raise RuntimeError(
            "ADK session could not be retrieved after assessment."
        )

    state = completed.state

    # Preferred output: normalized eligibility stored by the
    # ConditionalAssessmentAgent.
    eligibility = as_dict(
        state.get("eligibility_assessment")
    )

    # Fallback: JDEligibilityAnalysis inherits EligibilityAssessment,
    # so its combined output also contains the eligibility fields.
    if not eligibility:
        combined = as_dict(
            state.get("jd_eligibility_analysis")
        )

        if combined:
            eligibility = {
                key: value
                for key, value in combined.items()
                if key != "requirements"
            }

    matching = as_dict(
        state.get("match_assessment")
    )

    status = eligibility.get("status")

    if status not in {
        "eligible",
        "uncertain",
        "ineligible",
    }:
        logging.error(
            "ADK assessment state keys: %s",
            sorted(state.keys()),
        )

        logging.error(
            "Eligibility result type: %s",
            type(state.get("eligibility_assessment")).__name__,
        )

        logging.error(
            "Combined JD result type: %s",
            type(state.get("jd_eligibility_analysis")).__name__,
        )

        raise ValueError(
            "ADK returned invalid eligibility status: "
            f"{status!r}"
        )

    if status in {"eligible", "uncertain"} and not matching:
        raise ValueError(
            "ADK produced no matching assessment for "
            f"{job.get('title')}"
        )

    return {
        "eligibility": eligibility,
        "matching": matching,
    }


async def assess_job(
    runner: Runner,
    job: dict,
) -> dict:
    """Load inputs and retry transient Groq rate-limit failures."""

    profile_path = (
        PROFILE_PATH
        if PROFILE_PATH.is_absolute()
        else ROOT / PROFILE_PATH
    )

    os.environ["PROFILE_PATH"] = str(profile_path)

    candidate_profile = load_candidate_profile()

    if not isinstance(candidate_profile, dict):
        if hasattr(candidate_profile, "model_dump"):
            candidate_profile = candidate_profile.model_dump()
        else:
            raise ValueError(
                "Candidate profile must be a dictionary or Pydantic model."
            )

    for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
        try:
            return await run_assessment_once(
                runner=runner,
                job=job,
                candidate_profile=candidate_profile,
            )

        except Exception as exc:
            if (
                not is_rate_limit_error(exc)
                or attempt >= MAX_RATE_LIMIT_RETRIES
            ):
                raise

            delay = get_retry_delay(
                exc,
                attempt,
            )

            logging.warning(
                "Groq rate limit reached. "
                "Retrying assessment in %d seconds "
                "(attempt %d/%d).",
                delay,
                attempt + 1,
                MAX_RATE_LIMIT_RETRIES,
            )

            await asyncio.sleep(delay)

    raise RuntimeError(
        "Assessment failed after rate-limit retries."
    )


# ---------------------------------------------------------------------------
# Seen jobs
# ---------------------------------------------------------------------------

def load_seen_ids() -> set[str]:
    if SEEN_JOBS_FILE.exists():
        return set(
            json.loads(
                SEEN_JOBS_FILE.read_text(
                    encoding="utf-8"
                )
            )
        )

    return set()


def save_seen_ids(ids: set[str]) -> None:
    SEEN_JOBS_FILE.write_text(
        json.dumps(
            sorted(ids),
            indent=2,
        ),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Email formatting
# ---------------------------------------------------------------------------

def render_job_details(job: dict) -> str:
    title = html.escape(
        job.get("title") or "Untitled role"
    )

    company = html.escape(
        job.get("company") or "Unknown company"
    )

    location = html.escape(
        job.get("location") or "Not specified"
    )

    source = html.escape(
        job.get("source") or "Unknown"
    )

    description = html.escape(
        clean_text(
            job.get("description", ""),
            650,
        )
    )

    return (
        f"<h3>{title} — {company}</h3>"
        f"<p><b>Location:</b> {location}<br>"
        f"<b>Job type:</b> "
        f"{html.escape(detect_job_type(job))}<br>"
        f"<b>Work mode:</b> "
        f"{html.escape(detect_work_mode(job))}<br>"
        f"<b>Source:</b> {source}</p>"
        f"<p><b>Description:</b> {description}</p>"
        f"<p><b>Link:</b> "
        f"{job_link(job.get('url', ''))}</p>"
    )


def render_eligible(
    item: dict,
    number: int,
) -> str:
    job = item["job"]
    result = item["assessment"]

    eligibility = result["eligibility"]
    match = result["matching"]

    score = match.get("match_score")

    score_text = (
        f"{score}/100"
        if score is not None
        else "Not provided"
    )

    return (
        f"<section><p><b>Job #{number}</b></p>"
        f"{render_job_details(job)}"
        f"<p><b>Eligibility:</b> Eligible<br>"
        f"<b>Resume-JD match score:</b> "
        f"{html.escape(score_text)}</p>"
        f"{html_list('Matched skills', match.get('matched_skills'))}"
        f"{html_list('Transferable skills', match.get('transferable_skills'))}"
        f"{html_list('Missing required skills', match.get('missing_required_skills'))}"
        f"{html_list('Missing preferred skills', match.get('missing_preferred_skills'))}"
        f"{html_list('Relevant projects', match.get('relevant_projects'))}"
        f"{html_list('Strengths', match.get('strengths'))}"
        f"<p><b>Experience alignment:</b> "
        f"{html.escape(str(match.get('experience_alignment') or 'Not specified'))}</p>"
        f"<p><b>Assessment:</b> "
        f"{html.escape(str(match.get('score_explanation') or eligibility.get('reasoning', '')))}</p>"
        "</section><hr>"
    )


def render_uncertain(
    item: dict,
    number: int,
) -> str:
    job = item["job"]
    result = item["assessment"]

    eligibility = result["eligibility"]
    match = result["matching"]

    score = match.get("match_score")

    score_text = (
        f"{score}/100"
        if score is not None
        else "Not provided"
    )

    unknowns = (
        eligibility.get("unknown_conditions")
        or []
    )

    evidence = []

    for row in eligibility.get("evidence", []) or []:
        if isinstance(row, dict):
            evidence.append(
                f"{row.get('requirement', 'Requirement')}: "
                f"{row.get('candidate_evidence') or 'No candidate evidence found'} "
                f"({row.get('assessment', 'uncertain')})"
            )

    improvements = unique_items(
        (match.get("missing_required_skills") or [])
        + (match.get("missing_preferred_skills") or [])
        + (match.get("weaknesses") or [])
    )

    body = (
        f"<section><p><b>Job #{number}</b></p>"
        f"{render_job_details(job)}"
        f"<p><b>Eligibility:</b> Uncertain<br>"
        f"<b>Resume-JD match score:</b> "
        f"{html.escape(score_text)}</p>"
        f"<p><b>Details:</b> "
        f"{html.escape(str(eligibility.get('reasoning') or 'Some eligibility conditions could not be confirmed.'))}</p>"
        f"{html_list('Conditions to verify', unknowns)}"
        f"{html_list('Eligibility evidence', evidence)}"
    )

    if improvements:
        body += html_list(
            "Things to improve",
            improvements,
        )
    else:
        body += (
            "<p><b>Things to improve:</b> "
            "No specific skill gaps were identified. "
            "Resolve the eligibility uncertainties before applying.</p>"
        )

    body += (
        f"{html_list('Matched skills', match.get('matched_skills'))}"
        f"{html_list('Transferable skills', match.get('transferable_skills'))}"
        "</section><hr>"
    )

    return body


def send_email(
    eligible_jobs: list[dict],
    uncertain_jobs: list[dict],
) -> bool:
    sender = os.getenv("GMAIL_ADDRESS")
    app_password = os.getenv("GMAIL_APP_PASSWORD")
    recipient = os.getenv("NOTIFY_EMAIL", sender)

    if not sender or not app_password or not recipient:
        logging.error(
            "Email not sent: configure GMAIL_ADDRESS, "
            "GMAIL_APP_PASSWORD and NOTIFY_EMAIL."
        )
        return False

    message = MIMEMultipart("alternative")

    message["Subject"] = (
        f"Job Assessment Digest — {len(eligible_jobs)} eligible, "
        f"{len(uncertain_jobs)} uncertain"
    )

    message["From"] = sender
    message["To"] = recipient

    parts = [
        "<html><body><h2>Eligible Jobs</h2>"
    ]

    if eligible_jobs:
        parts.extend(
            render_eligible(item, index)
            for index, item in enumerate(
                eligible_jobs,
                1,
            )
        )
    else:
        parts.append(
            "<p>No eligible jobs found in this run.</p>"
        )

    parts.append("<h2>Uncertain</h2>")

    if uncertain_jobs:
        parts.extend(
            render_uncertain(item, index)
            for index, item in enumerate(
                uncertain_jobs,
                1,
            )
        )
    else:
        parts.append(
            "<p>No uncertain jobs found in this run.</p>"
        )

    parts.append(
        "<p style='color:#666;font-size:12px'>"
        "AI-generated decision support only. "
        "Verify uncertain eligibility requirements with the employer."
        "</p></body></html>"
    )

    message.attach(
        MIMEText(
            "".join(parts),
            "html",
            "utf-8",
        )
    )

    context = ssl.create_default_context()

    with smtplib.SMTP(
        "smtp.gmail.com",
        587,
        timeout=30,
    ) as server:
        server.starttls(context=context)
        server.login(sender, app_password)

        server.sendmail(
            sender,
            recipient,
            message.as_string(),
        )

    logging.info(
        "Sent %d eligible and %d uncertain jobs to %s.",
        len(eligible_jobs),
        len(uncertain_jobs),
        recipient,
    )

    return True


# ---------------------------------------------------------------------------
# Main workflow
# ---------------------------------------------------------------------------

async def assess_new_jobs(
    new_jobs: list[dict],
):
    runner = create_assessment_runner()

    eligible = []
    uncertain = []
    processed_ids = set()

    for index, job in enumerate(new_jobs, 1):
        logging.info(
            "Assessing %d/%d: %s — %s",
            index,
            len(new_jobs),
            job.get("title"),
            job.get("company"),
        )

        try:
            result = await assess_job(
                runner,
                job,
            )

        except Exception:
            logging.exception(
                "Assessment failed for %s; "
                "it will be retried next run.",
                job.get("id"),
            )
            continue

        processed_ids.add(job["id"])

        item = {
            "job": job,
            "assessment": result,
        }

        status = result["eligibility"]["status"]

        if status == "eligible":
            eligible.append(item)

        elif status == "uncertain":
            uncertain.append(item)

        else:
            logging.info(
                "Excluded ineligible job: %s — %s",
                job.get("title"),
                job.get("company"),
            )

    return (
        eligible,
        uncertain,
        processed_ids,
    )


def main() -> None:
    logging.basicConfig(
        level=os.getenv(
            "LOG_LEVEL",
            "INFO",
        ).upper(),
        format="%(asctime)s %(levelname)s %(message)s",
    )

    if MAX_JOBS_PER_RUN < 1:
        raise ValueError(
            "MAX_JOBS_PER_RUN must be at least 1"
        )

    jobs = (
        fetch_adzuna_jobs()
        + fetch_arbeitnow_jobs()
    )

    logging.info(
        "Fetched %d raw jobs.",
        len(jobs),
    )

    deduped = {}

    for job in jobs:
        deduped.setdefault(
            job["id"],
            job,
        )

    jobs = list(deduped.values())

    logging.info(
        "%d unique jobs after deduplication.",
        len(jobs),
    )

    india_jobs = [
        job
        for job in jobs
        if is_india_job(
            job.get("location", ""),
            job.get("description", ""),
        )
    ]

    role_jobs = [
        job
        for job in india_jobs
        if contains_role_keyword(
            f"{job.get('title', '')} "
            f"{job.get('description', '')}"
        )
    ]

    filtered_jobs = []
    deterministically_rejected_ids = set()

    for job in role_jobs:
        reason = get_ineligibility_reason(
            title=job.get("title", ""),
            description=clean_text(
                job.get("description", "")
            ),
        )

        if reason:
            logging.info(
                "Deterministically excluded: %s — %s | Reason: %s",
                job.get("title"),
                job.get("company"),
                reason,
            )
            deterministically_rejected_ids.add(job["id"])
            continue

        filtered_jobs.append(job)

    role_jobs = filtered_jobs

    logging.info(
        "%d India-based AI/ML jobs remain after pre-filtering.",
        len(role_jobs),
    )

    seen = load_seen_ids()
    newly_rejected_ids = (
        deterministically_rejected_ids - seen
    )

    if newly_rejected_ids:
        seen.update(newly_rejected_ids)
        save_seen_ids(seen)

        logging.info(
            "Marked %d deterministically rejected jobs as seen.",
            len(newly_rejected_ids),
        )

    new_jobs = [
        job
        for job in role_jobs
        if job["id"] not in seen
    ]

    logging.info(
        "%d new jobs require assessment.",
        len(new_jobs),
    )

    if not new_jobs:
        logging.info("No new jobs to assess.")
        return

    if len(new_jobs) > MAX_JOBS_PER_RUN:
        logging.info(
            "Limiting assessment batch to %d of %d new jobs.",
            MAX_JOBS_PER_RUN,
            len(new_jobs),
        )

    new_jobs = new_jobs[:MAX_JOBS_PER_RUN]

    eligible, uncertain, processed_ids = asyncio.run(
        assess_new_jobs(new_jobs)
    )

    # Failed assessments remain unprocessed for the next run.
    # Successfully assessed ineligible jobs are marked as seen.
    if not eligible and not uncertain:
        if processed_ids:
            seen.update(processed_ids)
            save_seen_ids(seen)

        logging.info(
            "No eligible or uncertain jobs to email."
        )
        return

    # Mark successfully assessed jobs as seen only after
    # successful email delivery.
    if send_email(eligible, uncertain):
        seen.update(processed_ids)
        save_seen_ids(seen)


if __name__ == "__main__":
    main()
