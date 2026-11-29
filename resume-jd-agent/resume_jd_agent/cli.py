import argparse
from resume_jd_agent.services.job_sources import fetch_all_jobs
from resume_jd_agent.services.profile_manager import create_profile_draft
from resume_jd_agent.services.storage import save_jobs


def main():
    parser = argparse.ArgumentParser(description="Resume-JD Agent utilities")
    subparsers = parser.add_subparsers(dest="command", required=True)

    profile = subparsers.add_parser("profile", help="Create a profile draft from a PDF")
    profile.add_argument("--resume", default="data/resume.pdf")
    profile.add_argument("--output", default="data/candidate_profile.json")

    discover = subparsers.add_parser("discover", help="Fetch and store job listings")
    discover.add_argument("--limit", type=int, default=100)

    args = parser.parse_args()
    if args.command == "profile":
        output = create_profile_draft(args.resume, args.output)
        print(f"Created profile draft: {output}")
        print("Review and complete candidate_profile.json manually.")
    elif args.command == "discover":
        jobs = fetch_all_jobs(limit=args.limit)
        inserted = save_jobs(jobs)
        print(f"Fetched {len(jobs)} unique jobs; inserted {inserted} new jobs.")


if __name__ == "__main__":
    main()
