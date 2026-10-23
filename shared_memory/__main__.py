"""JSON-output CLI. All imported text is data; no tool commands are executed."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

from .fixtures import write_fixture
from .security import detect
from .skills import export_skill, feedback, list_skills, mine, review
from .store import Memory


def parser():
    cli = argparse.ArgumentParser(description="Offline shared agent memory from explicit Beacon JSONL files")
    cli.add_argument("--db", default="generated/memory.sqlite", help="local SQLite database")
    commands = cli.add_subparsers(dest="operation", required=True)
    fixture = commands.add_parser("fixture", help="write invented Beacon-schema events")
    fixture.add_argument("--output", default="generated/synthetic-runtime.jsonl")
    ingest = commands.add_parser("ingest")
    ingest.add_argument("path", help="explicit endpoint-agent 1.0 JSONL file; no auto-discovery")
    search = commands.add_parser("search")
    search.add_argument("query")
    search.add_argument("--project")
    search.add_argument("--harness")
    search.add_argument("--limit", type=int, default=10)
    handoff = commands.add_parser("handoff", help="produce an inert continuation bundle")
    handoff.add_argument("--project", required=True)
    handoff.add_argument("--to", required=True, dest="target")
    handoff.add_argument("--limit", type=int, default=12)
    scan = commands.add_parser("detect")
    scan.add_argument("--project")
    scan.add_argument("--window", type=int, default=300)
    mining = commands.add_parser("mine")
    mining.add_argument("--minimum-sessions", type=int, default=2)
    skills = commands.add_parser("skills")
    skills.add_argument("--approved", action="store_true")
    skills.add_argument("--project")
    approval = commands.add_parser("review")
    approval.add_argument("skill_id")
    approval.add_argument("--decision", required=True, choices=("approve", "reject"))
    approval.add_argument("--reason", required=True)
    observation = commands.add_parser("feedback")
    observation.add_argument("skill_id")
    observation.add_argument("--usage-id", required=True)
    observation.add_argument("--harness", required=True)
    observation.add_argument("--outcome", required=True, choices=("success", "failure"))
    export = commands.add_parser("export-skill", help="write inert approved SKILL.md without installing it")
    export.add_argument("skill_id")
    export.add_argument("--output")
    demo = commands.add_parser("demo", help="exercise all features using synthetic data only")
    demo.add_argument("--output", default="generated/demo")
    return cli


def demonstration(path):
    root = Path(path)
    fixture = write_fixture(root / "synthetic-runtime.jsonl")
    with Memory(root / "memory.sqlite") as memory:
        ingestion = memory.ingest(fixture)
        duplicate = memory.ingest(fixture)
        created = mine(memory)
        candidates = list_skills(memory)
        for candidate in candidates:
            review(memory, candidate["id"], "approve", "Simulated review of invented, inert demo evidence")
            for index in range(3):
                feedback(memory, candidate["id"], f"synthetic-use-{index}", "cursor", "success")
            export_skill(memory, candidate["id"], root / "skills" / candidate["id"] / "SKILL.md")
        result = {
            "synthetic_only": True,
            "ingestion": ingestion, "duplicate_ingestion": duplicate,
            "search": memory.search("parser", project="demo-app"),
            "handoff": memory.handoff("demo-app", "codex_cli"),
            "findings": detect(memory.events()), "new_candidates": created,
            "skills": list_skills(memory, approved_only=True),
        }
    (root / "report.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.operation == "fixture":
            result = {"synthetic_only": True, "path": str(write_fixture(args.output))}
        elif args.operation == "demo":
            result = demonstration(args.output)
        else:
            with Memory(args.db) as memory:
                if args.operation == "ingest":
                    result = memory.ingest(args.path)
                elif args.operation == "search":
                    result = memory.search(args.query, args.project, args.harness, args.limit)
                elif args.operation == "handoff":
                    result = memory.handoff(args.project, args.target, args.limit)
                elif args.operation == "detect":
                    result = detect(memory.events(project=args.project), args.window)
                elif args.operation == "mine":
                    result = {"created": mine(memory, args.minimum_sessions)}
                elif args.operation == "skills":
                    result = list_skills(memory, args.approved, args.project)
                elif args.operation == "review":
                    result = review(memory, args.skill_id, args.decision, args.reason)
                elif args.operation == "export-skill":
                    result = export_skill(memory, args.skill_id,
                                          args.output or f"generated/skills/{args.skill_id}/SKILL.md")
                else:
                    result = feedback(memory, args.skill_id, args.usage_id, args.harness, args.outcome)
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
