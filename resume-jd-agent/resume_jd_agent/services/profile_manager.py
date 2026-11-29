import hashlib
import json
import os
from pathlib import Path

import fitz
from resume_jd_agent.schemas.candidate import CandidateProfile


def extract_resume_text(pdf_path: str | Path) -> str:
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"Resume not found: {path}")

    with fitz.open(path) as document:
        text = "\n".join(page.get_text("text") for page in document)

    if not text.strip():
        raise ValueError(
            "No selectable text found. This PDF may be scanned; OCR is not included in V1."
        )
    return text


def create_profile_draft(pdf_path: str | Path, output_path: str | Path) -> Path:
    # Deliberately create a blank structured draft rather than hallucinating fields.
    path = Path(pdf_path)
    text = extract_resume_text(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    draft = {
        "candidate_id": "local_candidate",
        "education": [],
        "skills": [],
        "projects": [],
        "experience": [],
        "certifications": [],
        "active_backlogs": None,
        "placement_restrictions": [],
        "preferred_locations": [],
        "additional_notes": [
            "Review resume_extracted.txt and complete this profile manually.",
            "Maintain backlog and placement information manually."
        ],
        "resume_filename": path.name,
        "resume_sha256": digest,
    }
    output.write_text(json.dumps(draft, indent=2), encoding="utf-8")
    (output.parent / "resume_extracted.txt").write_text(text, encoding="utf-8")
    return output


def load_candidate_profile(profile_path: str | Path | None = None) -> dict:
    path = Path(profile_path or os.getenv("PROFILE_PATH", "data/candidate_profile.json"))
    if not path.exists():
        raise FileNotFoundError(
            f"Candidate profile not found: {path}. "
            "Run the profile command and complete the generated JSON."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    return CandidateProfile.model_validate(data).model_dump(mode="json")
