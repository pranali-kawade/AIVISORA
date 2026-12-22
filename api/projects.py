"""Storage for saved audits and their change log, local to this installation."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

WEEK = timedelta(days=7)
DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "results" / "radar.sqlite3"


def now():
    return datetime.now(timezone.utc)


@contextmanager
def database():
    path = Path(os.getenv("AEO_RADAR_DB", str(DEFAULT_DB)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY, config TEXT NOT NULL, next_run TEXT
            );
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                fingerprint TEXT NOT NULL, created TEXT NOT NULL, status TEXT NOT NULL,
                message TEXT, result TEXT
            );
            CREATE INDEX IF NOT EXISTS run_history ON runs(project_id, id DESC);
            CREATE TABLE IF NOT EXISTS changes (
                id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                action TEXT NOT NULL, note TEXT NOT NULL, created TEXT NOT NULL
            );
        """)
        yield connection


def save_project(config, project_id=None):
    with database() as db:
        if project_id is None:
            project_id = uuid4().hex
            db.execute("INSERT INTO projects VALUES (?, ?, ?)", (
                project_id, json.dumps(config), (now() + WEEK).isoformat() if config["weekly"] else None,
            ))
        else:
            cursor = db.execute(
                """UPDATE projects SET config = ?, next_run =
                   CASE WHEN ? = 1 THEN COALESCE(next_run, ?) ELSE NULL END WHERE id = ?""",
                (json.dumps(config), config["weekly"], (now() + WEEK).isoformat(), project_id),
            )
            if cursor.rowcount == 0:
                return None
    return project_id


def list_projects():
    with database() as db:
        return [
            {"id": row["id"], "name": json.loads(row["config"])["name"], "next_run": row["next_run"]}
            for row in db.execute("SELECT * FROM projects ORDER BY rowid DESC")
        ]


def get_project(project_id):
    with database() as db:
        row = db.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            return None
        return {"id": row["id"], "next_run": row["next_run"], **json.loads(row["config"])}


def _fingerprint(project, result):
    request = project["audit"]
    metadata = sorted({
        (response["source_type"], response.get("model_name") or "")
        for response in result.get("ai_responses", [])
    })
    key = [request, project["prompts"], project["demo"], metadata]
    if result.get("branded_prompt_ids"):
        key.append(result["branded_prompt_ids"])
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


