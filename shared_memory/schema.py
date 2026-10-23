"""Project the documented Beacon endpoint event schema into a compact record."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import re


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def timestamp_parts(value):
    """Preserve nanoseconds while normalizing any explicit RFC3339 offset to UTC."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be RFC3339 text")
    match = re.fullmatch(
        r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d)", value
    )
    if not match:
        raise ValueError("timestamp needs RFC3339 time and explicit timezone")
    base, fraction, offset = match.groups()
    instant = datetime.fromisoformat(base + offset.replace("Z", "+00:00")).astimezone(timezone.utc)
    seconds = int((instant - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds())
    nanos = int((fraction or "").ljust(9, "0"))
    return instant.strftime("%Y-%m-%dT%H:%M:%S") + f".{nanos:09d}Z", seconds * 1_000_000_000 + nanos


def section(row, name):
    value = row.get(name, {})
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def text(value, name):
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    return value


@dataclass(frozen=True)
class Event:
    key: str
    source_id: str
    timestamp: str
    time_ns: int
    sequence: int
    endpoint: str
    harness: str
    profile: str
    session: str
    project: str
    action: str
    fidelity: str
    prompt_id: str
    message: str
    command: str
    exit_code: int | None
    file_path: str
    file_operation: str
    tool: str

    def to_dict(self):
        return asdict(self)


def normalize(row):
    """Import an endpoint-agent 1.0 event; do not parse private harness history."""
    if not isinstance(row, dict):
        raise ValueError("each JSONL line must be an object")
    if (row.get("vendor"), row.get("product"), row.get("schema_version")) != (
        "beacon", "endpoint-agent", "1.0"
    ):
        raise ValueError("expected Beacon endpoint-agent schema 1.0")
    info, harness, session = (section(row, name) for name in ("event", "harness", "session"))
    if info.get("kind") != "agent_runtime":
        raise ValueError("event.kind must be agent_runtime")
    endpoint = section(row, "endpoint")
    if not endpoint.get("os"):
        raise ValueError("endpoint.os is required")
    hostname = text(endpoint.get("hostname", ""), "endpoint.hostname").strip()
    agent = text(harness.get("name", ""), "harness.name").strip()
    session_id = text(session.get("id", ""), "session.id").strip()
    run = section(row, "run")
    project = text(
        row.get("repository") or run.get("repository") or session.get("working_directory", ""),
        "repository or session.working_directory",
    ).strip()
    if not hostname or not agent or not session_id or not project:
        raise ValueError("this importer requires nonblank endpoint.hostname, harness, session.id and project scope")
    action = text(info.get("action", ""), "event.action").strip()
    if not action:
        raise ValueError("event.action is required")
    timestamp, time_ns = timestamp_parts(row.get("timestamp"))
    sequence = row.get("sequence", 0)
    if type(sequence) is not int or sequence < 0:
        raise ValueError("sequence must be a nonnegative integer")
    command, file, tool, prompt = (section(row, name) for name in ("command", "file", "tool", "prompt"))
    exit_code = command.get("exit_code")
    if exit_code is not None and type(exit_code) is not int:
        raise ValueError("command.exit_code must be an integer or absent")
    values = dict(
        source_id=text(info.get("id", ""), "event.id"), timestamp=timestamp,
        time_ns=time_ns, sequence=sequence, endpoint=hostname, harness=agent,
        profile=text(harness.get("profile", ""), "harness.profile"), session=session_id,
        project=project, action=action,
        fidelity=text(info.get("fidelity", ""), "event.fidelity"),
        prompt_id=text(prompt.get("id", ""), "prompt.id"),
        message=text(prompt.get("text") or row.get("message", ""), "message"),
        command=text(command.get("command") or tool.get("command", ""), "command.command"),
        exit_code=exit_code,
        file_path=text(file.get("path") or tool.get("path", ""), "file.path"),
        file_operation=text(file.get("operation", ""), "file.operation"),
        tool=text(tool.get("name", ""), "tool.name"),
    )
    identity = values["source_id"] or digest(row)
    key = digest([hostname, agent, values["profile"], session_id, project, identity])
    return Event(key=key, **values)
