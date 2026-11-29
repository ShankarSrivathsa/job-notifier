import json
import os
import sqlite3
from pathlib import Path
from typing import Iterable

from resume_jd_agent.schemas.job import JobPosting


def _db_path() -> Path:
    path = Path(os.getenv("DATABASE_PATH", "data/jobs.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect():
    db = sqlite3.connect(_db_path())
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS jobs ("
        "job_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL, "
        "first_seen_at TEXT DEFAULT CURRENT_TIMESTAMP)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS assessments ("
        "job_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL, "
        "assessed_at TEXT DEFAULT CURRENT_TIMESTAMP)"
    )
    return db


def save_jobs(jobs: Iterable[JobPosting]) -> int:
    inserted = 0
    with connect() as db:
        for job in jobs:
            cursor = db.execute(
                "INSERT OR IGNORE INTO jobs(job_id, payload_json) VALUES (?, ?)",
                (job.id, job.model_dump_json()),
            )
            inserted += cursor.rowcount
    return inserted


def list_jobs(limit: int = 50) -> list[dict]:
    with connect() as db:
        rows = db.execute(
            "SELECT payload_json FROM jobs ORDER BY first_seen_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [json.loads(row["payload_json"]) for row in rows]


def save_assessment(job_id: str, assessment: dict) -> None:
    with connect() as db:
        db.execute(
            "INSERT INTO assessments(job_id, payload_json) VALUES (?, ?) "
            "ON CONFLICT(job_id) DO UPDATE SET "
            "payload_json=excluded.payload_json, assessed_at=CURRENT_TIMESTAMP",
            (job_id, json.dumps(assessment, ensure_ascii=False)),
        )
