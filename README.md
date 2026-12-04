# Job Notifier — ML/AI Roles

An automated job discovery and assessment system that searches Adzuna (India) and Arbeitnow, filters AI/ML opportunities, and uses an agentic AI pipeline to evaluate candidate eligibility and resume–job alignment. Delivers categorized job notifications through email.

Runs automatically using GitHub Actions — no laptop needed once it's set up.

This project was developed with assistance from AI tools (specifically Claude) for code generation and refactoring.

## Features

- **Automated Job Discovery:** Fetches job listings from Adzuna and Arbeitnow.
- **Job Filtering:** Filters AI/ML opportunities based on role keywords, location, and job attributes.
- **Agentic Resume–JD Assessment:** Uses specialized agents to analyze job descriptions, evaluate candidate eligibility, and assess resume–job alignment.
- **Structured LLM Outputs:** Uses Pydantic schemas to validate eligibility assessments and matching results.
- **Automated Email Digests:** Categorizes and emails eligible and uncertain opportunities.
- **Duplicate Tracking:** Maintains job history to avoid repeatedly processing the same listings.
- **Scheduled Execution:** Runs daily through GitHub Actions without requiring a local machine.

## Tech Stack & APIs

| Category | Technologies |
|---|---|
| Language | Python |
| Job Sources | Adzuna API, Arbeitnow API |
| Agent Framework | Google ADK |
| LLM Inference | Groq (GPT-OSS 120B) |
| LLM Integration | LiteLLM |
| Structured Outputs | Pydantic |
| JD Retrieval | Requests, BeautifulSoup |
| Email | Gmail SMTP |
| Automation | GitHub Actions |
| Data Storage | JSON |

## Agentic Resume–JD Assessment Workflow

- **Candidate Profile Integration:** Loads structured candidate information extracted from a private resume repository.
- **Job Description Analysis:** Retrieves and analyzes job descriptions to identify required skills, experience, and eligibility criteria.
- **Eligibility Assessment:** Uses conditional agent workflows to evaluate mandatory requirements against the candidate profile, identifying eligible, ineligible, and uncertain applications.
- **Resume–JD Matching:** Evaluates matched skills, missing requirements, transferable skills, and relevant projects to generate an evidence-based match score.
- **Automated Notifications:** Integrates assessment results into scheduled email digests, categorizing jobs by eligibility and match outcomes.
- **Agent Orchestration:** Built with Google ADK, using specialized agents, Pydantic schemas, and Groq-powered LLM inference through LiteLLM.

## Setup (about 15 minutes, one-time)

### 1. Create a GitHub repository

Push this project folder to a GitHub repository. Keep it private to protect your configuration and secrets.

### 2. Get Adzuna API keys

1. Visit https://developer.adzuna.com/ and sign up.
2. Create an application.
3. Obtain your `App ID` and `App Key`.

### 3. Get a Groq API key

1. Visit https://console.groq.com/.
2. Create an account.
3. Generate an API key.

The project uses Groq for LLM inference through LiteLLM.

### 4. Create a Gmail App Password

Regular Gmail passwords won't work for SMTP authentication.

1. Enable 2-Step Verification on your Google Account.
2. Visit https://myaccount.google.com/apppasswords.
3. Generate an App Password for Mail and copy the 16-character code.

### 5. Configure your private resume repository

If you're using a separate private repository for your resume:

1. Generate a GitHub Personal Access Token with the required access to the private resume repository.
2. Add it as a repository secret named `RESUME_REPO_TOKEN`.
3. Ensure the workflow can retrieve the resume and generate or update `candidate_profile.json`.

Keep your resume and personal information private. Do not commit your actual resume or API credentials to a public repository.

### 6. Add GitHub Actions secrets

Navigate to:

**Settings → Secrets and variables → Actions → New repository secret**

Add the following:

| Secret name | Purpose |
|---|---|
| `ADZUNA_APP_ID` | Adzuna application ID |
| `ADZUNA_APP_KEY` | Adzuna application key |
| `GROQ_API_KEY` | Groq API authentication |
| `GMAIL_ADDRESS` | Gmail account used for sending |
| `GMAIL_APP_PASSWORD` | Gmail App Password |
| `NOTIFY_EMAIL` | Destination email address (optional; defaults to `GMAIL_ADDRESS`) |
| `RESUME_REPO_TOKEN` | Access to the private resume repository |

### 7. Enable GitHub Actions

The workflow is located at `.github/workflows/job_notifier.yml`.

1. Open the repository's Actions tab.
2. Enable workflows if prompted.
3. Confirm the scheduled workflow is configured.
4. The notifier runs automatically according to its cron schedule.

### 8. Test it immediately

You don't need to wait for the next scheduled execution.

1. Open the Actions tab.
2. Select the Job Notifier workflow.
3. Click **Run workflow**.
4. Inspect the execution logs.
5. Check your inbox for the assessment results.

## Configuration & Tuning

Open `job_notifier.py` to customize:

- `SEARCH_KEYWORDS` — job-search keywords.
- `ELIGIBLE_HINTS` / `EXCLUDE_HINTS` — preliminary job-filtering keywords.
- `INDIA_SIGNALS` — location and description signals used to identify India-based opportunities.
- `MAX_JOBS_PER_RUN` — maximum number of jobs assessed per execution.

The agent configuration and assessment logic are maintained in the `resume-jd-agent/` directory.

Model configuration can be adjusted using the `ADK_MODEL` environment variable. The default model is `groq/openai/gpt-oss-120b`.

## Honest Limitations

- **Partial job coverage:** Adzuna and Arbeitnow provide only a subset of available opportunities. LinkedIn and Naukri are not directly integrated.
- **LLM-based assessments:** Eligibility and resume–JD matching are generated by an LLM. Results are not guaranteed to be correct and should be reviewed before applying.
- **Uncertain classifications:** Missing or ambiguous information can result in uncertain assessments rather than definitive eligibility decisions.
- **API rate limits:** Groq's free-tier usage limits can interrupt assessments. Failed jobs may be retried in subsequent runs.
- **Job description retrieval:** Some external career pages may block automated requests or return incomplete descriptions, affecting assessment quality.
- **Location filtering:** The India filter relies on location and description signals. Some legitimate India-based remote opportunities may be missed.
- **Duplicate tracking:** Previously processed jobs are tracked to avoid repeated assessments and notifications. The tracking data must persist between workflow runs.

## AI-Assisted Development

This project was developed with assistance from AI tools, including Claude and ChatGPT, for code generation, refactoring, and implementation support. The architecture, integrations, and workflow were iteratively developed and tested.