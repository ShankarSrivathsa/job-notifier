
import hashlib
import json
import os
from pathlib import Path

from google import genai

from resume_jd_agent.schemas.candidate import (
    CandidateProfile,
    ResumeProfileExtraction,
)
from dotenv import load_dotenv

load_dotenv()

def extract_resume_text(pdf_path: str | Path) -> str:
    from pypdf import PdfReader

    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"Resume not found: {path}")

    reader = PdfReader(str(path))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)

    if not text.strip():
        raise ValueError(
            "No selectable text found. This PDF may be scanned; OCR is not included in V1."
        )

    return text


def generate_candidate_profile(resume_text: str) -> ResumeProfileExtraction:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise EnvironmentError("GROQ_API_KEY is not configured.")

    client = genai.Client(api_key=api_key)

    prompt = f"""
Extract candidate information from the resume below.

Rules:
- Extract only information explicitly supported by the resume.
- Do not invent skills, qualifications, projects, experience, or achievements.
- Use empty lists for missing collections.
- Use null for missing optional values.
- Do not estimate graduation years, CGPA, or experience durations.
- Extract technical skills and technologies explicitly mentioned.
- Classify only paid employment, internships, and professional engagements under experience.
- Classify student clubs, campus organizations, leadership positions, volunteering, and college administration under leadership_and_activities.
- Do not classify a student club or campus leadership role as professional employment, even if the title contains words such as Founder, Lead, President, or Administrator.
- Preserve the role title, organization, and any explicitly stated responsibilities in the appropriate category.
- Do not discard leadership activities merely because they are not professional employment.
- Ignore active backlogs, placement restrictions, and preferred locations.
- These fields are maintained separately.

RESUME:
{resume_text}
"""

    response = client.models.generate_content(
        model=os.getenv("ADK_MODEL", "groq/openai/gpt-oss-120b"),
        contents=prompt,
        config={
            "response_mime_type": "application/json",
            "response_json_schema": ResumeProfileExtraction.model_json_schema(),
        },
    )

    if not response.text:
        raise ValueError("Gemini returned an empty profile response.")

    extracted = json.loads(response.text)
    return ResumeProfileExtraction.model_validate(extracted)


def create_profile_draft(
    pdf_path: str | Path,
    output_path: str | Path,
) -> Path:
    path = Path(pdf_path)
    text = extract_resume_text(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    # Preserve manually maintained information during regeneration.
    manual_fields = {}
    if output.exists():
        existing = CandidateProfile.model_validate_json(
            output.read_text(encoding="utf-8")
        )
        manual_fields = {
            "candidate_id": existing.candidate_id,
            "active_backlogs": existing.active_backlogs,
            "placement_restrictions": existing.placement_restrictions,
            "preferred_locations": existing.preferred_locations,
            "additional_notes": existing.additional_notes,
        }

    extracted = generate_candidate_profile(text)

    profile_data = extracted.model_dump()

    profile_data.update(manual_fields)

    profile_data.update({
        "resume_filename": path.name,
        "resume_sha256": digest,
    })

    profile = CandidateProfile.model_validate(profile_data)

    output.write_text(
        profile.model_dump_json(indent=2),
        encoding="utf-8",
    )

    (output.parent / "resume_extracted.txt").write_text(
        text,
        encoding="utf-8",
    )

    return output


def load_candidate_profile(
    profile_path: str | Path | None = None,
) -> dict:
    path = Path(
        profile_path or os.getenv(
            "PROFILE_PATH",
            "data/candidate_profile.json",
        )
    )

    if not path.exists():
        raise FileNotFoundError(
            f"Candidate profile not found: {path}. "
            "Run the profile command first."
        )

    data = json.loads(path.read_text(encoding="utf-8"))
    return CandidateProfile.model_validate(data).model_dump(mode="json")