def save_run(project, status, result=None, message=None):
    with database() as db:
        return db.execute(
            """INSERT INTO runs (project_id, fingerprint, created, status, message, result)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (project["id"], _fingerprint(project, result or {}), now().isoformat(), status,
             message, json.dumps(result) if result else None),
        ).lastrowid


def _mention_delta(latest, previous):
    def measure(run):
        cohort = run.get("prompt_cohorts", {}).get("discovery")
        return (cohort or {}).get("mention_rate", {}).get("rate")

    new, old = measure(latest), measure(previous)
    if new is None or old is None:
        return None
    return round((new - old) * 100, 1)


def _run_setup(result):
    return (
        result.get("target_brand"), result.get("website"), result.get("mode"),
        result.get("country"), result.get("case_study"),
        tuple(prompt["prompt"] for prompt in result.get("prompts", [])),
    )


def _comparable_runs(before, after):
    if _run_setup(before) != _run_setup(after):
        return False
    before_config = before.get("run_config")
    after_config = after.get("run_config")
    return before_config == after_config if before_config and after_config else True


def _usable_pairs(before, after):
    def index(run):
        from collections import defaultdict

        entries = defaultdict(list)
        for answer in run.get("analyzed_responses") or run.get("ai_responses", []):
            if answer.get("success") and (answer.get("answer") or "").strip() and answer.get("model_name"):
                key = (answer["prompt"], answer["source_type"], answer["model_name"], answer.get("country") or "")
                entries[key].append(answer)
        return {key: values[0] for key, values in entries.items() if len(values) == 1}

    prior = index(before)
    latest = index(after)
    matching = prior.keys() & latest.keys()
    rows = []
    for key in sorted(matching):
        prompt, source, model, _ = key

        def view(answer):
            return {
                "answer": answer["answer"],
                "citations": [item for item in answer.get("citations", []) if item.get("url")],
            }

        rows.append({"prompt": prompt, "source_type": source, "model_name": model,
                     "before": view(prior[key]), "after": view(latest[key])})

    return {
        "matched": len(rows), "before_only": len(prior.keys() - latest.keys()),
        "after_only": len(latest.keys() - prior.keys()),
        "before_attempts": len(before.get("ai_responses", [])),
        "after_attempts": len(after.get("ai_responses", [])),
        "before_usable": len(prior), "after_usable": len(latest), "rows": rows,
    }


def history(project_id):
    with database() as db:
        runs = [dict(row) for row in db.execute(
            "SELECT id, created, status, message FROM runs WHERE project_id = ? ORDER BY id DESC LIMIT 20", (project_id,),
        )]
        latest = db.execute(
            "SELECT * FROM runs WHERE project_id = ? AND result IS NOT NULL ORDER BY id DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        changes = [dict(row) for row in db.execute(
            "SELECT action, note, created FROM changes WHERE project_id = ? ORDER BY id DESC", (project_id,),
        )]
        matched_comparison = None
        if latest:
            after = json.loads(latest["result"])
            previous_results = db.execute(
                """SELECT created, result FROM runs WHERE project_id = ? AND id < ?
                   AND result IS NOT NULL ORDER BY id DESC LIMIT 20""",
                (project_id, latest["id"]),
            )
            for earlier in previous_results:
                before = json.loads(earlier["result"])
                if _comparable_runs(before, after):
                    matched_comparison = {
                        **_usable_pairs(before, after), "before_at": earlier["created"], "after_at": latest["created"],
                    }
                    break

        baseline = None
        followed_change = None
        if latest and latest["status"] == "completed":
            baseline = db.execute(
                """SELECT created, result FROM runs WHERE project_id = ? AND fingerprint = ?
                   AND id < ? AND status = 'completed' ORDER BY id DESC LIMIT 1""",
                (project_id, latest["fingerprint"], latest["id"]),
            ).fetchone()
            followed_change = next((change for change in changes if change["created"] < latest["created"]), None)
            if followed_change:
                pre_change = db.execute(
                    """SELECT created, result FROM runs WHERE project_id = ? AND fingerprint = ?
                       AND created < ? AND status = 'completed' ORDER BY id DESC LIMIT 1""",
                    (project_id, latest["fingerprint"], followed_change["created"]),
                ).fetchone()
                if pre_change:
                    baseline = pre_change
                else:
                    followed_change = None
    result = json.loads(latest["result"]) if latest else None
    prior = json.loads(baseline["result"]) if baseline else None
    delta = _mention_delta(result, prior) if baseline else None
    return {"runs": runs, "result": result, "changes": changes, "matched_comparison": matched_comparison,
            "comparison": ({"baseline_at": baseline["created"], "latest_at": latest["created"],
                            "followed_change": followed_change,
                            "baseline_visibility": prior.get("prompt_cohorts"),
                            "discovery_mention_delta": delta} if baseline else None)}


def record_change(project_id, action, note):
    with database() as db:
        db.execute("INSERT INTO changes (project_id, action, note, created) VALUES (?, ?, ?, ?)",
                   (project_id, action, note, now().isoformat()))


def claim_due_project():
    current = now()
    with database() as db:
        row = db.execute(
            """UPDATE projects SET next_run = ? WHERE id = (
                   SELECT id FROM projects WHERE next_run <= ?
                   AND COALESCE(json_extract(config, '$.demo'), 0) = 0
                   ORDER BY next_run LIMIT 1
               ) RETURNING id, config, next_run""",
            ((current + WEEK).isoformat(), current.isoformat()),
        ).fetchone()
    return {"id": row["id"], "next_run": row["next_run"], **json.loads(row["config"])} if row else None
