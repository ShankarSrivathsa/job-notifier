import re
import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field


class RetrievedJD(BaseModel):
    url: str
    title: str | None = None
    text: str = Field(min_length=1)
    retrieval_method: str


def retrieve_jd(url: str, fallback_description: str | None = None) -> dict:
    # Public-page retrieval only; no login, CAPTCHA, or access-control bypass.
    try:
        response = requests.get(
            url,
            timeout=20,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ResumeJDAgent/1.0)"},
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        for element in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
            element.decompose()

        title = soup.title.get_text(" ", strip=True) if soup.title else None
        text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
        text = re.sub(r"[ \t]+", " ", text).strip()

        if len(text) >= 300:
            return RetrievedJD(
                url=url, title=title, text=text[:40000], retrieval_method="webpage"
            ).model_dump()
    except requests.RequestException:
        pass

    if fallback_description and fallback_description.strip():
        return RetrievedJD(
            url=url,
            text=fallback_description.strip()[:40000],
            retrieval_method="provided_fallback",
        ).model_dump()

    raise ValueError(
        "Could not retrieve a usable JD. The page may require JavaScript, "
        "authentication, or block automated requests. Paste the job description."
    )
