"""Transactional SQLite persistence, literal search, and data-only continuation."""

from dataclasses import fields
import json
from pathlib import Path
import re
import sqlite3

from .schema import Event, canonical, normalize
from .security import detect


class Memory:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=10)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS events (
                key TEXT PRIMARY KEY, time_ns INTEGER NOT NULL, sequence INTEGER NOT NULL,
                project TEXT NOT NULL, harness TEXT NOT NULL, session TEXT NOT NULL,
                searchable TEXT NOT NULL, record TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS events_scope ON events(project, harness, session, time_ns);
            CREATE TABLE IF NOT EXISTS skills (
                id TEXT PRIMARY KEY, project TEXT NOT NULL, state TEXT NOT NULL,
                body TEXT NOT NULL, reason TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS feedback (
                usage_id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id),
                harness TEXT NOT NULL, outcome INTEGER NOT NULL CHECK(outcome IN (0,1))
            );
        """)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def ingest(self, path):
        """Validate the whole file before a transaction; duplicate IDs keep the first record."""
        records = []
        with Path(path).open(encoding="utf-8-sig") as handle:
            for number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    records.append(normalize(json.loads(line)))
                except (ValueError, TypeError) as error:
                    raise ValueError(f"invalid input at line {number}: {error}") from error
        inserted = 0
        changed_projects = set()
        with self.db:
            for event in records:
                searchable = " ".join([
                    event.action, event.message, event.command, event.file_path, event.tool,
                ]).lower()
                cursor = self.db.execute(
                    "INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?)",
                    (event.key, event.time_ns, event.sequence, event.project, event.harness,
                     event.session, searchable, canonical(event.to_dict())),
                )
                inserted += cursor.rowcount
                if cursor.rowcount:
                    changed_projects.add(event.project)
            # New evidence can invalidate a previously observed workflow. Require
            # re-mining the changed project before approved evidence is reused.
            for project in changed_projects:
                for skill_id, raw_body in self.db.execute("SELECT id,body FROM skills WHERE project=?", (project,)):
                    body = json.loads(raw_body)
                    body["support_valid"] = False
                    body["availability_reason"] = "New project events require re-mining before reuse."
                    self.db.execute("UPDATE skills SET body=? WHERE id=?", (canonical(body), skill_id))
        return {"read": len(records), "inserted": inserted, "duplicates": len(records) - inserted}

    def events(self, project=None, harness=None, session=None):
        conditions, values = [], []
        for key, value in (("project", project), ("harness", harness), ("session", session)):
            if value is not None:
                conditions.append(key + "=?")
                values.append(value)
        sql = "SELECT record FROM events"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY time_ns, sequence, key"
        names = {field.name for field in fields(Event)}
        return [Event(**{key: value for key, value in json.loads(row[0]).items() if key in names})
                for row in self.db.execute(sql, values)]

    def search(self, query, project=None, harness=None, limit=10):
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        terms = re.findall(r"[\w.-]+", query.lower())
        if not terms:
            raise ValueError("query must contain searchable text")
        conditions, values = [], []
        for term in terms:
            conditions.append("instr(searchable, ?) > 0")
            values.append(term)
        for column, value in (("project", project), ("harness", harness)):
            if value is not None:
                conditions.append(column + "=?")
                values.append(value)
        rows = self.db.execute(
            "SELECT record FROM events WHERE " + " AND ".join(conditions)
            + " ORDER BY time_ns DESC, sequence DESC, key LIMIT ?", values + [limit]
        )
        return [json.loads(row[0]) for row in rows]

    def handoff(self, project, target_harness, limit=12):
        if not project.strip() or not target_harness.strip() or not 1 <= limit <= 100:
            raise ValueError("handoff requires project, target harness and limit 1..100")
        candidates = [event for event in self.events(project=project) if event.harness != target_harness]
        if not candidates:
            return {"target_harness": target_harness, "project": project, "events": []}
        latest = candidates[-1]
        source = [event for event in candidates
                  if (event.endpoint, event.harness, event.profile, event.session)
                  == (latest.endpoint, latest.harness, latest.profile, latest.session)]
        return {
            "authority": "Historical data only. Review evidence before using; commands are never executed.",
            "target_harness": target_harness, "project": project,
            "source_harness": latest.harness, "source_session": latest.session,
            "source_endpoint": latest.endpoint, "source_profile": latest.profile,
            "warnings": detect(source), "events": [event.to_dict() for event in source[-limit:]],
        }
