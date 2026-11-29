import os
import requests

from resume_jd_agent.schemas.job import JobPosting


SEARCH_KEYWORDS = [
    "Machine Learning Engineer Associate",
    "Junior Machine Learning Engineer",
    "AI ML Engineer Trainee",
    "AI Engineer Fresher",
    "Applied ML Engineer",
    "Machine Learning Intern",
    "AI Research Associate",
    "Associate Data Scientist",
]


def _normalize_adzuna(record: dict) -> JobPosting:
    return JobPosting(
        id=f"adzuna_{record.get('id')}",
        title=(record.get("title") or "Untitled").strip(),
        company=record.get("company", {}).get("display_name", "Unknown"),
        location=record.get("location", {}).get("display_name", "Not specified"),
        is_remote=False,
        url=record.get("redirect_url", ""),
        description=record.get("description") or "Description unavailable.",
        source="Adzuna",
    )


def fetch_adzuna_jobs() -> list[JobPosting]:
    app_id = os.getenv("ADZUNA_APP_ID")
    app_key = os.getenv("ADZUNA_APP_KEY")
    country = os.getenv("ADZUNA_COUNTRY", "in")
    if not app_id or not app_key:
        return []

    jobs = {}
    for keyword in SEARCH_KEYWORDS:
        endpoint = f"https://api.adzuna.com/v1/api/jobs/{country}/search/1"
        params = {
            "app_id": app_id,
            "app_key": app_key,
            "what": keyword,
            "results_per_page": 20,
            "content-type": "application/json",
        }
        try:
            response = requests.get(endpoint, params=params, timeout=20)
            response.raise_for_status()
            for record in response.json().get("results", []):
                job = _normalize_adzuna(record)
                jobs.setdefault(job.id, job)
        except requests.RequestException as exc:
            print(f"Adzuna query failed for {keyword!r}: {exc}")
    return list(jobs.values())


def fetch_arbeitnow_jobs() -> list[JobPosting]:
    try:
        response = requests.get(
            "https://www.arbeitnow.com/api/job-board-api", timeout=20
        )
        response.raise_for_status()
        records = response.json().get("data", [])
    except requests.RequestException as exc:
        print(f"Arbeitnow fetch failed: {exc}")
        return []

    jobs = []
    for record in records:
        slug = record.get("slug") or record.get("url") or record.get("title", "unknown")
        jobs.append(JobPosting(
            id=f"arbeitnow_{slug}",
            title=record.get("title") or "Untitled",
            company=record.get("company_name") or "Unknown",
            location=record.get("location") or "Not specified",
            is_remote=bool(record.get("remote")),
            url=record.get("url") or "",
            description=record.get("description") or "Description unavailable.",
            source="Arbeitnow",
        ))
    return jobs


def fetch_all_jobs(limit: int = 100) -> list[JobPosting]:
    # Discovery is broad; eligibility decisions are intentionally not regex-gated.
    combined = fetch_adzuna_jobs() + fetch_arbeitnow_jobs()
    unique = {job.id: job for job in combined}
    return list(unique.values())[:limit]
