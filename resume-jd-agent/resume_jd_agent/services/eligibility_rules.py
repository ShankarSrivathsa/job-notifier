
"""Deterministic eligibility rules preserved from the original Job Notifier."""

import re


ROLE_WORD_PATTERN = re.compile(
    r"\b(machine learning|\bai\b|\bml\b)\b",
    re.IGNORECASE,
)

ELIGIBLE_HINTS = [
    "intern",
    "internship",
    "fresher",
    "entry level",
    "entry-level",
    "graduate",
    "junior",
    "trainee",
    "0-1 year",
    "0-2 years",
    "campus",
    "associate",
    "new grad",
    "graduate-engineer-trainee",
]

EXCLUDE_HINTS = [
    "senior",
    "sr.",
    "lead",
    "principal",
    "staff engineer",
    "manager",
    "2+ years",
    "3+ years",
    "4+ years",
    "5+ years",
    "6+ years",
    "7+ years",
    "8+ years",
    "10+ years",
    "director",
    "head of",
    "PhD",
    "Master's",
]

EXPERIENCE_PATTERN = re.compile(
    r"(\d+)\s*(?:\+|\s*-\s*\d+)?\s*"
    r"(?:years?|yrs?)\s*(?:of\s*)?(?:experience|exp)\b",
    re.IGNORECASE,
)

MAX_YEARS_EXPERIENCE = 1

OWNERSHIP_HINTS = [
    "design and build",
    "own the",
    "production-grade",
    "architect",
    "define the roadmap",
    "drive the strategy",
    "mentor",
]


def get_ineligibility_reason(
    title: str = "",
    description: str = "",
) -> str | None:
    """
    Apply the original Job Notifier eligibility rules.

    Returns None when the job passes all deterministic checks.
    Otherwise, returns the reason for rejection.
    """

    text = f"{title} {description}".strip()
    lower = text.lower()

    if not ROLE_WORD_PATTERN.search(text):
        return "No relevant AI/ML role keyword found."

    for hint in EXCLUDE_HINTS:
        if hint.lower() in lower:
            return f"Excluded by seniority/qualification hint: {hint}"

    for match in EXPERIENCE_PATTERN.finditer(text):
        years = int(match.group(1))

        if years > MAX_YEARS_EXPERIENCE:
            return (
                f"Experience requirement exceeds "
                f"{MAX_YEARS_EXPERIENCE} year(s): {match.group(0)}"
            )

    for hint in OWNERSHIP_HINTS:
        if hint in lower:
            return f"Excluded by ownership requirement: {hint}"

    if not any(hint in lower for hint in ELIGIBLE_HINTS):
        return "No entry-level eligibility indicator found."

    return None


def is_eligible(
    title: str = "",
    description: str = "",
) -> bool:
    """Boolean compatibility wrapper for the original filter."""

    return get_ineligibility_reason(title, description) is None
